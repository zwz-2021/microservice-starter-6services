"""Plan or explicitly rebuild local demo business data, retaining all Flyway history.

Default is read-only: validate an ignored manifest and report aggregate table counts.
Only --apply together with --reset-transactions permits backups and destructive SQL.
All six service schemas are backed up first, with separate service connections.
Each schema is changed in its own transaction; this is NOT a cross-schema transaction.
On failure, keep backups and stop. Never attempt an automatic restore or continuation.

This phase clears business tables and seeds 1 ADMIN + 50 USER accounts only.
Product/stock creation is deliberately left to a later authenticated API phase.
Stop every project service before applying, including processes on nondefault ports.
The automatic listener guard checks loopback ports 8081 through 8086.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from typing import Any
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
SERVICES = ('user', 'product', 'inventory', 'cart', 'order', 'payment')
DELETE_ORDER = ('order', 'payment', 'cart', 'inventory', 'product', 'user')
TABLES = {
    'user': ('api_dedup', 'users'),
    'product': ('api_dedup', 'products'),
    'inventory': ('api_dedup', 'reservation_items', 'stock_adjustments', 'reservations', 'stocks'),
    'cart': ('api_dedup', 'checkout_cleanups', 'cart_items', 'carts'),
    'order': ('coordination_tasks', 'order_operations', 'order_items', 'orders'),
    'payment': ('api_dedup', 'payments'),
}
HISTORY = 'flyway_schema_history'
CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
PHONE = re.compile(r'1[3-9][0-9]{9}\Z')
BCRYPT = re.compile(r'\$2[aby]\$(?:0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}\Z')
PRICE = re.compile(r'(?:0|[1-9][0-9]{0,5})\.[0-9]{2}\Z')


class ResetError(Exception):
    """Messages must never include manifest values, SQL, credentials or client output."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ResetError(message)


def read_env(path: Path) -> dict[str, str]:
    """Reuse the established parser without constructing its acceptance runner."""
    spec = importlib.util.spec_from_file_location('demo_reset_env_reader', ROOT / 'scripts/smoke-four-services.py')
    require(spec is not None and spec.loader is not None, 'Existing local configuration parser is unavailable.')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.read_env(path)


def ignored_local_path(path: Path, root: Path = ROOT) -> Path:
    root = root.resolve()
    local = (root / '.local').resolve()
    resolved = path.resolve()
    require(local.is_relative_to(root) and resolved.is_relative_to(local),
            'Manifest and backup paths must remain inside this workspace .local directory.')
    return resolved


def validate_manifest(value: Any) -> dict[str, Any]:
    require(isinstance(value, dict), 'Manifest must be a JSON object.')
    admin = value.get('admin')
    require(isinstance(admin, dict) and admin.get('id') == 'admin' and admin.get('username') == 'admin',
            'Manifest must contain exactly the admin identity named admin.')
    require(isinstance(admin.get('passwordHash'), str) and BCRYPT.fullmatch(admin['passwordHash']) is not None,
            'Administrator passwordHash must be a valid BCrypt string.')
    users = value.get('users')
    require(isinstance(users, list) and len(users) == 50, 'Manifest must contain exactly 50 ordinary users.')
    names: set[str] = set()
    normalized_users = []
    for user in users:
        require(isinstance(user, dict), 'Each manifest user must be an object.')
        name = user.get('username')
        require(isinstance(name, str) and PHONE.fullmatch(name) is not None and user.get('id') == name,
                'Every ordinary user must have matching phone-format id and username.')
        require(name not in names, 'Manifest contains duplicate ordinary user identities.')
        require(isinstance(user.get('passwordHash'), str) and BCRYPT.fullmatch(user['passwordHash']) is not None,
                'Every ordinary user passwordHash must be a valid BCrypt string.')
        names.add(name)
        normalized_users.append({'id': name, 'username': name, 'passwordHash': user['passwordHash']})
    required_phone = value.get('requiredPhone')
    require(isinstance(required_phone, str) and PHONE.fullmatch(required_phone) is not None
            and required_phone in names, 'The manifest-required phone identity must appear among ordinary users.')
    products = value.get('products')
    require(isinstance(products, list) and len(products) == 50, 'Manifest must contain exactly 50 products.')
    product_names: set[str] = set()
    for product in products:
        require(isinstance(product, dict), 'Each manifest product must be an object.')
        name = product.get('name')
        require(isinstance(name, str) and name == name.strip() and 1 <= len(name) <= 120,
                'Product names must contain 1 to 120 characters with no edge whitespace.')
        require(name.casefold() not in product_names, 'Manifest contains duplicate product names.')
        product_names.add(name.casefold())
        require(isinstance(product.get('description'), str) and len(product['description']) <= 2000,
                'Every product must contain a description no longer than 2000 characters.')
        price = product.get('unitPrice')
        require(isinstance(price, str) and PRICE.fullmatch(price) is not None and Decimal(price) > 0,
                'Every product unitPrice must be a positive two-decimal currency string within contract limits.')
        require(product.get('currency') == 'CNY' and product.get('status') in ('DRAFT', 'ON_SALE', 'OFF_SALE'),
                'Product currency or status is outside the existing contract.')
        quantity = product.get('initialQty')
        require(type(quantity) is int and 0 <= quantity <= 1_000_000_000,
                'Every product initialQty must be an integer between zero and one billion.')
    # Deliberately do not retain optional plaintext passwords or arbitrary input fields.
    return {'admin': {'id': 'admin', 'username': 'admin', 'passwordHash': admin['passwordHash']},
            'users': normalized_users, 'productCount': len(products)}


def load_manifest(path: Path) -> tuple[dict[str, Any], str]:
    path = ignored_local_path(path)
    require(path.is_file() and path.stat().st_size <= 1_048_576, 'Manifest is missing or exceeds the one MiB limit.')
    raw = path.read_bytes()
    try:
        value = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeError, json.JSONDecodeError):
        raise ResetError('Manifest is not valid UTF-8 JSON.') from None
    return validate_manifest(value), hashlib.sha256(raw).hexdigest()


def validate_configuration(config: dict[str, str]) -> dict[str, tuple[str, int, str]]:
    endpoints = {}
    for service in SERVICES:
        prefix = service.upper()
        for suffix in ('_DB_URL', '_DB_USER', '_DB_PASSWORD', '_MIGRATION_USER', '_MIGRATION_PASSWORD'):
            require(bool(config.get(prefix + suffix)), service + ': required local database configuration is missing.')
        try:
            address = config[prefix + '_DB_URL']
            require(address.startswith('jdbc:mysql://'), service + ': only a local MySQL JDBC address is allowed.')
            parsed = urlsplit(address.removeprefix('jdbc:'))
            port = parsed.port or 3306
        except ValueError:
            raise ResetError(service + ': database address is invalid.') from None
        require(parsed.scheme == 'mysql' and parsed.hostname in ('127.0.0.1', 'localhost', '::1')
                and parsed.username is None and parsed.password is None and not parsed.fragment
                and parsed.path == '/ms_' + service and 1 <= port <= 65535,
                service + ': database must be loopback and belong to its own ms_* schema.')
        require(config[prefix + '_DB_USER'].lower() != 'root', service + ': refuse a root runtime account.')
        endpoints[service] = (parsed.hostname, port, 'ms_' + service)
    return endpoints


def require_default_service_ports_closed() -> None:
    open_ports = set()
    for port in range(8081, 8087):
        for host in ('127.0.0.1', '::1'):
            try:
                connection = socket.create_connection((host, port), timeout=0.2)
            except OSError:
                continue
            connection.close()
            open_ports.add(port)
    require(not open_ports, 'A service listener exists on ports 8081-8086; stop all project services before applying.')


def sql_string(value: str) -> str:
    # Literals remain on stdin and cannot become shell syntax or SQL escape sequences.
    return "CONVERT(X'" + value.encode('utf-8').hex() + "' USING utf8mb4)"


def rebuild_statement(service: str, manifest: dict[str, Any]) -> str:
    require(service in TABLES, 'Unknown schema requested for reset.')
    statements = ["SET SESSION time_zone='+00:00'", 'SET SESSION innodb_lock_wait_timeout=5', 'START TRANSACTION']
    statements.extend('DELETE FROM `' + table + '`' for table in TABLES[service])
    if service == 'user':
        rows = []
        for identity, role in [(manifest['admin'], 'ADMIN')] + [(user, 'USER') for user in manifest['users']]:
            rows.append('(' + ','.join(sql_string(identity[field]) for field in ('id', 'username', 'passwordHash'))
                        + ", 'ACTIVE', '" + role + "', 0, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))")
        statements.append('INSERT INTO users (id,username,password_hash,status,roles,version,created_at,updated_at) VALUES '
                          + ','.join(rows))
    statements.append('COMMIT')
    return ';\n'.join(statements) + ';\n'


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1_048_576), b''):
            digest.update(chunk)
    return digest.hexdigest()


class LocalReset:
    def __init__(self, config: dict[str, str], mysql: Path, dump: Path):
        self.config = config
        self.endpoints = validate_configuration(config)
        self.mysql = mysql.resolve()
        self.dump = dump.resolve()

    def connection(self, service: str, role: str = 'app') -> tuple[list[str], dict[str, str]]:
        host, port, schema = self.endpoints[service]
        prefix = service.upper()
        account = self.config[prefix + ('_DB_USER' if role == 'app' else '_MIGRATION_USER')]
        password = self.config[prefix + ('_DB_PASSWORD' if role == 'app' else '_MIGRATION_PASSWORD')]
        environment = os.environ.copy()
        # An inherited default group must not silently change the intended connection.
        environment.pop('MYSQL_TEST_LOGIN_FILE', None)
        environment['MYSQL_PWD'] = password
        return ['--no-defaults', '--protocol=TCP', '--host=' + host, '--port=' + str(port),
                '--user=' + account, '--default-character-set=utf8mb4'], environment

    def sql(self, service: str, statement: str) -> str:
        arguments, environment = self.connection(service)
        command = [str(self.mysql), *arguments, '--database=' + self.endpoints[service][2],
                   '--batch', '--skip-column-names', '--connect-timeout=5']
        try:
            result = subprocess.run(command, input=statement, text=True, encoding='utf-8',
                                    capture_output=True, env=environment, timeout=120, creationflags=CREATE_FLAGS)
        except (OSError, subprocess.TimeoutExpired):
            raise ResetError(service + ': MySQL command could not complete; output withheld.') from None
        require(result.returncode == 0, service + ': MySQL command failed; SQL and native output withheld.')
        return result.stdout.strip()

    def counts(self) -> dict[str, dict[str, int]]:
        result = {}
        for service in SERVICES:
            require(self.sql(service, 'SELECT DATABASE();') == self.endpoints[service][2],
                    service + ': active database does not match its configured ownership.')
            expected = {*TABLES[service], HISTORY}
            observed = set(self.sql(service, 'SHOW TABLES;').splitlines())
            require(observed == expected, service + ': unexpected or missing tables; refusing a partial reset.')
            # Existing migrations define no triggers. Refuse unexpected visible triggers.
            require(not self.sql(service, 'SHOW TRIGGERS;'), service + ': unexpected triggers require manual review.')
            statement = ' UNION ALL '.join("SELECT '" + table + "',COUNT(*) FROM `" + table + '`'
                                           for table in sorted(expected)) + ';'
            rows = {}
            for line in self.sql(service, statement).splitlines():
                fields = line.split('\t')
                require(len(fields) == 2 and fields[0] in expected and fields[1].isdigit(),
                        service + ': count query returned an invalid result.')
                rows[fields[0]] = int(fields[1])
            require(rows.keys() == expected, service + ': count result is incomplete.')
            result[service] = rows
        return result

    def backup(self, service: str, destination: Path) -> dict[str, Any]:
        arguments, environment = self.connection(service, 'migration')
        command = [str(self.dump), *arguments, '--single-transaction', '--skip-lock-tables',
                   '--no-tablespaces', '--set-gtid-purged=OFF', '--column-statistics=0',
                   '--skip-triggers', '--result-file=' + str(destination), self.endpoints[service][2]]
        try:
            result = subprocess.run(command, capture_output=True, env=environment, timeout=300,
                                    creationflags=CREATE_FLAGS)
        except (OSError, subprocess.TimeoutExpired):
            raise ResetError(service + ': backup command could not complete; no automatic restore is attempted.') from None
        require(result.returncode == 0 and destination.is_file() and destination.stat().st_size > 0,
                service + ': backup failed or is empty; destructive phase must not start.')
        return {'file': destination.name, 'bytes': destination.stat().st_size, 'sha256': hash_file(destination)}


def write_report(path: Path, report: dict[str, Any]) -> None:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def apply_reset(runner: LocalReset, manifest: dict[str, Any], manifest_digest: str,
                before: dict[str, dict[str, int]], backup_root: Path = ROOT / '.local/backups') -> Path:
    require_default_service_ports_closed()
    backup_root = ignored_local_path(backup_root)
    backup_root.mkdir(parents=True, exist_ok=True)
    backup = backup_root / ('demo-reset-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(4))
    backup.mkdir(exist_ok=False)
    report: dict[str, Any] = {'operation': 'authorized local demo reset; API catalog phase remains pending',
                              'timeUtc': datetime.now(timezone.utc).isoformat(), 'manifestSha256': manifest_digest,
                              'phase': 'backing_up', 'before': before, 'backups': {}, 'committedSchemas': [],
                              'plannedUsers': 51, 'plannedProductsForLaterApiPhase': 50,
                              'flywayHistoryPreserved': True, 'crossSchemaAtomic': False}
    report_path = backup / 'reset-evidence.json'
    print('Backup directory: ' + str(backup), flush=True)
    write_report(report_path, report)
    try:
        for service in SERVICES:
            report['backups'][service] = runner.backup(service, backup / ('ms_' + service + '.sql'))
            write_report(report_path, report)
        report['phase'] = 'backups_complete'
        write_report(report_path, report)
        require_default_service_ports_closed()
        require(runner.counts() == before, 'Database counts changed during backup; refusing destructive phase.')
        for service in DELETE_ORDER:
            report['phase'] = 'resetting_' + service
            write_report(report_path, report)
            runner.sql(service, rebuild_statement(service, manifest))
            report['committedSchemas'].append(service)
            write_report(report_path, report)
        report['phase'] = 'verifying_counts'
        write_report(report_path, report)
        after = runner.counts()
        for service in SERVICES:
            require(after[service][HISTORY] == before[service][HISTORY], service + ': Flyway history count changed.')
            for table in TABLES[service]:
                expected = 51 if service == 'user' and table == 'users' else 0
                require(after[service][table] == expected, service + ': post-reset aggregate count mismatch.')
        require(runner.sql('user', "SELECT COUNT(*) FROM users WHERE id=username AND status='ACTIVE' AND roles='ADMIN';") == '1',
                'Administrator aggregate verification failed.')
        require(runner.sql('user', "SELECT COUNT(*) FROM users WHERE id=username AND status='ACTIVE' AND roles='USER';") == '50',
                'Ordinary-user aggregate verification failed.')
        report['after'] = after
        report['phase'] = 'users_seeded_catalog_api_phase_pending'
        write_report(report_path, report)
        print('Applied: 1 administrator + 50 ordinary users; product/inventory tables remain empty for the API phase.', flush=True)
        return backup
    except BaseException:
        report['failedAt'] = report['phase']
        # A lost connection after COMMIT can hide a successful commit. Never automatically
        # retry or claim rollback for a schema whose command did not return successfully.
        failed_schema = report['phase'].removeprefix('resetting_') if report['phase'].startswith('resetting_') else None
        report['unconfirmedSchema'] = failed_schema if failed_schema not in report['committedSchemas'] else None
        report['phase'] = 'failed_stop_and_inspect_retained_backups'
        try:
            write_report(report_path, report)
        except OSError:
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--manifest', type=Path, required=True, help='Ignored .local JSON input; never printed.')
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env')
    parser.add_argument('--mysql-client', type=Path, default=Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe'))
    parser.add_argument('--mysqldump', type=Path, help='Defaults to mysqldump beside the selected mysql client.')
    parser.add_argument('--apply', action='store_true', help='Explicitly request backups and business-data replacement.')
    parser.add_argument('--reset-transactions', action='store_true', help='Confirm authorization to clear all related transaction data.')
    args = parser.parse_args(argv)
    try:
        require(not args.apply or args.reset_transactions, '--apply requires explicit --reset-transactions authorization.')
        manifest, digest = load_manifest(args.manifest)
        config = read_env(args.env_file.resolve())
        dump = args.mysqldump or args.mysql_client.with_name('mysqldump.exe' if os.name == 'nt' else 'mysqldump')
        require(args.mysql_client.is_file(), 'The configured MySQL client is unavailable.')
        if args.apply:
            require(dump.is_file(), 'The configured mysqldump is unavailable; refusing destructive phase.')
            require_default_service_ports_closed()
        runner = LocalReset(config, args.mysql_client, dump)
        counts = runner.counts()
        print(json.dumps({'mode': 'apply' if args.apply else 'read_only_dry_run', 'tables': counts,
                          'plannedAdministratorCount': 1, 'plannedOrdinaryUserCount': 50,
                          'productsValidatedForLaterApiPhase': manifest['productCount']}, indent=2), flush=True)
        if not args.apply:
            print('Dry run: no backups, database writes or seed files were created.', flush=True)
            return 0
        apply_reset(runner, manifest, digest, counts)
        return 0
    except ResetError as error:
        print('STOP: ' + str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('STOP: interrupted; keep existing backups and inspect any recorded committed schemas.', file=sys.stderr)
        return 130
    except Exception as error:
        print('STOP: ' + type(error).__name__ + '; sensitive input and native output withheld. Inspect retained backups if created.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
