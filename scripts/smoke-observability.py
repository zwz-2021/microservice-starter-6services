"""Verify six real JVMs using native Prometheus and a loopback Jaeger OTLP collector.

Package the six services first. Supply a disposable local six-schema environment,
the built agent JAR, Prometheus binary and a running loopback Jaeger instance.
--check-outage explicitly stops and restarts only the runner's own Product JVM.
All artifacts go in ignored .local/. Business test records are retained.
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('six_smoke', ROOT / 'scripts/smoke-six-services.py')
six = importlib.util.module_from_spec(spec)
spec.loader.exec_module(six)
collector_spec = importlib.util.spec_from_file_location('metrics_snapshot', ROOT / 'detection-platform/metrics_snapshot.py')
collector = importlib.util.module_from_spec(collector_spec)
collector_spec.loader.exec_module(collector)
require = six.require
NAMES = {s + '-service' for s in six.SERVICES}
PROM_DIR = ROOT / 'infrastructure/prometheus'
RULES = ('business:qps', 'business:errors_5xx_per_second', 'business:error_ratio',
         'business:latency_mean_seconds', 'business:latency_p95_seconds',
         'business:cpu_ratio', 'business:jvm_heap_ratio')


def retry(message, action, timeout=60):
    end = time.monotonic() + timeout
    while True:
        try:
            return action()
        except (AssertionError, OSError) as error:
            if time.monotonic() >= end:
                raise AssertionError(message + ': ' + str(error)) from error
            time.sleep(1)


def read_json(url, **query):
    if query:
        url += '?' + urllib.parse.urlencode(query)
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.load(response)


def loopback_url(value):
    parsed = urllib.parse.urlsplit(value)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise argparse.ArgumentTypeError('Expected a plain local loopback HTTP base URL')
    return value.rstrip('/')


class Prometheus:
    def __init__(self, executable, run, ports):
        require(executable.is_file(), 'Native Prometheus executable is missing')
        # Exercise the repository's actual jobs and rules. Only addresses and cadence differ.
        config = (PROM_DIR / 'prometheus.yml').read_text(encoding='utf-8')
        for name, port in ports.items():
            target = name + '-service:' + str(8081 + six.SERVICES.index(name))
            require(config.count(target) == 1, 'Expected one Compose target ' + target)
            config = config.replace(target, '127.0.0.1:' + str(port))
        config = re.sub(r'(scrape_interval|evaluation_interval|scrape_timeout):\s*\d+s',
                        lambda m: m.group(1) + (': 2s' if m.group(1) == 'scrape_timeout' else ': 3s'), config)
        (run / 'prometheus.yml').write_text(config, encoding='utf-8')
        shutil.copyfile(PROM_DIR / 'rules.yml', run / 'rules.yml')
        port = six.base.free_ports(1)[0]
        self.url = f'http://127.0.0.1:{port}'
        args = [str(executable), '--config.file=prometheus.yml', '--storage.tsdb.path=prom-data',
                '--storage.tsdb.retention.time=1h', f'--web.listen-address=127.0.0.1:{port}']
        with (run / 'prometheus.log').open('wb') as log:
            self.process = subprocess.Popen(args, cwd=run, stdout=log, stderr=subprocess.STDOUT,
                                            creationflags=six.base.CREATE_FLAGS)

    def api(self, endpoint, **query):
        require(self.process.poll() is None, 'Prometheus exited, see prometheus.log')
        data = read_json(self.url + '/api/v1/' + endpoint, **query)
        require(data.get('status') == 'success', 'Prometheus API error for ' + endpoint)
        return data['data']

    def rows(self, expression):
        return self.api('query', query=expression)['result']

    def values(self, expression):
        rows = self.rows(expression)
        values = {r['metric']['service_name']: float(r['value'][1]) for r in rows}
        require(len(values) == len(rows), 'Non-unique service_name for ' + expression)
        return values

    def up(self, target_down=False):
        wanted = {name: float(not (target_down and name == 'product-service')) for name in NAMES}
        actual = self.values('up{job="business"}')
        require(actual == wanted, 'Unexpected target availability ' + str(actual))
        return actual

    def metrics(self):
        snapshot = {}
        for expr in RULES:
            values = self.values(expr)
            require(set(values) == NAMES, expr + ': missing ' + ', '.join(sorted(NAMES - set(values))))
            require(all(math.isfinite(v) and v >= 0 for v in values.values()), 'Nonfinite or negative ' + expr)
            if expr in ('business:qps', 'business:latency_mean_seconds', 'business:latency_p95_seconds', 'business:jvm_heap_ratio'):
                require(min(values.values()) > 0, 'No measured traffic / latency / heap for ' + expr)
            if expr in ('business:error_ratio', 'business:cpu_ratio', 'business:jvm_heap_ratio'):
                require(max(values.values()) <= 1.000001, 'Fraction out of range for ' + expr)
            snapshot[expr] = values
        return snapshot

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)


def request_logs(suite, service):
    for path in suite.run.glob(service + '-*.log'):
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            if not line.startswith('{'):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue  # a writer can still be appending the last line
            if row.get('message') == 'http_request':
                yield row


def select_log(suite, service, predicate):
    for row in request_logs(suite, service):
        if predicate(row):
            fields = ('timestamp', 'service', 'level', 'traceId', 'errorType', 'environment',
                      'message', 'requestId', 'method', 'route', 'status')
            require(all(key in row for key in fields), service + ' incomplete request log')
            require(row['service'] == service + '-service' and row['timestamp'].endswith(('Z', '+00:00')),
                    service + ' JSON log identity/UTC time')
            require(re.fullmatch(r'[0-9a-f]{32}', row['traceId'] or '') and int(row['traceId'], 16) != 0,
                    service + ' invalid traceId')
            return {key: row[key] for key in fields}
    raise AssertionError(service + ': matching JSON request log missing')


def trace_evidence(suite, jaeger, entry, edges):
    primary = entry['service']
    root_log = select_log(suite, primary, lambda row: row.get('requestId') == entry['requestId'])
    trace_id = root_log['traceId']
    trace = read_json(jaeger + '/api/v3/traces/' + trace_id).get('result', {})
    require(trace.get('resourceSpans'), 'Jaeger has no matching trace')
    raw = json.dumps(trace, ensure_ascii=False)
    require(not any(secret in raw for secret in suite.redactions if len(secret) >= 8)
            and not re.search(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', raw),
            'Known credential or JWT present in Jaeger data')
    spans = {}
    def string_attribute(obj, key):
        return next((tag['value'].get('stringValue') for tag in obj.get('attributes', []) if tag['key'] == key), None)
    for group in trace['resourceSpans']:
        service = string_attribute(group['resource'], 'service.name')
        for scope in group.get('scopeSpans', []):
            for span in scope.get('spans', []):
                require(span['traceId'] == trace_id, 'Jaeger returned a different trace ID')
                spans[span['spanId']] = {'service': service, 'kind': span.get('kind'),
                                         'parent': span.get('parentSpanId'), 'route': string_attribute(span, 'http.route')}
    # Client sends no traceparent: the inbound HTTP request must be a real root.
    roots = [sid for sid, s in spans.items() if s['kind'] == 2 and s['service'] == primary + '-service'
             and s['parent'] in (None, '', '0' * 16)]
    require(len(roots) == 1 and spans[roots[0]]['route'] == root_log['route'],
            'Root SERVER Span route does not match ' + primary + ' request log')
    evidence = {'traceId': trace_id, 'rootServerSpanId': roots[0],
                'spanCount': len(spans), 'requestLogs': [root_log], 'edges': []}
    for downstream in edges:
        for server_id, server in spans.items():
            if server['kind'] != 2 or server['service'] != downstream + '-service':
                continue
            client = spans.get(server['parent'])
            if not client or client['kind'] != 3 or client['service'] != primary + '-service':
                continue
            route = server['route']
            log = select_log(suite, downstream, lambda row: row.get('traceId') == trace_id and row.get('route') == route)
            evidence['requestLogs'].append(log)
            evidence['edges'].append({'caller': client['service'], 'clientSpanId': server['parent'],
                                      'callee': server['service'], 'serverSpanId': server_id, 'route': route})
            break
        else:
            raise AssertionError(f'Missing direct parent CLIENT → child SERVER edge {primary} → {downstream}')
    return evidence


def active_alert(prom, firing):
    rows = prom.rows('ALERTS{alertname="BusinessServiceUnavailable",alertstate="firing",service_name="product-service"}')
    require(bool(rows) == firing, 'Product alert has unexpected firing state')
    return bool(rows)


class Observability(six.Acceptance):
    def __init__(self, args):
        super().__init__(args)
        destination = self.run.with_name(self.run.name.replace('phase1c-', 'phase2-'))
        self.run.rename(destination)
        self.run = destination
        self.trace_id = None  # each real external request starts an independent agent-generated trace
        self.prom = None
        self.report = {'startUtc': six.utc(), 'retainedSyntheticRecords': True, 'checks': self.checks}

    def prepare(self, args):
        require(args.agent.is_file(), 'Java agent JAR is missing')
        read_json(args.jaeger_url + '/api/v3/services')  # fail before any writes if Jaeger is unavailable
        six.base.Acceptance.preflight(self)
        self.environments['order'].update({name.upper() + '_BASE_URL': f'http://127.0.0.1:{self.ports[name]}'
                                          for name in ('user', 'product', 'inventory', 'cart', 'payment')})
        self.environments['order'].update(SPRING_PROFILES_ACTIVE='local', ORDER_FAIL_AFTER_RESERVE_ONCE='false')
        self.environments['payment'].update(SPRING_PROFILES_ACTIVE='local', PAYMENT_SIMULATION_OUTCOME='SUCCESS',
                                           PAYMENT_SIMULATION_DELAY_SECONDS='0')
        for service, env in self.environments.items():
            for name in list(env):
                if name.startswith('OTEL_'):
                    env.pop(name)  # Disallow ambient remote exporters or header capture.
            env.update(JAVA_TOOL_OPTIONS=f'-Xms48m -Xmx150m -XX:+UseSerialGC -XX:ActiveProcessorCount=2 "-javaagent:{args.agent.resolve()}"',
                       OTEL_SERVICE_NAME=service + '-service', OTEL_TRACES_SAMPLER='always_on',
                       OTEL_TRACES_EXPORTER='otlp', OTEL_EXPORTER_OTLP_PROTOCOL='http/protobuf',
                       OTEL_EXPORTER_OTLP_ENDPOINT=args.otlp_url, OTEL_METRICS_EXPORTER='none',
                       OTEL_LOGS_EXPORTER='none', OTEL_PROPAGATORS='tracecontext',
                       OTEL_INSTRUMENTATION_COMMON_DB_STATEMENT_SANITIZER_ENABLED='true')
        self.prom = Prometheus(args.prometheus.resolve(), self.run, self.ports)
        retry('Prometheus startup', lambda: self.prom.api('status/buildinfo'), 25)
        for service in six.SERVICES:
            self.start(service, 'baseline')
            self.ready(service)
        self.report['servicePorts'] = self.ports
        self.report['servicePids'] = {s: p.pid for s, p in self.processes.items()}
        require(len(set(self.report['servicePids'].values())) == 6, 'Expected six independent JVMs')
        retry('six distinct scrape targets', self.prom.up)
        self.report['allTargetsUpUtc'] = six.utc()
        self.record('Six independent JVMs, all six targets up')

    def golden_path(self):
        admin = self.login(self.config['ADMIN_USERNAME'], self.config['ADMIN_PASSWORD'])
        _, token = self.user()
        login = self.http[-1]
        item = self.product(admin, 4)
        cart = self.cart_add(token, item)
        add = self.http[-1]
        _, created = self.create(token, cart, expected=(200, 201, 202))
        create = self.http[-1]
        order = self.until_order(created['id'], token, {'PENDING_PAYMENT'})
        self.pay(token, order)
        pay = self.http[-1]
        self.until_order(order['id'], token, {'PAID'})
        require(self.reservation(order['id'])['status'] == 'CONFIRMED', 'Inventory not confirmed')
        require(self.payment(order['id'])['status'] == 'SUCCESS', 'Payment not successful')
        self.record('Real login, cart, order, stock reservation/confirmation and payment completed')
        entries = [(login, []), (add, ['product']), (create, ['user', 'cart', 'product', 'inventory']),
                   (pay, ['payment', 'inventory'])]
        return token, item, order, entries

    def exercise(self, token, product, order):
        self.call('user', 'GET', '/api/users/me', token=token)
        self.call('product', 'GET', '/api/products/' + product['id'])
        self.call('inventory', 'GET', '/api/inventory/' + product['id'])
        self.call('cart', 'GET', '/api/cart', token=token)
        self.call('order', 'GET', '/api/orders/' + order['id'], token=token)
        self.payment(order['id'])

    def baseline_metrics(self, token, product, order):
        def observe():
            self.exercise(token, product, order)
            return self.prom.metrics()
        metrics = retry('actual six-service rate/latency/CPU/JVM series', observe, 80)
        labels = self.prom.api('labels', **{'match[]': '{job="business"}'})
        forbidden = {'userid', 'cartid', 'orderid', 'traceid', 'requestid', 'productid', 'paymentid'}
        require(not forbidden.intersection(k.replace('_', '').lower() for k in labels), 'Unbounded ID label present')
        business_series = self.prom.api('series', **{'match[]': '{job="business"}'})
        ids = {product['id'], order['id'], order['userId']}
        require(not any(identifier in value for series in business_series for value in series.values()
                        for identifier in ids), 'Business identifier in a Prometheus label value')
        timer = self.prom.api('series', **{'match[]': 'http_server_requests_seconds_count{job="business"}'})
        require({r.get('service_name') for r in timer} == NAMES, 'Per-service business timer missing')
        require(all(not r.get('uri', '').startswith('/actuator') and not re.search(
            r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', r.get('uri', '')) for r in timer),
            'Management path or raw business identifier in HTTP metric labels')
        require(set(self.prom.values('count by (service_name) (http_server_requests_seconds_bucket{job="business"})')) == NAMES,
                'Missing actual histogram buckets for a business service')
        self.report['baseline'] = {'utc': six.utc(), 'recordingRules': metrics, 'metricLabelNames': labels}
        snapshot = collector.fetch_snapshot(self.prom.url)
        require({r['service.name'] for r in snapshot['services']} == NAMES, 'Detector service inventory mismatch')
        require(all(r['availability'] == 1 and not any(r['is_missing'].values()) for r in snapshot['services']),
                'Detector could not read a measured feature of a healthy service')
        self.report['baseline']['detectionSnapshot'] = snapshot
        self.record('Prometheus recorded positive business traffic and latency, histogram buckets, error rates, CPU and JVM for six services')

    def outage(self, token, product):
        prom = self.prom
        experiment = {'experimentId': 'product-stop-' + uuid.uuid4().hex[:12], 'target': 'product-service',
                      'severity': 'one owned process fully stopped', 'normalStartUtc': self.report['allTargetsUpUtc'],
                      'stopRequestedUtc': six.utc(), 'originalPid': self.processes['product'].pid}
        self.report['outage'] = experiment
        self.stop('product')
        experiment['processStoppedUtc'] = six.utc()
        try:
            def verify_down():
                up = prom.up(target_down=True)
                active_alert(prom, True)
                for expr in RULES:
                    require('product-service' not in prom.values(expr), 'Down target incorrectly has value for ' + expr)
                snapshot = collector.fetch_snapshot(prom.url)
                product_row = next(r for r in snapshot['services'] if r['service.name'] == 'product-service')
                require(product_row['availability'] == 0 and all(missing for name, missing in
                        product_row['is_missing'].items() if name != 'availability'), 'Detector lost the Product outage')
                experiment['missingRecord'] = product_row
                return up
            experiment['upWhileStopped'] = retry('Product down, five peers up, unavailable alert firing, features missing', verify_down, 30)
            experiment['downObservedUtc'] = six.utc()
            def measure_503():
                cart = self.call('cart', 'GET', '/api/cart', token=token)
                result = self.call('cart', 'POST', '/api/cart/items', {'productId': product['id'], 'quantity': 1,
                                   'expectedVersion': cart['version']}, token=token, idem='outage:' + uuid.uuid4().hex,
                                   expected=503, code='DEPENDENCY_UNAVAILABLE')
                values = prom.values('business:errors_5xx_per_second')
                require(values.get('cart-service', 0) > 0, 'Cart 503 rate increase not sampled yet')
                ratio = prom.values('business:error_ratio').get('cart-service', 0)
                require(ratio > 0, 'Cart error fraction not positive')
                return {'httpStatus': 503, 'code': result['code'], 'ratePerSecond': values['cart-service'], 'fraction': ratio}
            experiment['cartFailure'] = retry('actual Cart 5xx scrapes', measure_503, 30)
        finally:
            experiment['restartRequestedUtc'] = six.utc()
            self.start('product', 'recovered')
            self.ready('product')
        def verify_recovery():
            up = prom.up()
            active_alert(prom, False)
            return up
        experiment['upAfterRecovery'] = retry('Product recovered and alert cleared', verify_recovery, 30)
        require(self.call('product', 'GET', '/api/products/' + product['id'])['id'] == product['id'], 'Product recovery read')
        experiment.update(recoveredUtc=six.utc(), recoveredPid=self.processes['product'].pid)
        require(experiment['recoveredPid'] != experiment['originalPid'], 'Product PID did not change')
        self.record('Owned Product process fully stopped/recovered, five peers remained available, Cart 503 observed')

    def finish_observation(self):
        if self.prom:
            self.prom.stop()
        for service in reversed(six.SERVICES):
            self.stop(service)
        for log in self.logs:
            log.close()
        for path in self.run.glob('*.log'):
            content = path.read_text(encoding='utf-8', errors='replace')
            for value in sorted(self.redactions | {self.config['ADMIN_USERNAME']}, key=len, reverse=True):
                if value:
                    content = content.replace(value, '[REDACTED]')
            content = re.sub(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[REDACTED_JWT]', content)
            path.write_text(content, encoding='utf-8')
        for port in self.ports.values():
            with socket.socket() as sock:
                sock.settimeout(1)
                require(sock.connect_ex(('127.0.0.1', port)) != 0, 'Owned JVM listener still active')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True, help='Disposable .env with isolated six local schemas')
    parser.add_argument('--mysql-client', type=Path, default=Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe'))
    parser.add_argument('--java-home', type=Path, default=Path('D:/JDK/JDK21'))
    parser.add_argument('--jar-root', type=Path, default=ROOT, help='Root containing packaged service modules')
    parser.add_argument('--jvm-timezone', default='UTC')
    parser.add_argument('--agent', type=Path, required=True)
    parser.add_argument('--prometheus', type=Path, required=True)
    parser.add_argument('--jaeger-url', type=loopback_url, default='http://127.0.0.1:16686')
    parser.add_argument('--otlp-url', type=loopback_url, default='http://127.0.0.1:4318')
    parser.add_argument('--check-outage', action='store_true', help='Opt into the bounded Product stop/recovery check')
    args = parser.parse_args()
    suite = Observability(args)
    result = 1
    try:
        suite.prepare(args)
        token, product, order, entries = suite.golden_path()
        suite.report['traces'] = []
        for entry, downstream in entries:
            observed = retry('Jaeger spans and log correlation for ' + entry['service'],
                             lambda: trace_evidence(suite, args.jaeger_url, entry, downstream), 40)
            suite.report['traces'].append(observed)
        require(len({t['traceId'] for t in suite.report['traces']}) == len(entries), 'Independent roots shared trace ID')
        suite.record('Four agent-generated traces, six correlated service logs and real CLIENT parents of downstream SERVER spans')
        suite.baseline_metrics(token, product, order)
        if args.check_outage:
            suite.outage(token, product)
        else:
            suite.report['outage'] = {'result': 'SKIPPED', 'reason': '--check-outage not supplied'}
        result = 0
    except (Exception, KeyboardInterrupt) as error:
        message = str(error) if isinstance(error, AssertionError) else type(error).__name__
        suite.report['failure'] = message
        print('FAIL: ' + message, flush=True)
    finally:
        try:
            suite.finish_observation()
        except Exception as error:
            suite.report['cleanupFailure'] = type(error).__name__
            result = 1
        suite.report.update(endUtc=six.utc(), result='PASS' if result == 0 else 'FAIL')
        path = suite.run / 'evidence.json'
        path.write_text(json.dumps(suite.report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print('Evidence: ' + str(path), flush=True)
    return result


if __name__ == '__main__':
    raise SystemExit(main())
