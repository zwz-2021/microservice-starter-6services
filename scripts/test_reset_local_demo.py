"""Offline reset-plan safety tests. No MySQL process or real database is contacted."""
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location('reset_local_demo', Path(__file__).with_name('reset-local-demo.py'))
reset = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(reset)
HASH = '$2b$12$' + 'A' * 53


def manifest_fixture():
    users = [{'id': '139' + f'{index:08d}', 'username': '139' + f'{index:08d}',
              'passwordHash': HASH, 'password': 'never-retain-plaintext'} for index in range(50)]
    return {'admin': {'id': 'admin', 'username': 'admin', 'passwordHash': HASH, 'password': 'never-retain-plaintext'},
            'requiredPhone': users[17]['id'], 'users': users,
            'products': [{'name': f'离线测试商品 {index}', 'description': '仅为脚本校验测试夹具。',
                          'unitPrice': '39.90', 'currency': 'CNY', 'status': 'ON_SALE', 'initialQty': 30}
                         for index in range(50)]}


def configuration_fixture():
    value = {}
    for service in reset.SERVICES:
        prefix = service.upper()
        value.update({prefix + '_DB_URL': f'jdbc:mysql://127.0.0.1:3306/ms_{service}?connectionTimeZone=UTC',
                      prefix + '_DB_USER': service + '_app', prefix + '_DB_PASSWORD': 'withheld-test-credential',
                      prefix + '_MIGRATION_USER': service + '_migrate', prefix + '_MIGRATION_PASSWORD': 'withheld-migration'})
    return value


def counts_fixture():
    return {service: {**{table: 7 for table in reset.TABLES[service]}, reset.HISTORY: 2}
            for service in reset.SERVICES}


class FakeRunner:
    def __init__(self, fail_backup=None, fail_sql=None):
        self.events = []
        self.current = counts_fixture()
        self.fail_backup = fail_backup
        self.fail_sql = fail_sql

    def counts(self):
        self.events.append(('counts', None))
        return copy.deepcopy(self.current)

    def backup(self, service, destination):
        self.events.append(('backup', service))
        if service == self.fail_backup:
            raise reset.ResetError('Simulated backup failure; no user data included.')
        destination.write_text('offline backup fixture', encoding='utf-8')
        return {'file': destination.name, 'bytes': destination.stat().st_size, 'sha256': reset.hash_file(destination)}

    def sql(self, service, statement):
        if statement.startswith('SET SESSION'):
            self.events.append(('write', service))
            if service == self.fail_sql:
                raise reset.ResetError('Simulated transaction failure; no user data included.')
            for table in reset.TABLES[service]:
                self.current[service][table] = 51 if service == 'user' and table == 'users' else 0
            return ''
        self.events.append(('verify', service))
        return '1' if "roles='ADMIN'" in statement else '50'


class ManifestTests(unittest.TestCase):
    def test_accepts_exact_population_and_discards_plaintext_and_target_phone(self):
        value = reset.validate_manifest(manifest_fixture())
        self.assertEqual(50, len(value['users']))
        self.assertEqual(50, value['productCount'])
        self.assertNotIn('requiredPhone', value)
        self.assertNotIn('password', value['admin'])
        self.assertNotIn('password', value['users'][0])

    def test_rejects_duplicate_missing_mismatched_or_non_phone_user_without_echo(self):
        for change in ('duplicate', 'missing', 'id', 'phone', 'required', 'hash'):
            with self.subTest(change=change):
                fixture = manifest_fixture()
                if change == 'duplicate': fixture['users'][1] = fixture['users'][0].copy()
                elif change == 'missing': fixture['users'].pop()
                elif change == 'id': fixture['users'][0]['id'] = 'different'
                elif change == 'phone': fixture['users'][0]['username'] = 'bad-format'
                elif change == 'required': fixture['requiredPhone'] = '139' + f'{999:08d}'
                else: fixture['users'][0]['passwordHash'] = 'not-a-hash'
                with self.assertRaises(reset.ResetError) as caught:
                    reset.validate_manifest(fixture)
                self.assertNotIn(fixture['requiredPhone'], str(caught.exception))
                self.assertNotIn(HASH, str(caught.exception))

    def test_rejects_invalid_product_contract_fields_before_any_database_access(self):
        for field, value in [('unitPrice', 39.9), ('unitPrice', '39.9'), ('unitPrice', '0.00'),
                             ('initialQty', True), ('initialQty', -1), ('currency', 'USD'), ('status', 'DELETED')]:
            with self.subTest(field=field, value=value):
                fixture = manifest_fixture()
                fixture['products'][0][field] = value
                with self.assertRaises(reset.ResetError): reset.validate_manifest(fixture)
        fixture = manifest_fixture()
        fixture['products'][1]['name'] = fixture['products'][0]['name']
        with self.assertRaises(reset.ResetError): reset.validate_manifest(fixture)

    def test_rejects_manifest_path_outside_workspace_ignored_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual((root / '.local/manifest.json').resolve(),
                             reset.ignored_local_path(root / '.local/manifest.json', root))
            with self.assertRaises(reset.ResetError): reset.ignored_local_path(root / 'manifest.json', root)
            with self.assertRaises(reset.ResetError): reset.ignored_local_path(root.parent / 'outside.json', root)


class PlanningTests(unittest.TestCase):
    def test_configuration_is_loopback_and_one_database_per_service(self):
        fixture = configuration_fixture()
        self.assertEqual(('127.0.0.1', 3306, 'ms_user'), reset.validate_configuration(fixture)['user'])
        for address in ('jdbc:mysql://example.com/ms_user', 'jdbc:mysql://127.0.0.1/ms_product',
                        'jdbc:mysql://user:secret@localhost/ms_user', 'jdbc:mysql://localhost/ms_user/other'):
            with self.subTest(address=address):
                altered = fixture | {'USER_DB_URL': address}
                with self.assertRaises(reset.ResetError): reset.validate_configuration(altered)

    def test_transactions_delete_children_before_parents_and_never_modify_flyway(self):
        manifest = reset.validate_manifest(manifest_fixture())
        for service in reset.SERVICES:
            statement = reset.rebuild_statement(service, manifest)
            self.assertIn('START TRANSACTION;', statement)
            self.assertTrue(statement.endswith('COMMIT;\n'))
            self.assertNotIn(reset.HISTORY, statement)
            self.assertNotIn('TRUNCATE', statement)
            self.assertNotIn('DROP ', statement)
            self.assertNotIn('FOREIGN_KEY_CHECKS', statement)
            self.assertNotIn('ms_', statement)
            self.assertEqual(service == 'user', 'INSERT INTO' in statement)
        inventory = reset.rebuild_statement('inventory', manifest)
        self.assertLess(inventory.index('`reservation_items`'), inventory.index('`reservations`'))
        self.assertLess(inventory.index('`reservation_items`'), inventory.index('`stocks`'))
        self.assertLess(inventory.index('`stock_adjustments`'), inventory.index('`stocks`'))
        order = reset.rebuild_statement('order', manifest)
        self.assertLess(order.index('`coordination_tasks`'), order.index('`orders`'))
        self.assertLess(order.index('`order_items`'), order.index('`orders`'))
        self.assertLess(order.index('`order_operations`'), order.index('`orders`'))

    def test_connection_keeps_password_out_of_arguments_and_uses_own_account(self):
        runner = reset.LocalReset(configuration_fixture(), Path('mysql'), Path('mysqldump'))
        arguments, environment = runner.connection('cart')
        self.assertIn('--user=cart_app', arguments)
        self.assertNotIn('withheld-test-credential', ' '.join(arguments))
        self.assertEqual('withheld-test-credential', environment['MYSQL_PWD'])
        arguments, environment = runner.connection('cart', 'migration')
        self.assertIn('--user=cart_migrate', arguments)
        self.assertEqual('withheld-migration', environment['MYSQL_PWD'])

    def test_apply_without_explicit_transaction_authorization_never_reads_manifest_or_database(self):
        with patch.object(reset, 'load_manifest') as manifest, patch.object(reset, 'LocalReset') as runner, \
                patch('sys.stderr', new_callable=io.StringIO):
            self.assertEqual(1, reset.main(['--manifest', '.local/unused.json', '--apply']))
            manifest.assert_not_called()
            runner.assert_not_called()

    def test_default_dry_run_reports_counts_without_backup_or_mutation(self):
        runner = FakeRunner()
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / 'mysql'
            executable.touch()
            with patch.object(reset, 'load_manifest', return_value=(reset.validate_manifest(manifest_fixture()), 'digest')), \
                    patch.object(reset, 'read_env', return_value=configuration_fixture()), \
                    patch.object(reset, 'LocalReset', return_value=runner), \
                    patch.object(reset, 'apply_reset') as apply, patch('sys.stdout', new_callable=io.StringIO) as output:
                result = reset.main(['--manifest', '.local/unused.json', '--mysql-client', str(executable)])
                self.assertEqual(0, result)
                self.assertEqual([('counts', None)], runner.events)
                apply.assert_not_called()
                self.assertIn('read_only_dry_run', output.getvalue())
                self.assertNotIn(HASH, output.getvalue())
                self.assertNotIn('never-retain-plaintext', output.getvalue())

    def test_open_default_service_port_blocks_before_any_backup_directory_or_sql(self):
        with patch.object(reset.socket, 'create_connection') as connect:
            with self.assertRaises(reset.ResetError): reset.require_default_service_ports_closed()
            connect.return_value.close.assert_called()


class BackupAndFailureTests(unittest.TestCase):
    def run_offline(self, runner, directory):
        with patch.object(reset, 'require_default_service_ports_closed'), \
                patch.object(reset, 'ignored_local_path', side_effect=lambda path: path.resolve()), \
                patch('sys.stdout', new_callable=io.StringIO):
            return reset.apply_reset(runner, reset.validate_manifest(manifest_fixture()), 'manifest-digest',
                                     counts_fixture(), Path(directory))

    def test_every_backup_finishes_before_first_write_and_final_counts_are_exact(self):
        runner = FakeRunner()
        with tempfile.TemporaryDirectory() as temporary:
            backup = self.run_offline(runner, temporary)
            events = [event for event in runner.events if event[0] != 'counts']
            self.assertEqual([('backup', service) for service in reset.SERVICES], events[:6])
            self.assertEqual([('write', service) for service in reset.DELETE_ORDER], events[6:12])
            report = json.loads((backup / 'reset-evidence.json').read_text(encoding='utf-8'))
            self.assertEqual('users_seeded_catalog_api_phase_pending', report['phase'])
            self.assertEqual(list(reset.DELETE_ORDER), report['committedSchemas'])
            self.assertEqual(51, report['after']['user']['users'])
            self.assertEqual(0, report['after']['product']['products'])
            self.assertEqual(0, report['after']['inventory']['stocks'])
            self.assertNotIn(HASH, json.dumps(report))

    def test_failed_backup_prevents_all_deletes_and_keeps_completed_backups(self):
        runner = FakeRunner(fail_backup='inventory')
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(reset.ResetError): self.run_offline(runner, temporary)
            self.assertFalse(any(event[0] == 'write' for event in runner.events))
            backup = next(Path(temporary).iterdir())
            self.assertTrue((backup / 'ms_user.sql').is_file())
            report = json.loads((backup / 'reset-evidence.json').read_text(encoding='utf-8'))
            self.assertEqual([], report['committedSchemas'])
            self.assertEqual('failed_stop_and_inspect_retained_backups', report['phase'])

    def test_partial_transaction_failure_stops_without_auto_restore_or_later_writes(self):
        runner = FakeRunner(fail_sql='cart')
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(reset.ResetError): self.run_offline(runner, temporary)
            self.assertEqual([('write', 'order'), ('write', 'payment'), ('write', 'cart')],
                             [event for event in runner.events if event[0] == 'write'])
            backup = next(Path(temporary).iterdir())
            self.assertEqual(6, len(list(backup.glob('ms_*.sql'))))
            report = json.loads((backup / 'reset-evidence.json').read_text(encoding='utf-8'))
            self.assertEqual(['order', 'payment'], report['committedSchemas'])
            self.assertEqual('resetting_cart', report['failedAt'])
            self.assertEqual('cart', report['unconfirmedSchema'])

    def test_count_change_while_backing_up_blocks_all_destructive_statements(self):
        runner = FakeRunner()
        runner.current['user']['users'] += 1
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(reset.ResetError): self.run_offline(runner, temporary)
            self.assertFalse(any(event[0] == 'write' for event in runner.events))
            backup = next(Path(temporary).iterdir())
            self.assertEqual(6, len(list(backup.glob('ms_*.sql'))))


if __name__ == '__main__':
    unittest.main()
