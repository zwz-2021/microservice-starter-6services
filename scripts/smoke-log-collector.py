"""Replay six JVMs' archived JSON request lines through the real collector CLI.

Pass the run directory produced by scripts/smoke-observability.py. Source files
are read only. Only the temporary copies rotate; no JVM or business DB is used.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta
import gzip
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
SERVICES = ('user', 'product', 'inventory', 'cart', 'order', 'payment')
sys.path.insert(0, str(ROOT / 'detection-platform'))
from log_collector import collect_once
from log_window import read_log_window


def read_requests(directory, name):
    """Retain original bytes (including line endings) of complete request records."""
    lines = []
    with (directory / f'{name}-baseline.log').open('rb') as source:
        for line in source:
            if not line.startswith(b'{') or not line.endswith(b'\n'):
                continue
            event = json.loads(line)
            if event.get('message') == 'http_request':
                if event['service'] != name + '-service' or not event['requestId']:
                    raise ValueError(f'Unexpected request record in {name}-baseline.log')
                lines.append(line)
    if len(lines) < 10:
        raise ValueError(f'Expected at least ten request records for {name}')
    return lines


def read_events(db):
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as connection:
        return Counter(connection.execute('SELECT service, request_id FROM log_events'))


def check_events(db, inputs, limit=None):
    expected = Counter((name, json.loads(line)['requestId'])
                       for name, lines in inputs.items() for line in lines[:limit])
    actual = read_events(db)
    if actual != expected:
        raise AssertionError(f'Missing {(expected - actual).total()} events, '
                             f'unexpected {(actual - expected).total()} events')
    return actual.total()


def wait_until_read(process, db, inputs, limit):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Collector exited before checkpoint (code {process.returncode})')
        try:
            return check_events(db, inputs, limit)
        except (AssertionError, sqlite3.OperationalError):
            time.sleep(0.1)
    raise TimeoutError(f'Expected {limit} complete events per service within 30 seconds')


def replay_window(inputs, directory):
    """Replay real requests with a simulated poll clock; original source quality is unknown."""
    directory.mkdir()
    database = directory / 'replay.sqlite'
    events = []
    expected = {service: {'log_error_count': 0, 'timeout_count': 0} for service in inputs}
    probe_count = 0
    for service, lines in inputs.items():
        (directory / f'{service}.log').touch()
        for line in lines:
            raw = json.loads(line)
            events.append((datetime.fromisoformat(raw['timestamp']), service, line))
            if raw['route'] == '/actuator' or raw['route'].startswith('/actuator/'):
                probe_count += 1
                continue
            expected[service]['timeout_count'] += raw['errorType'] == 'TIMEOUT'
            expected[service]['log_error_count'] += (
                raw['status'] >= 500 or raw['errorType'] in ('TIMEOUT', 'DB_CONNECTION_FAILURE', 'HTTP_5XX')
            )

    start = min(at for at, _, _ in events).replace(microsecond=0) - timedelta(seconds=1)
    cadence = timedelta(seconds=15)
    batches = defaultdict(lambda: defaultdict(list))
    for at, service, line in events:
        # The following poll receives the full original line, including nanoseconds.
        batches[(at - start) // cadence + 1][service].append(line)
    last_poll = max(batches)
    end = start + last_poll * cadence
    for index in range(last_poll + 1):
        for service, lines in batches[index].items():
            with (directory / f'{service}.log').open('ab') as target:
                target.writelines(lines)
        collect_once(directory, database, observed_at=(start + index * cadence).isoformat())

    reports = {}
    for service, counts in expected.items():
        command = [sys.executable, str(ROOT / 'detection-platform/log_window.py'),
                   '--db', str(database), '--service', service, '--start', start.isoformat(),
                   '--end', end.isoformat()]
        report = json.loads(subprocess.check_output(command, timeout=45))
        actual = {field: report[field] for field in counts}
        if actual != counts or report['missing_reasons']:
            raise AssertionError(f'{service}: expected {counts}, got {actual}, reasons {report["missing_reasons"]}')
        reports[service] = report
    empty_poll = collect_once(directory, database, observed_at=(end + cadence).isoformat())
    for service in inputs:
        if empty_poll[service]['inserted'] or read_log_window(
            database, service, start.isoformat(), end.isoformat()
        ) != reports[service]:
            raise AssertionError(f'{service}: window changed after idle replay')
    return {'simulatedPollSeconds': 15, 'start': start.isoformat(), 'end': end.isoformat(),
            'probeRequests': probe_count, 'countsByService': expected}


def replay(source, directory):
    inputs = {name + '-service': read_requests(source, name) for name in SERVICES}
    paths = {name: directory / f'{name}.log' for name in inputs}
    db = directory / 'collector.sqlite'
    command = [sys.executable, str(ROOT / 'detection-platform/log_collector.py'),
               '--log-dir', str(directory), '--db', str(db)]
    for name, lines in inputs.items():
        paths[name].write_bytes(b''.join(lines[:2]) + lines[2][:len(lines[2]) // 2])

    first = subprocess.Popen(command + ['--follow'], stdout=subprocess.DEVNULL)
    try:
        partial_count = wait_until_read(first, db, inputs, 2)
        for name, lines in inputs.items():
            with paths[name].open('ab') as out:
                out.write(lines[2][len(lines[2]) // 2:] + lines[3][:len(lines[3]) // 2])
        follow_count = wait_until_read(first, db, inputs, 3)
    finally:
        first.kill()
        first.wait(timeout=10)

    # The old file receives the remaining bytes while the reader is stopped.
    for name, lines in inputs.items():
        active = paths[name]
        with active.open('ab') as out:
            out.write(lines[3][len(lines[3]) // 2:] + lines[4])
        active.rename(active.with_suffix('.log.1'))
        active.write_bytes(b''.join(lines[5:8]))
    subprocess.run(command, check=True, timeout=45, stdout=subprocess.DEVNULL)
    rename_count = check_events(db, inputs, 8)

    # Compress the complete old generation after appending one unseen request.
    # Spring's compressed copy has a new file identity and the same prefix.
    for name, lines in inputs.items():
        active = paths[name]
        with active.open('ab') as out:
            out.write(lines[8])
        archive = active.with_suffix('.log.2026-11-06.0.gz')
        with gzip.open(archive, 'wb') as out:
            out.write(active.read_bytes())
        active.unlink()
        active.write_bytes(b''.join(lines[9:]))
    subprocess.run(command, check=True, timeout=45, stdout=subprocess.DEVNULL)
    gzip_count = check_events(db, inputs)
    subprocess.run(command, check=True, timeout=45, stdout=subprocess.DEVNULL)
    rescan_count = check_events(db, inputs)
    return {'requestsByService': {s: len(lines) for s, lines in inputs.items()},
            'initialPartial': partial_count, 'afterAppendBeforeKill': follow_count,
            'afterRenameAndRestart': rename_count,
            'afterCompressionAndRestart': gzip_count, 'afterIdleRestart': rescan_count,
            'windowReplay': replay_window(inputs, directory / 'window')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='Native observability smoke run directory')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='six-log-smoke-') as work:
        print(json.dumps(replay(args.source, Path(work).resolve()), indent=2))
