"""Populate an already reset local demo through its public, authenticated HTTP APIs.

The ignored manifest holds credentials and durable original request bodies/keys.
No database access, resets, service lifecycle changes or automatic write retries.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
PRODUCT_FIELDS = ('name', 'description', 'unitPrice', 'currency', 'status')
DEFAULT_BASES = {name: f'http://127.0.0.1:{port}' for name, port in (('user', 8081), ('product', 8082), ('inventory', 8083))}
SPEC = importlib.util.spec_from_file_location('demo_population_reset_validation', ROOT / 'scripts/reset-local-demo.py')
reset = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reset)


class PopulateError(Exception):
    """Only constant codes and service labels may reach diagnostic output."""
    def __init__(self, code: str, service: str | None = None, status: int | None = None):
        super().__init__(code)
        self.code, self.service, self.status = code, service, status


def require(condition: bool, code: str) -> None:
    if not condition:
        raise PopulateError(code)


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def valid_uuid(value: Any) -> bool:
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def loopback_base(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
        require(parsed.scheme in ('http', 'https') and parsed.username is None and parsed.password is None
                and not parsed.query and not parsed.fragment and parsed.path in ('', '/'), 'INVALID_LOCAL_ENDPOINT')
        host = parsed.hostname
        host = '127.0.0.1' if host == 'localhost' else host
        require(host is not None and ipaddress.ip_address(host).is_loopback, 'NON_LOOPBACK_ENDPOINT')
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == 'https' else 80)
        require(1 <= port <= 65535, 'INVALID_LOCAL_ENDPOINT')
        return f'{parsed.scheme}://{"[" + host + "]" if ":" in host else host}:{port}'
    except (ValueError, TypeError):
        raise PopulateError('INVALID_LOCAL_ENDPOINT') from None


def validate_manifest(value: Any) -> dict[str, Any]:
    try:
        reset.validate_manifest(value)
    except reset.ResetError:
        raise PopulateError('INVALID_MANIFEST') from None
    password = value.get('password')
    require(isinstance(password, str) and 6 <= len(password.encode('utf-8')) <= 72, 'INVALID_LOGIN_PASSWORD')
    ids, keys = set(), set()
    for product in value['products']:
        state = product.get('_populate')
        require('id' not in product or (valid_uuid(product['id']) and state is not None), 'INVALID_PRODUCT_PROGRESS')
        if 'id' in product:
            require(product['id'] not in ids, 'DUPLICATE_PRODUCT_ID')
            ids.add(product['id'])
        if state is None:
            continue
        require(isinstance(state, dict) and set(state) == {'createKey', 'createBody', 'stockKey', 'stockBody'}, 'INVALID_ORIGINAL_INTENT')
        require(canonical(state['createBody']) == canonical({field: product[field] for field in PRODUCT_FIELDS})
                and canonical(state['stockBody']) == canonical({'initialQty': product['initialQty']}), 'ORIGINAL_INTENT_CHANGED')
        for field in ('createKey', 'stockKey'):
            key = state[field]
            require(valid_uuid(key) and key not in keys, 'INVALID_OR_DUPLICATE_IDEMPOTENCY_KEY')
            keys.add(key)
    return value


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        require(path.is_file() and path.stat().st_size <= 1_048_576, 'MANIFEST_UNAVAILABLE')
        return validate_manifest(json.loads(path.read_text(encoding='utf-8-sig')))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise PopulateError('MANIFEST_UNREADABLE') from None


def atomic_json(path: Path, value: Any) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except OSError:
        raise PopulateError('LOCAL_CHECKPOINT_WRITE_FAILED') from None
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


@contextmanager
def manifest_lock(path: Path):
    lock = path.with_name(path.name + '.populate.lock')
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise PopulateError('MANIFEST_LOCK_EXISTS_INSPECT_PREVIOUS_RUN') from None
    except OSError:
        raise PopulateError('MANIFEST_LOCK_UNAVAILABLE') from None
    try:
        os.close(descriptor)
        yield
    finally:
        lock.unlink(missing_ok=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, newurl):
        return None


class HttpClient:
    def __init__(self, bases: dict[str, str]):
        self.bases = {service: loopback_base(base) for service, base in bases.items()}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def call(self, service: str, method: str, path: str, body=None, token=None, key=None):
        require(path.startswith('/api/'), 'INVALID_API_PATH')
        headers = {'Accept': 'application/json'}
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        if key is not None:
            headers['Idempotency-Key'] = key
        payload = None if body is None else canonical(body).encode('utf-8')
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request(self.bases[service] + path, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=15) as response:
                status = response.status
                raw = response.read(1_048_577)
            require(len(raw) <= 1_048_576, 'RESPONSE_TOO_LARGE')
            try:
                value = json.loads(raw)
            except (ValueError, UnicodeError):
                raise PopulateError('INVALID_RESPONSE', service, status) from None
            if status not in (200, 201) or not isinstance(value, dict):
                raise PopulateError('UNEXPECTED_RESPONSE', service, status)
            return status, value
        except urllib.error.HTTPError as error:
            status = error.code
            code = 'HTTP_ERROR'
            try:
                body = json.loads(error.read(65_536))
                candidate = body.get('code') if isinstance(body, dict) else None
                if isinstance(candidate, str) and re.fullmatch(r'[A-Z_]{1,64}', candidate):
                    code = candidate
            except (ValueError, UnicodeError, OSError):
                pass
            finally:
                error.close()
            raise PopulateError(code, service, status) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise PopulateError('NETWORK_OUTCOME_UNKNOWN', service) from None


def login(client, username: str, password: str, role: str, counts: dict[str, int]) -> str:
    counts['loginAttempts'] += 1
    _, result = client.call('user', 'POST', '/api/auth/login', {'username': username, 'password': password})
    token = result.get('accessToken')
    require(isinstance(token, str) and bool(token) and result.get('tokenType') == 'Bearer'
            and result.get('userId') == username, 'LOGIN_IDENTITY_MISMATCH')
    _, profile = client.call('user', 'GET', '/api/users/me', token=token)
    require(profile.get('id') == username and profile.get('username') == username
            and profile.get('roles') == [role] and profile.get('status') == 'ACTIVE', 'PROFILE_IDENTITY_OR_ROLE_MISMATCH')
    counts['adminAccountsVerified' if role == 'ADMIN' else 'ordinaryUsersVerified'] += 1
    return token


def populate(path: Path, manifest: dict[str, Any], client, counts: dict[str, int]) -> None:
    admin = login(client, manifest['admin']['username'], manifest['password'], 'ADMIN', counts)
    # Freeze every input before the first write. A changed source manifest cannot reuse an old key.
    for product in manifest['products']:
        if '_populate' not in product:
            product['_populate'] = {
                'createKey': str(uuid.uuid4()), 'createBody': {field: product[field] for field in PRODUCT_FIELDS},
                'stockKey': str(uuid.uuid4()), 'stockBody': {'initialQty': product['initialQty']},
            }
    atomic_json(path, manifest)
    for product in manifest['products']:
        state = product['_populate']
        _, created = client.call('product', 'POST', '/api/admin/products', state['createBody'], admin, state['createKey'])
        product_id = created.get('id')
        require(valid_uuid(product_id) and ('id' not in product or product['id'] == product_id), 'PRODUCT_RECEIPT_ID_MISMATCH')
        require(all(created.get(field) == state['createBody'][field] for field in PRODUCT_FIELDS), 'PRODUCT_RECEIPT_BODY_MISMATCH')
        product['id'] = product_id
        atomic_json(path, manifest)
        counts['productCreateReceipts'] += 1
        _, stock = client.call('inventory', 'PUT', f'/api/admin/inventory/{product_id}/stock', state['stockBody'], admin, state['stockKey'])
        require(stock.get('productId') == product_id, 'STOCK_RECEIPT_ID_MISMATCH')
        counts['stockInitializationReceipts'] += 1
    require(len({product['id'] for product in manifest['products']}) == 50, 'PRODUCT_ID_COUNT_MISMATCH')
    for product in manifest['products']:
        _, current = client.call('product', 'GET', f'/api/products/{product["id"]}')
        require(current.get('id') == product['id'] and all(current.get(field) == product[field] for field in PRODUCT_FIELDS), 'PRODUCT_VERIFICATION_FAILED')
        counts['productsVerified'] += 1
        _, stock = client.call('inventory', 'GET', f'/api/admin/inventory/{product["id"]}', token=admin)
        expected = {'productId': product['id'], 'availableQty': product['initialQty'], 'reservedQty': 0, 'soldQty': 0, 'version': 0}
        require(all(stock.get(field) == value for field, value in expected.items())
                and all(type(stock.get(field)) is int for field in ('availableQty', 'reservedQty', 'soldQty', 'version')), 'STOCK_VERIFICATION_FAILED')
        counts['stocksVerified'] += 1
    _, catalog = client.call('product', 'GET', '/api/products?page=0&size=100')
    on_sale = {product['id'] for product in manifest['products'] if product['status'] == 'ON_SALE'}
    items = catalog.get('items')
    require(isinstance(items, list) and all(isinstance(item, dict) for item in items)
            and {item.get('id') for item in items} == on_sale and catalog.get('totalElements') == len(on_sale), 'CATALOG_COUNT_OR_CONTENT_MISMATCH')
    for user in manifest['users']:
        login(client, user['username'], manifest['password'], 'USER', counts)


def new_counts() -> dict[str, int]:
    return dict.fromkeys(('loginAttempts', 'adminAccountsVerified', 'ordinaryUsersVerified', 'productCreateReceipts',
                          'stockInitializationReceipts', 'productsVerified', 'stocksVerified'), 0)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=ROOT / '.local/demo-seed/manifest.json')
    parser.add_argument('--evidence', type=Path)
    for service, base in DEFAULT_BASES.items():
        parser.add_argument(f'--{service}-base-url', default=base)
    args = parser.parse_args(argv)
    counts = new_counts()
    evidence = {'status': 'FAILED', 'timeUtc': datetime.now(timezone.utc).isoformat(), 'counts': counts}
    evidence_path = None
    started = time.monotonic()
    try:
        path = reset.ignored_local_path(args.manifest)
        candidate = reset.ignored_local_path(args.evidence or path.with_name('populate-evidence.json'))
        require(candidate not in (path, path.with_name(path.name + '.populate.lock')), 'INVALID_EVIDENCE_DESTINATION')
        evidence_path = candidate
        client = HttpClient({service: getattr(args, service + '_base_url') for service in DEFAULT_BASES})
        with manifest_lock(path):
            manifest = load_manifest(path)
            populate(path, manifest, client, counts)
        evidence['status'] = 'PASS'
    except PopulateError as error:
        evidence['error'] = {key: value for key, value in {'code': error.code, 'service': error.service, 'httpStatus': error.status}.items() if value is not None}
    except reset.ResetError:
        evidence['error'] = {'code': 'PATH_OUTSIDE_IGNORED_LOCAL_DIRECTORY'}
    except Exception:
        evidence['error'] = {'code': 'UNEXPECTED_LOCAL_FAILURE'}
    evidence['elapsedSeconds'] = round(time.monotonic() - started, 3)
    if evidence_path is not None:
        try:
            atomic_json(evidence_path, evidence)
        except PopulateError:
            evidence['status'] = 'FAILED'
            evidence['error'] = {'code': 'EVIDENCE_WRITE_FAILED'}
    print(json.dumps(evidence, ensure_ascii=True), flush=True)
    return 0 if evidence['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
