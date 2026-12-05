"""Real MySQL + two independent JVM acceptance. Never connects to an existing DB.

Requires Python 3.11+, cryptography, packaged JARs, JDK21, MySQL 8.4 zip binaries.
Each run uses a NEW retained .local/smoke-<id> datadir and random secrets/ports.
No database is deleted, reset, or attached from another environment.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-home', type=Path, required=True)
    parser.add_argument('--java-home', type=Path, required=True)
    args = parser.parse_args()
    run = ROOT / '.local' / ('smoke-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3))
    run.mkdir(parents=True, exist_ok=False)
    mysql = args.mysql_home.resolve() / 'bin' / ('mysql.exe' if os.name == 'nt' else 'mysql')
    mysqladmin = args.mysql_home.resolve() / 'bin' / ('mysqladmin.exe' if os.name == 'nt' else 'mysqladmin')
    mysqld = args.mysql_home.resolve() / 'bin' / ('mysqld.exe' if os.name == 'nt' else 'mysqld')
    java = args.java_home.resolve() / 'bin' / ('java.exe' if os.name == 'nt' else 'java')
    creation = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    processes = {}
    evidence = []
    ports = {s: free_port() for s in ('mysql', 'user', 'product')}
    credentials = {k: secrets.token_hex(24) for k in ('root', 'user_app', 'user_migrate', 'product_app', 'product_migrate', 'admin', 'order', 'cart', 'inventory')}
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = run / 'private.pem'
    public = run / 'public.pem'
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    environment = os.environ.copy()
    # Intentionally independent: Product receives neither User private key nor DB credentials.
    common = {'JWT_PUBLIC_KEY_PATH': str(public), 'JWT_KID': 'smoke-key', 'BIND_ADDRESS': '127.0.0.1', 'ORDER_SERVICE_TOKEN': credentials['order']}
    service_envs = {}
    for service in ('user', 'product'):
        env = environment | common | {
            'PORT': str(ports[service]),
            f'{service.upper()}_DB_URL': f'jdbc:mysql://127.0.0.1:{ports["mysql"]}/ms_{service}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&connectTimeout=1000&socketTimeout=2000&allowPublicKeyRetrieval=true&useSSL=false',
            f'{service.upper()}_DB_USER': service + '_app',
            f'{service.upper()}_DB_PASSWORD': credentials[service + '_app'],
            f'{service.upper()}_MIGRATION_USER': service + '_migrate',
            f'{service.upper()}_MIGRATION_PASSWORD': credentials[service + '_migrate'],
        }
        # Remove inherited secrets unrelated to the selected process.
        for name in list(env):
            if (name.startswith(('USER_DB_', 'USER_MIGRATION_', 'PRODUCT_DB_', 'PRODUCT_MIGRATION_')) and not name.startswith(service.upper() + '_')) or name in ('ADMIN_USERNAME', 'ADMIN_PASSWORD', 'JWT_PRIVATE_KEY_PATH'):
                env.pop(name)
        if service == 'user':
            env |= {'JWT_PRIVATE_KEY_PATH': str(private), 'ADMIN_USERNAME': 'smoke_admin', 'ADMIN_PASSWORD': credentials['admin']}
        else:
            env |= {'CART_SERVICE_TOKEN': credentials['cart'], 'INVENTORY_SERVICE_TOKEN': credentials['inventory']}
        service_envs[service] = env

    def record(name, **details):
        evidence.append({'check': name, 'result': 'PASS', **details})
        print('PASS:', name, flush=True)

    def sql(statement, user='root', schema=None, success=True):
        env = os.environ.copy()
        if user in credentials:
            env['MYSQL_PWD'] = credentials[user]
        else:
            env.pop('MYSQL_PWD', None)
        command = [str(mysql), '--protocol=TCP', '--host=127.0.0.1', f'--port={ports["mysql"]}', '--user=' + user, '--batch', '--skip-column-names', '--default-character-set=utf8mb4']
        if schema:
            command.append(schema)
        result = subprocess.run(command, input=statement, text=True, capture_output=True, env=env, creationflags=creation, timeout=15)
        if success and result.returncode:
            raise AssertionError('SQL command failed; inspect retained private test environment')
        if not success:
            assert result.returncode != 0, 'Expected DB permission/constraint rejection'
        return result.stdout.strip()

    def call(service, method, path, body=None, token=None, idem=None, internal=None, expected=200, code=None, raw=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if idem:
            headers['Idempotency-Key'] = idem
        if internal:
            headers['X-Service-Token'] = internal
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f'http://127.0.0.1:{ports[service]}{path}', data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            status = response.status
            result = json.loads(response.read())
            assert status == expected, f'{service} {method} {path}: expected {expected}, got {status}; code={result.get("code")}'
            assert response.headers.get('X-Request-Id'), 'Missing correlation ID'
            if code:
                assert result['code'] == code and result['requestId'] and 'traceId' in result
            return result

    def start(service, extra=None, label=None):
        log = (run / f'{label or service}.log').open('wb')
        env = service_envs[service] | (extra or {})
        jar = ROOT / f'{service}-service/target/{service}-service-0.1.0-SNAPSHOT.jar'
        process = subprocess.Popen([str(java), '-Duser.timezone=UTC', '-jar', str(jar)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=creation)
        processes[service] = process
        return process

    def stop(service, require_shutdown=False):
        process = processes.pop(service, None)
        if process is not None and process.poll() is None:
            if service == 'mysql':
                env = os.environ.copy()
                env.pop('MYSQL_PWD', None)
                if 'root' in credentials:
                    env['MYSQL_PWD'] = credentials['root']
                shutdown = subprocess.run([str(mysqladmin), '--protocol=TCP', '--host=127.0.0.1', f'--port={ports["mysql"]}', '--user=root', 'shutdown'], env=env, capture_output=True, creationflags=creation, timeout=20)
                if shutdown.returncode:
                    process.terminate()
                if require_shutdown:
                    assert shutdown.returncode == 0, 'MySQL graceful shutdown failed'
            else:
                process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
            if service == 'mysql':
                # A launcher exit alone is insufficient on Windows: prove the listener is gone.
                with socket.socket() as sock:
                    sock.settimeout(1)
                    assert sock.connect_ex(('127.0.0.1', ports['mysql'])) != 0, 'MySQL child/listener still alive'

    def ready(service):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if processes[service].poll() is not None:
                raise AssertionError(f'{service} exited; see {run / (service + ".log")}')
            try:
                if call(service, 'GET', '/actuator/health')['status'] == 'UP':
                    return
            except (OSError, AssertionError):
                pass
            time.sleep(0.3)
        raise AssertionError(f'{service} startup timeout')

    def login(username, password):
        return call('user', 'POST', '/api/auth/login', {'username': username, 'password': password})['accessToken']

    def signed(**overrides):
        header = {'alg': 'RS256', 'kid': 'smoke-key'}
        claims = {'sub': str(uuid.uuid4()), 'roles': ['ADMIN'], 'iss': 'ms-user', 'aud': ['ms-business'], 'iat': int(time.time()), 'exp': int(time.time()) + 900} | overrides
        b64 = lambda value: base64.urlsafe_b64encode(value).rstrip(b'=')
        payload = b64(json.dumps(header).encode()) + b'.' + b64(json.dumps(claims).encode())
        return (payload + b'.' + b64(key.sign(payload, padding.PKCS1v15(), hashes.SHA256()))).decode()

    try:
        datadir = run / 'mysql-data'
        init = subprocess.run([str(mysqld), '--no-defaults', '--initialize-insecure', '--basedir=' + str(args.mysql_home.resolve()), '--datadir=' + str(datadir)], capture_output=True, creationflags=creation, timeout=90)
        (run / 'mysql-init.log').write_bytes(init.stdout + init.stderr)
        assert init.returncode == 0, 'MySQL initialization failed'
        log = (run / 'mysql.log').open('wb')
        monitor = ['--no-monitor'] if os.name == 'nt' else []
        mysql_command = [str(mysqld), '--no-defaults', *monitor, '--console', '--basedir=' + str(args.mysql_home.resolve()), '--datadir=' + str(datadir), '--bind-address=127.0.0.1', f'--port={ports["mysql"]}', '--mysqlx=OFF', '--default-time-zone=+00:00', '--innodb-lock-wait-timeout=1']
        processes['mysql'] = subprocess.Popen(mysql_command, stdout=log, stderr=subprocess.STDOUT, creationflags=creation)
        deadline = time.monotonic() + 60
        # Bootstrap blank root is confined to this new localhost instance; immediately set random password.
        credentials_saved = credentials.pop('root')
        while True:
            try:
                sql('SELECT 1;')
                break
            except (AssertionError, OSError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.3)
        sql(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{credentials_saved}';")
        credentials['root'] = credentials_saved
        version = sql('SELECT VERSION();')
        original_mysql_pid = int(Path(sql('SELECT @@pid_file;')).read_text().strip())
        assert original_mysql_pid == processes['mysql'].pid
        record('isolated MySQL ready', version=version, port=ports['mysql'], pid=original_mysql_pid)
        if os.name == 'nt':
            # Exercise the documented developer bootstrap against this fresh isolated instance.
            bootstrap_env = os.environ.copy() | {'MYSQL_PWD': credentials['root']}
            for service in ('user', 'product'):
                bootstrap_env |= {f'{service.upper()}_DB_PASSWORD': credentials[service + '_app'], f'{service.upper()}_MIGRATION_PASSWORD': credentials[service + '_migrate']}
            bootstrap = subprocess.run(['pwsh', '-NoProfile', '-File', str(ROOT / 'scripts/bootstrap-two-schemas.ps1'), '-MysqlExe', str(mysql), '-Port', str(ports['mysql'])], env=bootstrap_env, capture_output=True, creationflags=creation, timeout=30)
            (run / 'bootstrap.log').write_bytes(bootstrap.stdout + bootstrap.stderr)
            assert bootstrap.returncode == 0, 'Developer bootstrap failed'
        else:
            for service in ('user', 'product'):
                sql(f'CREATE DATABASE ms_{service} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;')
                for role in ('app', 'migrate'):
                    username = service + '_' + role
                    grants = 'SELECT,INSERT,UPDATE,DELETE' if role == 'app' else 'SELECT,INSERT,UPDATE,DELETE,CREATE,ALTER,DROP,INDEX,REFERENCES'
                    sql(f"CREATE USER '{username}'@'127.0.0.1' IDENTIFIED BY '{credentials[username]}'; GRANT {grants} ON ms_{service}.* TO '{username}'@'127.0.0.1';")
        record('fresh two-schema bootstrap')
        # First boot with V1 target, then append V2 using the unmodified same JAR.
        for service in ('user', 'product'):
            start(service, {'SPRING_FLYWAY_TARGET': '1'}, service + '-v1')
            ready(service)
            assert sql('SELECT MAX(version) FROM flyway_schema_history WHERE success=1;', schema='ms_' + service) == '1'
            stop(service)
            start(service)
            ready(service)
            assert sql('SELECT COUNT(*) FROM flyway_schema_history WHERE success=1;', schema='ms_' + service) == '2'
        record('V1 to V2 migrations and two distinct JVMs', pids={s: processes[s].pid for s in ('user', 'product')})
        for service, other in (('user', 'product'), ('product', 'user')):
            sql(f'SELECT * FROM ms_{other}.' + ('users' if other == 'user' else 'products') + ';', service + '_app', success=False)
            sql(f"UPDATE ms_{other}." + ('users' if other == 'user' else 'products') + " SET version=version+1;", service + '_app', success=False)
            sql('CREATE TABLE forbidden(id INT);', service + '_app', schema='ms_' + service, success=False)
            sql(f'SELECT * FROM ms_{other}.' + ('users' if other == 'user' else 'products') + ';', service + '_migrate', success=False)
        record('runtime and migration accounts isolated; runtime DDL forbidden')
        admin = login('smoke_admin', credentials['admin'])
        password = secrets.token_hex(12)
        user = call('user', 'POST', '/api/users/register', {'username': 'Smoke_User', 'password': password}, expected=201)
        assert user['username'] == 'smoke_user' and user['roles'] == ['USER'] and 'passwordHash' not in user
        call('user', 'POST', '/api/users/register', {'username': 'SMOKE_USER', 'password': password}, expected=409, code='USERNAME_EXISTS')
        call('user', 'POST', '/api/users/register', {'username': 'hacker', 'password': password, 'roles': ['ADMIN']}, expected=400, code='VALIDATION_ERROR')
        call('user', 'POST', '/api/users/register', {'username': 'short', 'password': 'short'}, expected=400)
        call('user', 'POST', '/api/users/register', {'username': 'longutf8', 'password': '密' * 25}, expected=400)
        call('user', 'POST', '/api/auth/login', {'username': 'smoke_user', 'password': secrets.token_hex(12)}, expected=401, code='UNAUTHENTICATED')
        call('user', 'POST', '/api/auth/login', {'username': 'not_present', 'password': password}, expected=401, code='UNAUTHENTICATED')
        user_token = login('SMOKE_USER', password)
        assert call('user', 'GET', '/api/users/me', token=user_token)['id'] == user['id']
        call('user', 'GET', '/api/users/me', expected=401, code='UNAUTHENTICATED')
        stored = sql("SELECT password_hash FROM users WHERE username='smoke_user';", 'user_app', 'ms_user')
        assert stored.startswith('$2') and password not in stored
        record('User registration, normalized uniqueness, BCrypt, login and access control')
        # Real concurrent requests exercise the database unique index.
        def race_registration(_):
            request = urllib.request.Request(f'http://127.0.0.1:{ports["user"]}/api/users/register', data=json.dumps({'username': 'race_user', 'password': password}).encode(), headers={'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = sorted(pool.map(race_registration, range(4)))
        assert statuses == [201, 409, 409, 409]
        record('concurrent username uniqueness', httpStatuses=statuses)
        payload = {'name': 'Smoke Book', 'description': '真实 HTTP 商品', 'unitPrice': '39.90', 'currency': 'CNY', 'status': 'ON_SALE'}
        call('product', 'POST', '/api/admin/products', payload, expected=401)
        call('product', 'POST', '/api/admin/products', payload, token=user_token, idem='forbidden', expected=403, code='FORBIDDEN')
        call('product', 'POST', '/api/admin/products', payload, token=admin, expected=400, code='IDEMPOTENCY_KEY_REQUIRED')
        product = call('product', 'POST', '/api/admin/products', payload, token=admin, idem='create', expected=201)
        pid = product['id']
        assert product['unitPrice'] == '39.90' and product['version'] == 0
        replay = call('product', 'POST', '/api/admin/products', dict(reversed(list(payload.items()))), token=admin, idem='create', expected=201)
        assert replay == product
        call('product', 'POST', '/api/admin/products', payload | {'name': 'Changed'}, token=admin, idem='create', expected=409, code='IDEMPOTENCY_CONFLICT')
        for invalid in ('0.00', '1000000.00', '1.001', 39.9):
            call('product', 'POST', '/api/admin/products', payload | {'unitPrice': invalid}, token=admin, idem=uuid.uuid4().hex, expected=400)
        call('product', 'POST', '/api/admin/products', payload | {'currency': 'USD'}, token=admin, idem='usd', expected=400)
        assert call('product', 'GET', '/api/products?q=Smoke')['totalElements'] == 1
        assert call('product', 'GET', '/api/products/' + pid)['name'] == payload['name']
        call('product', 'GET', '/api/products?page=-1', expected=400)
        call('product', 'GET', '/api/products?size=101', expected=400)
        call('product', 'GET', '/api/products/' + str(uuid.uuid4()), expected=404, code='RESOURCE_NOT_FOUND')
        # Multiple simultaneous command replays must create exactly one resource.
        with ThreadPoolExecutor(max_workers=4) as pool:
            created = list(pool.map(lambda _: call('product', 'POST', '/api/admin/products', payload | {'status': 'DRAFT'}, token=admin, idem='race-create', expected=201), range(4)))
        assert len({p['id'] for p in created}) == 1
        assert call('product', 'GET', '/api/products')['totalElements'] == 1
        record('Product management, exact money, paging, authorization, durable and concurrent idempotency')
        batch = {'productIds': [pid], 'requireOnSale': True}
        call('product', 'POST', '/internal/products/batch-validate', batch, token=admin, expected=401, code='INVALID_SERVICE_CREDENTIAL')
        call('product', 'POST', '/internal/products/batch-validate', batch, internal='wrong-token', expected=401)
        for caller in ('order', 'cart', 'inventory'):
            assert len(call('product', 'POST', '/internal/products/batch-validate', batch, internal=credentials[caller])['products']) == 1
        call('product', 'POST', '/internal/products/batch-validate', batch | {'productIds': [pid, str(uuid.uuid4())]}, internal=credentials['order'], expected=404)
        call('product', 'POST', '/internal/products/batch-validate', batch | {'productIds': [pid, pid]}, internal=credentials['cart'], expected=400)
        updated = call('product', 'PATCH', '/api/admin/products/' + pid, {'expectedVersion': 0, 'status': 'OFF_SALE', 'unitPrice': '40.00'}, token=admin, idem='off')
        assert updated['version'] == 1
        call('product', 'PATCH', '/api/admin/products/' + pid, {'expectedVersion': 0, 'name': 'stale'}, token=admin, idem='stale', expected=409, code='VERSION_CONFLICT')
        assert call('product', 'GET', '/api/products')['totalElements'] == 0
        call('product', 'POST', '/internal/products/batch-validate', batch, internal=credentials['order'], expected=409, code='PRODUCT_NOT_PURCHASABLE')
        assert call('product', 'POST', '/internal/products/batch-validate', batch | {'requireOnSale': False}, internal=credentials['inventory'])['products'][0]['status'] == 'OFF_SALE'
        # Replay returns first result even after current resource has advanced.
        assert call('product', 'POST', '/api/admin/products', payload, token=admin, idem='create', expected=201) == product
        assert call('product', 'PATCH', '/api/admin/products/' + pid, {'expectedVersion': 0, 'status': 'OFF_SALE', 'unitPrice': '40.00'}, token=admin, idem='off') == updated
        record('version CAS, sale filtering and all-or-nothing internal batch validation')
        path = '/api/admin/users/' + user['id'] + '/status'
        disabled = call('user', 'PATCH', path, {'expectedVersion': 0, 'status': 'DISABLED'}, token=admin, idem='disable')
        assert disabled['version'] == 1
        assert call('user', 'PATCH', path, {'expectedVersion': 0, 'status': 'DISABLED'}, token=admin, idem='disable') == disabled
        call('user', 'PATCH', path, {'expectedVersion': 0, 'status': 'ACTIVE'}, token=admin, idem='stale', expected=409, code='VERSION_CONFLICT')
        call('user', 'PATCH', path, {'expectedVersion': 0, 'status': 'ACTIVE'}, token=admin, idem='disable', expected=409, code='IDEMPOTENCY_CONFLICT')
        call('user', 'GET', '/api/users/me', token=user_token, expected=403, code='USER_DISABLED')
        call('user', 'POST', '/api/auth/login', {'username': 'smoke_user', 'password': password}, expected=401)
        internal_path = '/internal/users/' + user['id'] + '/status'
        assert call('user', 'GET', internal_path, internal=credentials['order'])['status'] == 'DISABLED'
        call('user', 'GET', internal_path, token=admin, expected=401)
        call('user', 'GET', internal_path, internal=credentials['cart'], expected=401)
        admin_id = call('user', 'GET', '/api/users/me', token=admin)['id']
        call('user', 'PATCH', '/api/admin/users/' + admin_id + '/status', {'expectedVersion': 0, 'status': 'DISABLED'}, token=admin, idem='self', expected=403)
        record('User state, idempotency, disabled login/me and internal caller restrictions')
        for overrides in ({'iss': 'wrong'}, {'aud': ['wrong']}, {'exp': int(time.time()) - 90}):
            call('product', 'POST', '/api/admin/products', payload, token=signed(**overrides), idem='bad-jwt', expected=401)
        call('product', 'POST', '/api/admin/products', payload, token=admin[:-10] + 'tamperedxx', idem='tampered', expected=401)
        call('user', 'POST', '/api/users/register', raw=b'{' + b'x' * 16384, expected=413, code='PAYLOAD_TOO_LARGE')
        call('user', 'POST', '/api/users/register', raw=b'{broken', expected=400, code='VALIDATION_ERROR')
        record('real HTTP JWT signature/issuer/audience/expiry and bounded/invalid JSON rejection')
        # Local Schema constraints, not a cross-service application read.
        sql(f"UPDATE products SET unit_price=0 WHERE id='{pid}';", 'product_app', 'ms_product', success=False)
        sql(f"UPDATE users SET status='BROKEN' WHERE id='{user['id']}';", 'user_app', 'ms_user', success=False)
        record('real MySQL CHECK constraints')
        stop('user')
        assert call('product', 'GET', '/api/products/' + pid)['unitPrice'] == '40.00'
        # Product starts and accepts User-signed JWT while User is offline.
        stop('product')
        start('product', label='product-independent')
        ready('product')
        independent = call('product', 'POST', '/api/admin/products', payload | {'status': 'DRAFT'}, token=admin, idem='user-offline', expected=201)
        stop('product')
        start('user', label='user-independent')
        ready('user')
        assert call('user', 'GET', '/api/users/me', token=login('smoke_admin', credentials['admin']))['id'] == admin_id
        start('product', label='product-restarted')
        ready('product')
        assert call('product', 'GET', '/api/products/' + independent['id'])['status'] == 'DRAFT'
        assert call('product', 'POST', '/api/admin/products', payload, token=admin, idem='create', expected=201)['id'] == pid
        record('independent offline startup, public-key authorization and JVM restart persistence')
        stop('user')
        stop('product')
        stop('mysql', require_shutdown=True)
        # Restart the SAME retained datadir; never re-initialize it.
        processes['mysql'] = subprocess.Popen(mysql_command, stdout=(run / 'mysql-restart.log').open('wb'), stderr=subprocess.STDOUT, creationflags=creation)
        deadline = time.monotonic() + 60
        while True:
            assert processes['mysql'].poll() is None, 'Restarted MySQL exited'
            try:
                sql('SELECT 1;')
                break
            except (AssertionError, OSError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.3)
        restarted_mysql_pid = int(Path(sql('SELECT @@pid_file;')).read_text().strip())
        assert restarted_mysql_pid == processes['mysql'].pid and restarted_mysql_pid != original_mysql_pid
        for service in ('user', 'product'):
            start(service, label=service + '-db-restarted')
            ready(service)
        assert call('product', 'GET', '/api/products/' + pid)['unitPrice'] == '40.00'
        assert call('user', 'GET', '/api/users/me', token=login('smoke_admin', credentials['admin']))['id'] == admin_id
        record('database restart persistence and Flyway repeat validation', oldPid=original_mysql_pid, newPid=restarted_mysql_pid)
        # Bad migration checksum is exercised only in this run's dedicated test DB.
        stop('product')
        sql('UPDATE flyway_schema_history SET checksum=checksum+1 WHERE version=\'1\';', schema='ms_product')
        process = start('product', label='product-checksum-rejected')
        process.wait(timeout=60)
        assert process.returncode != 0
        assert 'checksum mismatch' in (run / 'product-checksum-rejected.log').read_text(encoding='utf-8', errors='replace').lower()
        record('Flyway checksum mismatch refuses startup (isolated test DB only)')
        # No restore/repair/reset: retain the intentionally invalid test DB as evidence.
        report = {'result': 'PASS', 'timeUtc': datetime.now(timezone.utc).isoformat(), 'checks': evidence, 'retainedDirectory': str(run)}
    except Exception as error:
        (run / 'evidence.json').write_text(json.dumps({'result': 'FAIL', 'errorType': type(error).__name__, 'checks': evidence}, indent=2), encoding='utf-8')
        print('FAILED; inspect logs in', run, flush=True)
        raise
    finally:
        for service in ('user', 'product', 'mysql'):
            stop(service)
    record('test processes stopped and MySQL listener closed')
    (run / 'evidence.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('Evidence:', run / 'evidence.json', flush=True)


if __name__ == '__main__':
    main()
