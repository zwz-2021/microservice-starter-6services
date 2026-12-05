"""Real local MySQL + four independent JVM HTTP acceptance (Python 3.11+).

Uses pre-created schemas/accounts from an ignored .env and packaged service JARs.
Never creates, drops, resets, or starts/stops MySQL. Test business records are
retained under unique random identities. Only JVMs launched here are stopped.
Evidence and redacted logs are retained in ignored .local/phase1b-<UTC>-<id>/.

Example:
  python scripts/smoke-four-services.py --env-file .env \
    --mysql-client "C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe" \
    --java-home D:/JDK/JDK21
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


ROOT = Path(__file__).resolve().parents[1]
SERVICES = ('user', 'product', 'inventory', 'cart')
TABLES = {'user': 'users', 'product': 'products', 'inventory': 'stocks', 'cart': 'carts'}
CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def free_ports(count):
    # Hold every socket until all ports are selected, avoiding duplicates.
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket()
            sock.bind(('127.0.0.1', 0))
            sockets.append(sock)
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def read_env(path):
    result = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        match = re.match(r'^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)=(.*)$', line)
        if match:
            name, value = match.groups()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            result[name] = value
    return result


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def instant(seconds=600):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


class Acceptance:
    def __init__(self, args):
        self.config = read_env(args.env_file.resolve())
        self.mysql = args.mysql_client.resolve()
        self.java = args.java_home.resolve() / 'bin' / ('java.exe' if os.name == 'nt' else 'java')
        self.jar_root = getattr(args, 'jar_root', ROOT).resolve()
        self.jvm_timezone = args.jvm_timezone
        self.run = ROOT / '.local' / ('phase1b-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3))
        self.run.mkdir(parents=True, exist_ok=False)
        self.ports = dict(zip(SERVICES, free_ports(len(SERVICES))))
        self.processes = {}
        self.logs = []
        self.checks = []
        self.current = 'preflight'
        self.redactions = {value for name, value in self.config.items() if value and ('PASSWORD' in name or 'TOKEN' in name)}
        self.endpoints = {}
        self.environments = {}
        self.initial_pids = {}

    def record(self, name, **evidence):
        self.checks.append({'check': name, 'result': 'PASS', **evidence})
        self.current = name
        print('PASS: ' + name, flush=True)

    def sql(self, service, statement, role='app', denied=False):
        prefix = service.upper()
        account = self.config[prefix + ('_DB_USER' if role == 'app' else '_MIGRATION_USER')]
        password = self.config[prefix + ('_DB_PASSWORD' if role == 'app' else '_MIGRATION_PASSWORD')]
        host, port, schema = self.endpoints[service]
        environment = os.environ.copy()
        environment['MYSQL_PWD'] = password
        command = [str(self.mysql), '--no-defaults', '--protocol=TCP', '--host=' + host,
                   '--port=' + str(port), '--user=' + account, '--database=' + schema,
                   '--batch', '--skip-column-names', '--default-character-set=utf8mb4']
        result = subprocess.run(command, input=statement, text=True, capture_output=True,
                                env=environment, timeout=15, creationflags=CREATE_FLAGS)
        if denied:
            require(result.returncode != 0 and re.search(r'ERROR (1044|1142|1143)\b', result.stderr),
                    f'{service}/{role}: expected database permission denial')
        else:
            require(result.returncode == 0, f'{service}/{role}: local SQL check failed (credentials/output withheld)')
        return result.stdout.strip()

    def call(self, service, method, path, body=None, token=None, internal=None,
             idem=None, expected=200, code=None, with_status=False):
        headers = {'Content-Type': 'application/json', 'X-Request-Id': 'phase1b-' + uuid.uuid4().hex}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if internal:
            headers['X-Service-Token'] = internal
        if idem:
            headers['Idempotency-Key'] = idem
        request = urllib.request.Request(f'http://127.0.0.1:{self.ports[service]}{path}', method=method,
                                         data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status = response.status
            result = json.loads(response.read())
            statuses = (expected,) if isinstance(expected, int) else expected
            require(status in statuses, f'{service} {method} {path}: expected {statuses}, got {status}, code={result.get("code")}')
            require(response.headers.get('X-Request-Id'), f'{service}: missing X-Request-Id')
            if status >= 400:
                require(result.get('requestId') and 'traceId' in result and isinstance(result.get('retryable'), bool),
                        f'{service}: incomplete failure envelope')
            if code:
                require(result.get('code') == code, f'{service} {method} {path}: expected error {code}, got {result.get("code")}')
            return (status, result) if with_status else result

    def start(self, service, label):
        require(service not in self.processes, f'{service}: attempted duplicate process start')
        log = (self.run / f'{service}-{label}.log').open('wb')
        self.logs.append(log)
        jar = self.jar_root / f'{service}-service/target/{service}-service-0.1.0-SNAPSHOT.jar'
        process = subprocess.Popen([str(self.java), '-Duser.timezone=' + self.jvm_timezone, '-jar', str(jar)],
                                   cwd=ROOT, env=self.environments[service], stdout=log,
                                   stderr=subprocess.STDOUT, creationflags=CREATE_FLAGS)
        self.processes[service] = process

    def stop(self, service):
        process = self.processes.pop(service, None)
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)

    def ready(self, service):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            require(self.processes[service].poll() is None, f'{service}: process exited; inspect retained redacted log')
            try:
                if self.call(service, 'GET', '/actuator/health').get('status') == 'UP':
                    return
            except (OSError, AssertionError):
                pass
            time.sleep(0.25)
        raise AssertionError(service + ': health startup timeout')

    def login(self, username, password):
        result = self.call('user', 'POST', '/api/auth/login', {'username': username, 'password': password})
        self.redactions.add(result['accessToken'])
        return result['accessToken']

    def stock(self, product):
        # Test probes use only inventory's own runtime account/schema.
        require(str(uuid.UUID(product)) == product, 'Stock probe requires canonical UUID')
        value = self.sql('inventory', "SELECT available_qty,reserved_qty,sold_qty,version FROM stocks WHERE product_id='" + product + "';")
        require(value, 'Expected persisted stock row')
        return tuple(map(int, value.split('\t')))

    def preflight(self):
        for service in SERVICES:
            for suffix in ('_DB_URL', '_DB_USER', '_DB_PASSWORD', '_MIGRATION_USER', '_MIGRATION_PASSWORD'):
                require(self.config.get(service.upper() + suffix), service + ': missing .env database configuration')
            parsed = urllib.parse.urlsplit(self.config[service.upper() + '_DB_URL'].removeprefix('jdbc:'))
            schema = parsed.path.lstrip('/')
            require(parsed.scheme == 'mysql' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')
                    and schema == 'ms_' + service, service + ': acceptance requires its own local ms_* schema')
            self.endpoints[service] = (parsed.hostname, parsed.port or 3306, schema)
            require((self.jar_root / f'{service}-service/target/{service}-service-0.1.0-SNAPSHOT.jar').is_file(), service + ': package JAR first')
        for name in ('JWT_PUBLIC_KEY_PATH', 'JWT_PRIVATE_KEY_PATH', 'JWT_KID', 'ORDER_SERVICE_TOKEN',
                     'CART_SERVICE_TOKEN', 'INVENTORY_SERVICE_TOKEN', 'ADMIN_USERNAME', 'ADMIN_PASSWORD'):
            require(self.config.get(name), 'Missing .env setting: ' + name)
        require(self.java.is_file() and self.mysql.is_file(), 'JDK21 and MySQL client must exist')
        version = subprocess.run([str(self.java), '-version'], capture_output=True, text=True, timeout=10, creationflags=CREATE_FLAGS)
        require(version.returncode == 0 and re.search(r'version "21(?:\.|\")', version.stderr + version.stdout), 'Acceptance requires JDK21')
        for service in SERVICES:
            environment = os.environ.copy()
            for name in self.config:
                environment.pop(name, None)
            # Exclude unrelated inherited credentials even if the caller exported them.
            for name in list(environment):
                if name.startswith(tuple(s.upper() + '_' for s in SERVICES)) or name.startswith(('ADMIN_', 'JWT_', 'MYSQL_')) or name == 'ORDER_SERVICE_TOKEN':
                    environment.pop(name)
            wanted = {name: value for name, value in self.config.items() if name.startswith(service.upper() + '_')}
            wanted.update({name: self.config[name] for name in ('JWT_PUBLIC_KEY_PATH', 'JWT_KID', 'ORDER_SERVICE_TOKEN')})
            if service == 'user':
                wanted.update({name: self.config[name] for name in ('JWT_PRIVATE_KEY_PATH', 'ADMIN_USERNAME', 'ADMIN_PASSWORD')})
                wanted.update({name: self.config[name] for name in ('SPRING_PROFILES_ACTIVE', 'LOCAL_DEMO_PASSWORDS_ENABLED') if name in self.config})
            if service == 'product':
                wanted.update({name: self.config[name] for name in ('CART_SERVICE_TOKEN', 'INVENTORY_SERVICE_TOKEN')})
            if service in ('inventory', 'cart'):
                wanted[service.upper() + '_SERVICE_TOKEN'] = self.config[service.upper() + '_SERVICE_TOKEN']
                wanted['PRODUCT_BASE_URL'] = f'http://127.0.0.1:{self.ports["product"]}'
            wanted.update({'PORT': str(self.ports[service]), 'BIND_ADDRESS': '127.0.0.1'})
            self.environments[service] = environment | wanted
        self.mysql_version = self.sql('user', 'SELECT VERSION();')
        self.record('Pre-created local schemas, filtered service environments, packaged JARs and JDK21 verified',
                    mysqlVersion=self.mysql_version, databaseEndpoints={s: {'host': v[0], 'port': v[1], 'schema': v[2]} for s, v in self.endpoints.items()})

    def run_checks(self):
        self.preflight()
        self.current = 'fresh Inventory/Cart V1 migration preparation'
        migration_preparation = []
        for service in ('inventory', 'cart'):
            history = self.sql(service, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='flyway_schema_history';")
            if history != '0':
                migration_preparation.append({'service': service, 'preparation': 'SKIPPED_EXISTING_HISTORY'})
                continue
            # Only an untouched schema can safely exercise the original V1 boot.
            # Existing schemas/history are preserved; no reset/clean is attempted.
            tables = self.sql(service, 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE();')
            require(tables == '0', service + ': nonempty schema without Flyway history must be inspected manually')
            self.environments[service]['SPRING_FLYWAY_TARGET'] = '1'
            try:
                self.start(service, 'fresh-v1')
                self.ready(service)
                require(self.sql(service, 'SELECT version FROM flyway_schema_history WHERE success=1 AND version IS NOT NULL;') == '1',
                        service + ': fresh V1 migration was not observed')
                migration_preparation.append({'service': service, 'preparation': 'FRESH_V1_OBSERVED', 'pid': self.processes[service].pid})
            finally:
                self.stop(service)
                self.environments[service].pop('SPRING_FLYWAY_TARGET', None)
        self.record('Fresh Inventory/Cart V1 boot prepared when untouched; existing schema histories preserved', services=migration_preparation)
        self.current = 'four JVM startup and schema isolation'
        for service in SERVICES:
            self.start(service, 'first')
        for service in SERVICES:
            self.ready(service)
        self.initial_pids = {s: p.pid for s, p in self.processes.items()}
        require(len(set(self.initial_pids.values())) == 4, 'Expected four independent JVM PIDs')
        self.record('Four independently started JVMs healthy', ports=self.ports, pids=self.initial_pids)
        for service in SERVICES:
            versions = self.sql(service, 'SELECT version FROM flyway_schema_history WHERE success=1 AND version IS NOT NULL ORDER BY installed_rank;').splitlines()
            require(versions == ['1', '2'], service + ': expected successful Flyway V1/V2')
            self.sql(service, 'SELECT COUNT(*) FROM ' + TABLES[service] + ';')
            for other in SERVICES:
                if service == other:
                    continue
                for role in ('app', 'migrate'):
                    self.sql(service, f'SELECT 1 FROM ms_{other}.{TABLES[other]} LIMIT 0;', role, denied=True)
                self.sql(service, f'UPDATE ms_{other}.{TABLES[other]} SET version=version WHERE 1=0;', denied=True)
        self.record('Four Flyway V1/V2 schemas: own reads succeed, runtime/migration cross-schema reads and runtime writes denied')

        self.current = 'real User authentication and Product HTTP setup'
        admin = self.login(self.config['ADMIN_USERNAME'], self.config['ADMIN_PASSWORD'])
        password = secrets.token_urlsafe(24)
        self.redactions.add(password)
        username = 'phase1b_' + uuid.uuid4().hex[:20]
        identity = self.call('user', 'POST', '/api/users/register', {'username': username, 'password': password}, expected=201)
        user_token = self.login(username, password)
        require(self.call('user', 'GET', '/api/users/me', token=user_token)['id'] == identity['id'], 'Authenticated User identity mismatch')
        order_token = self.config['ORDER_SERVICE_TOKEN']
        self.current = 'Inventory/Cart internal caller authorization'
        inventory_probe = '/internal/inventory/reservations/by-order/' + str(uuid.uuid4())
        cart_probe = f'/internal/carts/{identity["id"]}/snapshot?expectedVersion=0'
        for service, path in (('inventory', inventory_probe), ('cart', cart_probe)):
            self.call(service, 'GET', path, expected=401, code='INVALID_SERVICE_CREDENTIAL')
            self.call(service, 'GET', path, token=user_token, expected=401, code='INVALID_SERVICE_CREDENTIAL')
            self.call(service, 'GET', path, internal=self.config[service.upper() + '_SERVICE_TOKEN'], expected=403, code='FORBIDDEN')
        self.record('Inventory/Cart internal APIs reject absent credentials and user JWTs with 401, valid non-Order callers with 403')

        def product(label, status='ON_SALE'):
            return self.call('product', 'POST', '/api/admin/products',
                             {'name': 'phase1b-' + label + '-' + uuid.uuid4().hex[:10], 'description': 'Retained local HTTP acceptance record',
                              'unitPrice': '39.90', 'currency': 'CNY', 'status': status},
                             token=admin, idem='product:' + str(uuid.uuid4()), expected=201)

        products = {label: product(label, 'OFF_SALE' if label == 'offline' else 'ON_SALE') for label in ('batch-a', 'batch-b', 'race', 'race-init', 'cart', 'offline', 'dependency')}
        require(self.call('product', 'GET', '/api/products/' + products['cart']['id'])['status'] == 'ON_SALE', 'Real Product read failed')
        listing = self.call('product', 'GET', '/api/products?q=' + urllib.parse.quote(products['cart']['name']))
        require(any(p['id'] == products['cart']['id'] for p in listing['items']), 'Product browse did not return new on-sale product')
        self.record('Real User registration/login/JWT and persistent Product create/browse HTTP')

        def initialize(pid, quantity, key=None, expected=201):
            return self.call('inventory', 'PUT', f'/api/admin/inventory/{pid}/stock', {'initialQty': quantity},
                             token=admin, idem=key or 'initial:' + str(uuid.uuid4()), expected=expected)

        self.current = 'Inventory real Product dependency and stock management'
        missing = str(uuid.uuid4())
        initialize(missing, 1, expected=404)
        require(self.sql('inventory', "SELECT COUNT(*) FROM stocks WHERE product_id='" + missing + "';") == '0', 'Missing Product must not create stock')
        self.call('inventory', 'PUT', f'/api/admin/inventory/{products["batch-a"]["id"]}/stock', {'initialQty': 1}, token=user_token,
                  idem='forbidden:' + str(uuid.uuid4()), expected=403)
        offline_stock = initialize(products['offline']['id'], 0)
        require(offline_stock['availableQty'] == 0, 'Inventory initialization should allow existing OFF_SALE Product')
        a, b, c, cart_product = (products[name]['id'] for name in ('batch-a', 'batch-b', 'race', 'cart'))
        init_key = 'initial:' + str(uuid.uuid4())
        initial = initialize(a, 10, init_key)
        require(initialize(a, 10, init_key, expected=200) == initial, 'Inventory initialization replay differs')
        initialize(a, 11, init_key, expected=409)
        initialize(a, 10, expected=409)
        initialize(b, 1)
        initialize(c, 8)
        adjustment_key = 'adjust:' + str(uuid.uuid4())
        adjustment_body = {'delta': 10, 'expectedVersion': initial['version'], 'reason': 'local acceptance replenishment'}
        adjustment = self.call('inventory', 'POST', f'/api/admin/inventory/{a}/adjustments', adjustment_body, token=admin, idem=adjustment_key, expected=201)
        require(adjustment['stock']['availableQty'] == 20, 'Adjustment quantity mismatch')
        require(self.call('inventory', 'POST', f'/api/admin/inventory/{a}/adjustments', adjustment_body, token=admin, idem=adjustment_key, expected=201) == adjustment,
                'Adjustment replay changed response')
        self.call('inventory', 'POST', f'/api/admin/inventory/{a}/adjustments', adjustment_body | {'delta': 11}, token=admin, idem=adjustment_key,
                  expected=409, code='IDEMPOTENCY_CONFLICT')
        self.call('inventory', 'POST', f'/api/admin/inventory/{a}/adjustments', adjustment_body, token=admin, idem='stale:' + str(uuid.uuid4()),
                  expected=409, code='VERSION_CONFLICT')
        self.call('inventory', 'POST', f'/api/admin/inventory/{a}/adjustments', adjustment_body | {'delta': -100, 'expectedVersion': adjustment['stock']['version']},
                  token=admin, idem='negative:' + str(uuid.uuid4()), expected=409, code='STOCK_ADJUSTMENT_CONFLICT')
        public = self.call('inventory', 'GET', '/api/inventory/' + a)
        require(set(public) == {'productId', 'availableQty', 'updatedAt'} and public['availableQty'] == 20, 'Public Inventory leaked private stock fields')
        self.record('Inventory real Product existence validation, OFF_SALE initialization, stock ledger, CAS, idempotency and public field boundary')

        self.current = 'concurrent same-key Inventory initialization'
        race_init_product = products['race-init']['id']
        race_init_key = 'initial-race:' + str(uuid.uuid4())
        race_init_barrier = threading.Barrier(4)

        def initialize_compete(_):
            race_init_barrier.wait(timeout=10)
            return self.call('inventory', 'PUT', f'/api/admin/inventory/{race_init_product}/stock', {'initialQty': 7},
                             token=admin, idem=race_init_key, expected=(200, 201), with_status=True)

        with ThreadPoolExecutor(max_workers=4) as executor:
            init_race = list(executor.map(initialize_compete, range(4)))
        require(sorted(status for status, _ in init_race) == [200, 200, 200, 201], 'Same-key initialization must create once and replay three times')
        require(all(body == init_race[0][1] for _, body in init_race), 'Concurrent initialization did not return one original stock result')
        require(self.stock(race_init_product) == (7, 0, 0, 0), 'Concurrent same-key initialization changed stock more than once')
        require(self.sql('inventory', "SELECT COUNT(*) FROM stock_adjustments WHERE product_id='" + race_init_product + "' AND kind='INITIAL';") == '1',
                'Concurrent same-key initialization created multiple ledger rows')
        self.record('Four concurrent same-key Inventory initializations: one 201, three 200, seven units once and one INITIAL ledger row',
                    contenders=4, created=1, replays=3, initialLedgerRows=1)

        self.current = 'Cart empty snapshot and real Product failure/recovery'
        cart = self.call('cart', 'GET', '/api/cart', token=user_token)
        require(cart['id'] is None and cart['version'] == 0 and cart['items'] == [], 'Expected virtual empty Cart')
        self.call('cart', 'GET', '/api/cart', expected=401)
        self.call('cart', 'GET', f'/internal/carts/{identity["id"]}/snapshot?expectedVersion=0', internal=order_token, expected=409, code='CART_EMPTY')
        self.call('cart', 'POST', '/api/cart/items', {'productId': missing, 'quantity': 1, 'expectedVersion': 0}, token=user_token,
                  idem='missing:' + str(uuid.uuid4()), expected=404)
        self.call('cart', 'POST', '/api/cart/items', {'productId': products['offline']['id'], 'quantity': 1, 'expectedVersion': 0}, token=user_token,
                  idem='offline:' + str(uuid.uuid4()), expected=409, code='PRODUCT_NOT_PURCHASABLE')
        replay_identity = self.call('user', 'POST', '/api/users/register',
                                    {'username': 'phase1b_' + uuid.uuid4().hex[:20], 'password': password}, expected=201)
        replay_token = self.login(replay_identity['username'], password)
        replay_body = {'productId': cart_product, 'quantity': 1, 'expectedVersion': 0}
        replay_key = 'offline-replay:' + str(uuid.uuid4())
        replay_cart = self.call('cart', 'POST', '/api/cart/items', replay_body, token=replay_token, idem=replay_key)
        self.stop('product')
        # Dependency discovery must not become a startup/health dependency.
        for service in ('inventory', 'cart'):
            self.stop(service)
            self.start(service, 'product-offline')
            self.ready(service)
        require(initialize(a, 10, init_key, expected=200) == initial, 'Inventory replay depended on Product availability')
        require(self.call('cart', 'POST', '/api/cart/items', replay_body, token=replay_token, idem=replay_key) == replay_cart,
                'Cart replay depended on Product availability')
        self.call('inventory', 'PUT', f'/api/admin/inventory/{products["dependency"]["id"]}/stock', {'initialQty': 1}, token=admin,
                  idem='down:' + str(uuid.uuid4()), expected=(503, 504))
        self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 1, 'expectedVersion': 0}, token=user_token,
                  idem='down:' + str(uuid.uuid4()), expected=(503, 504))
        require(self.call('cart', 'GET', '/api/cart', token=user_token)['version'] == 0, 'Dependency failure modified Cart')
        require(self.sql('inventory', "SELECT COUNT(*) FROM stocks WHERE product_id='" + products['dependency']['id'] + "';") == '0', 'Dependency failure modified Inventory')
        self.start('product', 'dependency-recovered')
        self.ready('product')
        initialize(products['dependency']['id'], 1)
        self.record('Inventory/Cart start healthy with Product offline; persisted replays succeed, new writes fail without effects, Product restart restores operation')

        def reserve(body, key, expected=201, code=None, with_status=False):
            return self.call('inventory', 'POST', '/internal/inventory/reservations', body, internal=order_token, idem=key,
                             expected=expected, code=code, with_status=with_status)

        def transition(order, operation, key=None, reason='CANCELLED', expected=200, code=None):
            return self.call('inventory', 'POST', f'/internal/inventory/reservations/by-order/{order}/{operation}',
                             {} if operation == 'confirm' else {'reason': reason}, internal=order_token,
                             idem=key or operation + ':' + str(uuid.uuid4()), expected=expected, code=code)

        self.current = 'Inventory atomic batch rollback and reservation fingerprint'
        before = {pid: self.stock(pid) for pid in (a, b)}
        insufficient = {'orderId': str(uuid.uuid4()), 'items': [{'productId': a, 'quantity': 2}, {'productId': b, 'quantity': 2}], 'expiresAt': instant()}
        reserve(insufficient, 'reserve:' + insufficient['orderId'], expected=409, code='INSUFFICIENT_STOCK')
        require({pid: self.stock(pid) for pid in (a, b)} == before, 'Insufficient batch partially mutated stock')
        self.call('inventory', 'GET', f'/internal/inventory/reservations/by-order/{insufficient["orderId"]}', internal=order_token, expected=404, code='RESERVATION_NOT_FOUND')
        uninitialized = {'orderId': str(uuid.uuid4()), 'items': [{'productId': a, 'quantity': 1}, {'productId': cart_product, 'quantity': 1}], 'expiresAt': instant()}
        reserve(uninitialized, 'reserve:' + uninitialized['orderId'], expected=409, code='STOCK_NOT_INITIALIZED')
        require(self.stock(a) == before[a], 'Uninitialized batch partially mutated stock')
        batch = {'orderId': str(uuid.uuid4()), 'items': [{'productId': a, 'quantity': 1}, {'productId': b, 'quantity': 1}], 'expiresAt': instant()}
        batch_key = 'reserve:' + batch['orderId']
        batch_result = reserve(batch, batch_key)
        require(reserve(batch | {'items': list(reversed(batch['items']))}, batch_key, expected=200) == batch_result, 'Batch order changed request fingerprint')
        require(reserve(batch, 'another:' + str(uuid.uuid4()), expected=200) == batch_result, 'Same order/request with new key must reuse reservation')
        reserve(batch | {'expiresAt': instant(900)}, batch_key, expected=409, code='IDEMPOTENCY_CONFLICT')
        reserve(batch | {'orderId': str(uuid.uuid4())}, batch_key, expected=409, code='IDEMPOTENCY_CONFLICT')
        transition(batch['orderId'], 'release')
        require(self.stock(a)[:3] == before[a][:3] and self.stock(b)[:3] == before[b][:3], 'Batch release failed to restore quantity')
        self.record('Inventory insufficient/uninitialized batches roll back every row; canonical batch replay, order/key fingerprint and batch release verified')

        self.current = 'real concurrent Inventory reservation race'
        attempts = [{'orderId': str(uuid.uuid4()), 'items': [{'productId': c, 'quantity': 1}], 'expiresAt': instant()} for _ in range(16)]

        def compete(body):
            for attempt in range(4):
                status, result = reserve(body, 'reserve:' + body['orderId'], expected=(200, 201, 409, 503), with_status=True)
                if status != 503:
                    if status == 409:
                        require(result['code'] == 'INSUFFICIENT_STOCK', 'Reservation race produced unexpected conflict')
                    return status, result, body
                require(result['code'] == 'STOCK_BUSY', 'Reservation race produced unexpected availability failure')
                time.sleep(0.1 * (attempt + 1))
            raise AssertionError('Reservation race remained STOCK_BUSY after bounded same-key retries')

        with ThreadPoolExecutor(max_workers=8) as executor:
            outcomes = list(executor.map(compete, attempts))
        winners = [(result, body) for status, result, body in outcomes if status in (200, 201)]
        require(len(winners) == 8 and sum(status == 409 for status, _, _ in outcomes) == 8, 'Concurrent race must allocate exactly eight units')
        require(self.stock(c)[:3] == (0, 8, 0), 'Concurrent reservation oversold or lost stock')
        require(sum(self.stock(c)[:3]) == 8, 'Concurrent inventory conservation failed')
        confirmed_body, released_body = winners[0][1], winners[1][1]
        confirm_key = 'confirm:' + confirmed_body['orderId']
        confirmed = transition(confirmed_body['orderId'], 'confirm', confirm_key)
        require(confirmed['status'] == 'CONFIRMED', 'Expected CONFIRMED reservation')
        require(transition(confirmed_body['orderId'], 'confirm', confirm_key) == confirmed, 'Confirm same-key replay differs')
        require(transition(confirmed_body['orderId'], 'confirm')['status'] == 'CONFIRMED', 'Confirm new-key terminal replay failed')
        transition(confirmed_body['orderId'], 'release', expected=409, code='STATE_CONFLICT')
        require(reserve(confirmed_body, 'reserve:' + confirmed_body['orderId'], expected=200)['status'] == 'CONFIRMED', 'Reserve replay resurrected confirmed stock')
        release_key = 'release:' + released_body['orderId']
        released = transition(released_body['orderId'], 'release', release_key)
        require(released['status'] == 'RELEASED' and released['terminalReason'] == 'CANCELLED', 'Expected RELEASED reservation')
        require(transition(released_body['orderId'], 'release', release_key) == released, 'Release same-key replay differs')
        require(transition(released_body['orderId'], 'release', reason='EXPIRED') == released, 'Release must preserve first terminal reason')
        transition(released_body['orderId'], 'release', release_key, reason='EXPIRED', expected=409, code='IDEMPOTENCY_CONFLICT')
        transition(released_body['orderId'], 'confirm', expected=409, code='STATE_CONFLICT')
        for _, body in winners[2:]:
            transition(body['orderId'], 'release')
        require(self.stock(c)[:3] == (7, 0, 1), 'Confirm/release repeated or lost stock mutation')
        self.record('Sixteen concurrent HTTP reservations for eight units: eight accepted/eight insufficient; confirm/release idempotency, terminal conflicts and conservation',
                    contenders=16, workers=8, accepted=8, insufficient=8, finalStock={'available': 7, 'reserved': 0, 'sold': 1})

        self.current = 'Inventory release-before-reserve fence and expiration protection'
        fenced_order = str(uuid.uuid4())
        fenced = transition(fenced_order, 'release', reason='EXPIRED')
        require(fenced['status'] == 'EXPIRED' and fenced['items'] == [] and fenced['expiresAt'] is None, 'Release-before-reserve fence shape mismatch')
        fenced_body = {'orderId': fenced_order, 'items': [{'productId': a, 'quantity': 1}], 'expiresAt': instant()}
        reserve(fenced_body, 'reserve:' + fenced_order, expected=409, code='STATE_CONFLICT')
        expired_new = {'orderId': str(uuid.uuid4()), 'items': [{'productId': a, 'quantity': 1}], 'expiresAt': instant(-10)}
        reserve(expired_new, 'reserve:' + expired_new['orderId'], expected=409, code='STATE_CONFLICT')
        expires = {'orderId': str(uuid.uuid4()), 'items': [{'productId': a, 'quantity': 1}], 'expiresAt': instant(2)}
        expires_key = 'reserve:' + expires['orderId']
        reserve(expires, expires_key)
        reserved_before = self.stock(a)
        remaining = datetime.fromisoformat(expires['expiresAt'].replace('Z', '+00:00')).timestamp() - time.time()
        if remaining > 0:
            time.sleep(remaining + 0.3)
        require(self.call('inventory', 'GET', f'/internal/inventory/reservations/by-order/{expires["orderId"]}', internal=order_token)['status'] == 'RESERVED', 'Inventory automatically released expired reservation')
        require(self.stock(a) == reserved_before, 'Expiry changed stock without explicit compensation')
        require(reserve(expires, expires_key, expected=200)['status'] == 'RESERVED', 'Expired existing request replay should retain state')
        require(transition(expires['orderId'], 'confirm')['status'] == 'CONFIRMED', 'Late verified payment confirmation should retain allocated stock')
        self.record('Release-before-reserve fence prevents resurrection; new expired reserve rejected; existing expiry retains stock and permits explicit confirmation')

        self.current = 'Cart CRUD, version and idempotency with real Product validation'
        add_key = 'add:' + str(uuid.uuid4())
        add_body = {'productId': cart_product, 'quantity': 2, 'expectedVersion': 0}
        cart = self.call('cart', 'POST', '/api/cart/items', add_body, token=user_token, idem=add_key)
        require(cart['version'] == 1 and cart['items'][0]['quantity'] == 2 and cart['items'][0]['itemRevision'] == 1, 'Cart initial add/version mismatch')
        require(self.call('cart', 'POST', '/api/cart/items', add_body, token=user_token, idem=add_key) == cart, 'Cart add replay changed result')
        self.call('cart', 'POST', '/api/cart/items', add_body | {'quantity': 3}, token=user_token, idem=add_key, expected=409, code='IDEMPOTENCY_CONFLICT')
        self.call('cart', 'POST', '/api/cart/items', add_body, token=user_token, idem='stale:' + str(uuid.uuid4()), expected=409, code='VERSION_CONFLICT')
        self.current = 'concurrent same-key Cart PATCH'
        patch_version = cart['version']
        patch_key = 'patch-race:' + str(uuid.uuid4())
        patch_body = {'quantity': 3, 'expectedVersion': patch_version}
        patch_barrier = threading.Barrier(4)

        def patch_compete(_):
            patch_barrier.wait(timeout=10)
            return self.call('cart', 'PATCH', '/api/cart/items/' + cart_product, patch_body,
                             token=user_token, idem=patch_key, with_status=True)

        with ThreadPoolExecutor(max_workers=4) as executor:
            patch_race = list(executor.map(patch_compete, range(4)))
        require(all(status == 200 and body == patch_race[0][1] for status, body in patch_race), 'Concurrent same-key PATCH did not return one original response')
        cart = patch_race[0][1]
        require(cart['version'] == patch_version + 1 and cart['items'][0]['quantity'] == 3
                and cart['items'][0]['itemRevision'] == patch_version + 1, 'Concurrent same-key PATCH advanced state more than once')
        require(self.call('cart', 'GET', '/api/cart', token=user_token) == cart, 'Concurrent same-key PATCH persisted unexpected state')
        require(self.sql('cart', "SELECT version FROM carts WHERE user_id='" + identity['id'] + "';") == str(patch_version + 1),
                'Concurrent same-key PATCH advanced persisted version more than once')
        self.record('Four concurrent same-key Cart PATCH commands: four 200 original responses, one version/revision increment',
                    contenders=4, successfulResponses=4, versionIncrements=1)
        unchanged = self.call('cart', 'DELETE', f'/api/cart/items/{missing}?expectedVersion={cart["version"]}', token=user_token, idem='noop:' + str(uuid.uuid4()))
        require(unchanged == cart, 'Deleting absent item should preserve Cart version')
        self.call('cart', 'GET', f'/internal/carts/{identity["id"]}/snapshot?expectedVersion=0', internal=order_token, expected=409, code='CART_VERSION_MISMATCH')
        self.call('cart', 'GET', f'/internal/carts/{identity["id"]}/snapshot?expectedVersion={cart["version"]}', token=user_token, expected=401, code='INVALID_SERVICE_CREDENTIAL')
        current_product = self.call('product', 'PATCH', '/api/admin/products/' + cart_product,
                                    {'expectedVersion': products['cart']['version'], 'status': 'OFF_SALE'}, token=admin, idem='offline:' + str(uuid.uuid4()))
        self.call('cart', 'PATCH', '/api/cart/items/' + cart_product, {'quantity': 4, 'expectedVersion': cart['version']}, token=user_token,
                  idem='increase:' + str(uuid.uuid4()), expected=409, code='PRODUCT_NOT_PURCHASABLE')
        self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 1, 'expectedVersion': cart['version']}, token=user_token,
                  idem='increase:' + str(uuid.uuid4()), expected=409, code='PRODUCT_NOT_PURCHASABLE')
        cart = self.call('cart', 'PATCH', '/api/cart/items/' + cart_product, {'quantity': 1, 'expectedVersion': cart['version']}, token=user_token, idem='decrease:' + str(uuid.uuid4()))
        require(cart['items'][0]['quantity'] == 1, 'OFF_SALE Cart quantity decrease failed')
        cart = self.call('cart', 'DELETE', f'/api/cart/items/{cart_product}?expectedVersion={cart["version"]}', token=user_token, idem='delete:' + str(uuid.uuid4()))
        require(cart['items'] == [], 'Cart delete failed')
        self.call('product', 'PATCH', '/api/admin/products/' + cart_product, {'expectedVersion': current_product['version'], 'status': 'ON_SALE'}, token=admin, idem='online:' + str(uuid.uuid4()))
        cart = self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 1, 'expectedVersion': cart['version']}, token=user_token, idem='readd:' + str(uuid.uuid4()))
        self.record('Cart authenticated CRUD, canonical virtual empty response, stale versions/idempotency and OFF_SALE increase rejection/decrease/delete acceptance')

        def snapshot(version):
            return self.call('cart', 'GET', f'/internal/carts/{identity["id"]}/snapshot?expectedVersion={version}', internal=order_token)

        def cleanup(body, key, expected=200, code=None):
            return self.call('cart', 'POST', f'/internal/carts/{identity["id"]}/checkout-cleanup', body, internal=order_token, idem=key, expected=expected, code=code)

        self.current = 'Cart consistent snapshots, ABA protection and durable cleanup deduplication'
        old_snapshot = snapshot(cart['version'])
        require(old_snapshot['items'] == cart['items'] and old_snapshot['cartVersion'] == cart['version'], 'Snapshot version/items mismatch')
        cart = self.call('cart', 'DELETE', f'/api/cart/items/{cart_product}?expectedVersion={cart["version"]}', token=user_token, idem='aba-delete:' + str(uuid.uuid4()))
        cart = self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 1, 'expectedVersion': cart['version']}, token=user_token, idem='aba-add:' + str(uuid.uuid4()))
        require(cart['items'][0]['itemRevision'] > old_snapshot['items'][0]['itemRevision'], 'Delete/re-add reused revision (ABA)')
        old_cleanup = {'orderId': str(uuid.uuid4()), 'items': old_snapshot['items']}
        old_key = 'cleanup:' + old_cleanup['orderId']
        skipped = cleanup(old_cleanup, old_key)
        require(skipped['removedProductIds'] == [] and skipped['skippedProductIds'] == [cart_product] and skipped['cartVersion'] == cart['version'], 'Old snapshot removed ABA replacement')
        require(cleanup(old_cleanup, old_key) == skipped and cleanup(old_cleanup, 'newkey:' + str(uuid.uuid4())) == skipped, 'Cleanup order deduplication failed')
        cleanup(old_cleanup | {'items': [old_snapshot['items'][0] | {'quantity': 2}]}, old_key, expected=409, code='IDEMPOTENCY_CONFLICT')
        bought = snapshot(cart['version'])
        purchased_cleanup = {'orderId': str(uuid.uuid4()), 'items': bought['items']}
        purchased_key = 'cleanup:' + purchased_cleanup['orderId']
        removed = cleanup(purchased_cleanup, purchased_key)
        require(removed['removedProductIds'] == [cart_product] and removed['skippedProductIds'] == [] and removed['cartVersion'] == cart['version'] + 1, 'Matching snapshot cleanup failed')
        cart = self.call('cart', 'GET', '/api/cart', token=user_token)
        require(cart['items'] == [], 'Checkout cleanup did not delete purchased item')
        cart = self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 2, 'expectedVersion': cart['version']}, token=user_token, idem='after-cleanup:' + str(uuid.uuid4()))
        require(cleanup(purchased_cleanup, purchased_key) == removed, 'Cleanup replay did not return original stored result')
        require(self.call('cart', 'GET', '/api/cart', token=user_token) == cart, 'Cleanup replay removed later addition')

        def cart_compete(_):
            return self.call('cart', 'POST', '/api/cart/items', {'productId': cart_product, 'quantity': 1, 'expectedVersion': cart['version']}, token=user_token,
                             idem='cart-race:' + str(uuid.uuid4()), expected=(200, 409), with_status=True)

        with ThreadPoolExecutor(max_workers=2) as executor:
            cart_race = list(executor.map(cart_compete, range(2)))
        require(sorted(status for status, _ in cart_race) == [200, 409], 'Concurrent same-version Cart changes should have one winner')
        require(next(body for status, body in cart_race if status == 409)['code'] == 'VERSION_CONFLICT', 'Cart race conflict code mismatch')
        cart = self.call('cart', 'GET', '/api/cart', token=user_token)
        require(cart['items'][0]['quantity'] == 3, 'Concurrent Cart update lost/duplicated quantity')
        self.record('Cart snapshot consistency, delete/re-add ABA protection, cleanup order deduplication/replay and concurrent version CAS')

        self.current = 'four-service restart persistence'
        persisted_stock = self.stock(c)
        persisted_cart = cart
        previous_pids = {s: p.pid for s, p in self.processes.items()}
        for service in reversed(SERVICES):
            self.stop(service)
        for service in SERVICES:
            self.start(service, 'restarted')
        for service in SERVICES:
            self.ready(service)
            require(self.processes[service].pid != previous_pids[service], service + ': restart did not produce a new process')
        user_token = self.login(username, password)
        require(self.call('user', 'GET', '/api/users/me', token=user_token)['id'] == identity['id'], 'User identity not durable')
        require(self.call('product', 'GET', '/api/products/' + cart_product)['status'] == 'ON_SALE', 'Product state not durable')
        require(self.stock(c) == persisted_stock, 'Inventory stock not durable')
        require(self.call('inventory', 'GET', f'/internal/inventory/reservations/by-order/{confirmed_body["orderId"]}', internal=order_token)['status'] == 'CONFIRMED', 'Confirmed reservation not durable')
        require(self.call('inventory', 'GET', f'/internal/inventory/reservations/by-order/{released_body["orderId"]}', internal=order_token)['status'] == 'RELEASED', 'Released reservation not durable')
        require(self.call('cart', 'GET', '/api/cart', token=user_token) == persisted_cart, 'Cart state not durable')
        require(cleanup(purchased_cleanup, purchased_key) == removed, 'Checkout deduplication not durable')
        require(transition(confirmed_body['orderId'], 'confirm', confirm_key) == confirmed, 'Confirm deduplication not durable')
        self.record('All four restarted JVMs retain User/Product/Inventory/Cart state and operation deduplication',
                    previousPids=previous_pids, restartedPids={s: p.pid for s, p in self.processes.items()})

    def finish(self, error=None):
        # Never act on a process that was not started and retained by this instance.
        for service in reversed(SERVICES):
            self.stop(service)
        for log in self.logs:
            log.close()
        for path in self.run.glob('*.log'):
            value = path.read_text(encoding='utf-8', errors='replace')
            for secret in sorted(self.redactions, key=len, reverse=True):
                value = value.replace(secret, '[REDACTED]')
            # Cover unexpected JWTs even if emitted before the HTTP client saw them.
            value = re.sub(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[REDACTED_JWT]', value)
            path.write_text(value, encoding='utf-8')
        if error is None:
            for service, port in self.ports.items():
                with socket.socket() as sock:
                    sock.settimeout(1)
                    require(sock.connect_ex(('127.0.0.1', port)) != 0, service + ': own JVM listener still running')
            for host, port, _ in set(self.endpoints.values()):
                with socket.create_connection((host, port), timeout=2):
                    pass
            self.record('Only validation JVMs stopped; existing local MySQL listeners remain available')
        report = {'result': 'FAIL' if error else 'PASS', 'timeUtc': datetime.now(timezone.utc).isoformat(),
                  'jvmTimezone': self.jvm_timezone,
                  'scope': 'Four business JVMs and existing local MySQL; no Order/Payment implementation',
                  'retainedBusinessTestData': True, 'checks': self.checks,
                  'serviceLogs': sorted(path.name for path in self.run.glob('*.log'))}
        if error:
            # Keep arbitrary subprocess/HTTP exception messages out of evidence.
            report.update({'failedDuring': self.current, 'errorType': type(error).__name__})
        (self.run / 'evidence.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print('Evidence: ' + str(self.run / 'evidence.json'), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env')
    parser.add_argument('--mysql-client', type=Path, default=Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe'))
    parser.add_argument('--java-home', type=Path, default=Path('D:/JDK/JDK21'))
    parser.add_argument('--jvm-timezone', default='UTC', help='JVM default timezone for every validation service process')
    args = parser.parse_args()
    acceptance = Acceptance(args)
    error = None
    try:
        acceptance.run_checks()
    except Exception as failure:
        error = failure
    finally:
        try:
            acceptance.finish(error)
        except Exception as cleanup_failure:
            # Always retain a failure report if a shutdown/listener check fails.
            if error is None:
                error = cleanup_failure
            acceptance.finish(error)
    if error:
        if isinstance(error, AssertionError):
            print('FAIL: ' + str(error), flush=True)
        else:
            print('FAIL: ' + type(error).__name__ + ' during ' + acceptance.current + '; inspect retained redacted logs', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
