"""Drive three normal read loads on an isolated six-service Compose stack.

Before labelling the batch, create one test account, one product and its stock
through the public APIs. Payment receives no business requests in this workload.
The only persisted output of this driver is a UTC label manifest with totals.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import runpy
import secrets
import time
from uuid import uuid4


demo = runpy.run_path(str(Path(__file__).with_name('populate-local-demo.py')))
SERVICES = ('user', 'product', 'inventory', 'cart', 'order', 'payment')
LOADS = (('low', 0.5), ('medium', 2.5), ('high', 8.0))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def prepare(client, credentials):
    _, login = client.call('user', 'POST', '/api/auth/login', {
        'username': credentials['ADMIN_USERNAME'], 'password': credentials['ADMIN_PASSWORD']})
    admin = login['accessToken']
    user = {'username': 'batch_' + uuid4().hex[:18], 'password': secrets.token_urlsafe(24)}
    client.call('user', 'POST', '/api/users/register', user)
    _, login = client.call('user', 'POST', '/api/auth/login', user)
    _, product = client.call('product', 'POST', '/api/admin/products', {
        'name': 'feature-batch-' + uuid4().hex[:12], 'description': 'Read-load fixture',
        'unitPrice': '6.00', 'currency': 'CNY', 'status': 'ON_SALE'}, token=admin, key=str(uuid4()))
    stock_path = '/api/admin/inventory/' + product['id'] + '/stock'
    client.call('inventory', 'PUT', stock_path, {'initialQty': 5}, token=admin, key=str(uuid4()))
    token = login['accessToken']
    reads = (('user', '/api/users/me', token), ('product', '/api/products', None),
             ('inventory', '/api/inventory/' + product['id'], None), ('cart', '/api/cart', token),
             ('order', '/api/orders', token))
    for service, path, auth in reads:
        client.call(service, 'GET', path, token=auth)
    return reads


def drive(client, reads, duration, target_rate):
    counts, statuses = Counter(), Counter()
    deadline = time.monotonic() + duration
    next_read = time.monotonic()
    index = 0
    successes = 0
    while time.monotonic() < deadline:
        time.sleep(max(0, min(next_read, deadline) - time.monotonic()))
        if time.monotonic() >= deadline:
            break
        service, path, auth = reads[index % len(reads)]
        counts[service + '-service'] += 1
        try:
            status, _ = client.call(service, 'GET', path, token=auth)
        except demo['PopulateError'] as error:
            statuses[str(error.status or error.code)] += 1
        else:
            statuses[str(status)] += 1
            successes += 1
        index += 1
        next_read = max(next_read + 1 / target_rate, time.monotonic())
    return {'requests': index, 'successes': successes, 'statusCounts': dict(statuses),
            'requestsByService': {svc + '-service': counts[svc + '-service'] for svc in SERVICES}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True, help='private Compose environment file')
    parser.add_argument('--run-dir', type=Path, required=True, help='batch directory; its basename is runId')
    parser.add_argument('--first-port', type=int, default=38081, help='first of five loopback ports in service order')
    parser.add_argument('--phase-seconds', type=int, default=180,
                        help='seconds per load; 180 provides full 120-second windows after each switch')
    args = parser.parse_args()
    if args.phase_seconds <= 0:
        parser.error('phase duration must be positive')
    if not args.run_dir.is_dir():
        parser.error('create the batch directory before starting the load')
    labels = args.run_dir / 'labels.json'
    if labels.exists():
        parser.error('select a run directory without an existing label manifest')
    client = demo['HttpClient']({svc: f'http://127.0.0.1:{args.first_port + i}' for i, svc in enumerate(SERVICES[:-1])})
    reads = prepare(client, demo['reset'].read_env(args.env_file))
    boundary = utc_now()
    manifest = {'runId': args.run_dir.name, 'startUtc': boundary, 'endUtc': None,
                'services': [svc + '-service' for svc in SERVICES], 'loads': [], 'faults': [], 'recoveries': []}
    for load, rate in LOADS:
        phase = {'load': load, 'startUtc': boundary, 'endUtc': None, 'targetRequestsPerSecond': rate}
        manifest['loads'].append(phase)
        demo['atomic_json'](labels, manifest)
        print(f'{load} started {boundary}', flush=True)
        phase.update(drive(client, reads, args.phase_seconds, rate))
        boundary = utc_now()
        phase['endUtc'] = boundary
        print(f'{load} finished {boundary}, {phase["successes"]}/{phase["requests"]} successful', flush=True)
    manifest['endUtc'] = boundary
    demo['atomic_json'](labels, manifest)
    return int(any(p['requests'] != p['successes'] or not p['requests'] for p in manifest['loads']))


if __name__ == '__main__':
    raise SystemExit(main())
