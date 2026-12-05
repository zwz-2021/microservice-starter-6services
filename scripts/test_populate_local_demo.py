"""Offline HTTP population safety tests; no network or database is contacted."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

SPEC = importlib.util.spec_from_file_location('populate_local_demo', Path(__file__).with_name('populate-local-demo.py'))
populate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(populate)
FIXTURE_SPEC = importlib.util.spec_from_file_location('reset_test_fixture', Path(__file__).with_name('test_reset_local_demo.py'))
fixtures = importlib.util.module_from_spec(FIXTURE_SPEC)
FIXTURE_SPEC.loader.exec_module(fixtures)


def fixture():
    value = fixtures.manifest_fixture()
    value['password'] = 'offline-password'
    return value


class FakeClient:
    def __init__(self, path):
        self.path, self.products, self.stocks, self.receipts, self.logins = path, {}, {}, {}, []
        self.lose_create_response = False
        self.mutate_stock = False

    def call(self, service, method, path, body=None, token=None, key=None):
        if method == 'POST' and path == '/api/auth/login':
            self.logins.append(body['username'])
            return 200, {'accessToken': 'secret-token:' + body['username'], 'userId': body['username'], 'tokenType': 'Bearer'}
        if path == '/api/users/me':
            username = token.removeprefix('secret-token:')
            return 200, {'id': username, 'username': username, 'roles': ['ADMIN' if username == 'admin' else 'USER'], 'status': 'ACTIVE'}
        if method in ('POST', 'PUT'):
            # Fail immediately if a write was sent before its exact original key/body checkpoint.
            disk = json.loads(self.path.read_text(encoding='utf-8'))
            kind = 'create' if service == 'product' else 'stock'
            assert any(item['_populate'][kind + 'Key'] == key and item['_populate'][kind + 'Body'] == body for item in disk['products'])
            if key in self.receipts:
                old_body, response = self.receipts[key]
                assert old_body == body
                return 201, copy.deepcopy(response)
            if service == 'product':
                product_id = str(uuid.uuid4())
                response = {'id': product_id, **body, 'version': 0}
                self.products[product_id] = response
            else:
                product_id = path.split('/')[-2]
                response = {'productId': product_id, 'availableQty': body['initialQty'], 'reservedQty': 0,
                            'soldQty': 0, 'version': 0, 'updatedAt': '2026-01-01T00:00:00Z'}
                assert product_id not in self.stocks
                self.stocks[product_id] = response
            self.receipts[key] = (copy.deepcopy(body), copy.deepcopy(response))
            if service == 'product' and self.lose_create_response:
                self.lose_create_response = False
                raise populate.PopulateError('NETWORK_OUTCOME_UNKNOWN', service)
            return 201, copy.deepcopy(response)
        if service == 'product' and '?' in path:
            items = [copy.deepcopy(item) for item in self.products.values() if item['status'] == 'ON_SALE']
            return 200, {'items': items, 'totalElements': len(items)}
        if service == 'product':
            return 200, copy.deepcopy(self.products[path.rsplit('/', 1)[-1]])
        if service == 'inventory':
            response = copy.deepcopy(self.stocks[path.rsplit('/', 1)[-1]])
            if self.mutate_stock:
                response['version'] = 1
            return 200, response
        raise AssertionError('Unexpected fake request')


class PopulateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / '.local' / 'demo-seed' / 'manifest.json'
        self.path.parent.mkdir(parents=True)
        populate.atomic_json(self.path, fixture())
        self.client = FakeClient(self.path)

    def run_fake(self):
        counts = populate.new_counts()
        populate.populate(self.path, populate.load_manifest(self.path), self.client, counts)
        return counts

    def test_full_population_and_rerun_reuse_same_keys_without_duplicates(self):
        self.assertEqual({'loginAttempts': 51, 'adminAccountsVerified': 1, 'ordinaryUsersVerified': 50,
                          'productCreateReceipts': 50, 'stockInitializationReceipts': 50,
                          'productsVerified': 50, 'stocksVerified': 50}, self.run_fake())
        saved = self.path.read_bytes()
        self.run_fake()
        self.assertEqual(saved, self.path.read_bytes())
        self.assertEqual((50, 50, 100), (len(self.client.products), len(self.client.stocks), len(self.client.receipts)))

    def test_lost_create_response_recovers_same_resource_with_original_intent(self):
        self.client.lose_create_response = True
        with self.assertRaisesRegex(populate.PopulateError, 'NETWORK_OUTCOME_UNKNOWN'):
            self.run_fake()
        before = populate.load_manifest(self.path)['products'][0]
        self.assertNotIn('id', before)
        self.assertEqual(1, len(self.client.products))
        key = before['_populate']['createKey']
        self.run_fake()
        self.assertEqual(key, populate.load_manifest(self.path)['products'][0]['_populate']['createKey'])
        self.assertEqual(50, len(self.client.products))

    def test_source_body_changed_after_checkpoint_is_rejected_before_http(self):
        self.run_fake()
        value = json.loads(self.path.read_text(encoding='utf-8'))
        value['products'][0]['initialQty'] += 1
        with self.assertRaisesRegex(populate.PopulateError, 'ORIGINAL_INTENT_CHANGED'):
            populate.validate_manifest(value)

    def test_duplicate_key_and_id_without_key_are_rejected(self):
        value = fixture()
        value['products'][0]['id'] = str(uuid.uuid4())
        with self.assertRaisesRegex(populate.PopulateError, 'INVALID_PRODUCT_PROGRESS'):
            populate.validate_manifest(value)
        self.run_fake()
        value = populate.load_manifest(self.path)
        value['products'][1]['_populate']['createKey'] = value['products'][0]['_populate']['createKey']
        with self.assertRaisesRegex(populate.PopulateError, 'INVALID_OR_DUPLICATE_IDEMPOTENCY_KEY'):
            populate.validate_manifest(value)

    def test_current_stock_mutation_is_detected_even_when_init_replay_succeeds(self):
        self.run_fake()
        self.client.mutate_stock = True
        with self.assertRaisesRegex(populate.PopulateError, 'STOCK_VERIFICATION_FAILED'):
            self.run_fake()

    def test_manifest_lock_blocks_concurrent_run_and_releases_after_error(self):
        with self.assertRaisesRegex(RuntimeError, 'offline'):
            with populate.manifest_lock(self.path):
                with self.assertRaisesRegex(populate.PopulateError, 'MANIFEST_LOCK_EXISTS'):
                    with populate.manifest_lock(self.path):
                        self.fail('Second writer entered')
                raise RuntimeError('offline')
        with populate.manifest_lock(self.path):
            pass

    def test_main_output_contains_only_aggregate_evidence(self):
        validate_path = populate.reset.ignored_local_path
        output = io.StringIO()
        with patch.object(populate, 'HttpClient', return_value=self.client), \
                patch.object(populate.reset, 'ignored_local_path', side_effect=lambda path: validate_path(path, self.root)), \
                patch('sys.stdout', output):
            self.assertEqual(0, populate.main(['--manifest', str(self.path)]))
        evidence = json.loads(output.getvalue())
        self.assertEqual('PASS', evidence['status'])
        self.assertEqual(51, evidence['counts']['loginAttempts'])
        for secret in ('offline-password', 'secret-token:', fixture()['users'][0]['username'], fixtures.HASH):
            self.assertNotIn(secret, output.getvalue())
        self.assertEqual(evidence, json.loads(self.path.with_name('populate-evidence.json').read_text(encoding='utf-8')))

    def test_evidence_cannot_overwrite_manifest_even_on_failure(self):
        original = self.path.read_bytes()
        validate_path = populate.reset.ignored_local_path
        with patch.object(populate.reset, 'ignored_local_path', side_effect=lambda path: validate_path(path, self.root)), patch('sys.stdout', io.StringIO()):
            self.assertEqual(1, populate.main(['--manifest', str(self.path), '--evidence', str(self.path)]))
        self.assertEqual(original, self.path.read_bytes())


class EndpointTests(unittest.TestCase):
    def test_only_explicit_loopback_and_no_credentials_paths_or_redirects(self):
        self.assertEqual('http://127.0.0.1:8081', populate.loopback_base('http://localhost:8081/'))
        self.assertEqual('http://[::1]:8081', populate.loopback_base('http://[::1]:8081'))
        for value in ('http://example.com', 'http://192.168.1.1:8081', 'http://127.0.0.1:0',
                      'http://admin:password@localhost', 'http://localhost/path', 'http://localhost?x=1', 'file:///tmp/x'):
            with self.subTest(value=value), self.assertRaises(populate.PopulateError):
                populate.loopback_base(value)
        self.assertIsNone(populate.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://example.com'))


if __name__ == '__main__':
    unittest.main()
