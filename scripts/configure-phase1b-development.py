"""Add only Inventory/Cart schemas and ignored local config to existing Phase 1-A.

Bootstrap credentials come from MYSQL_PWD and are never persisted. DDL is not
atomic: generated credentials are saved first; failures require inspection.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ('inventory', 'cart')


def load_env(path):
    return dict(line.strip().split('=', 1) for line in path.read_text(encoding='utf-8-sig').splitlines()
                if line.strip() and not line.lstrip().startswith('#') and '=' in line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-client', type=Path, required=True)
    parser.add_argument('--java-home', type=Path, required=True)
    parser.add_argument('--port', type=int, default=3306)
    parser.add_argument('--bootstrap-user', default='root')
    args = parser.parse_args()
    if not os.environ.get('MYSQL_PWD'):
        raise SystemExit('Provide MYSQL_PWD in the bootstrap process environment.')
    if not (args.java_home / 'bin/java.exe').is_file() or not args.mysql_client.is_file():
        raise SystemExit('Java or MySQL client path missing.')
    env_path = ROOT / '.env'
    configuration = load_env(env_path)
    for name in ('PRODUCT_DB_URL', 'JWT_PUBLIC_KEY_PATH', 'JWT_KID', 'ORDER_SERVICE_TOKEN',
                 'INVENTORY_SERVICE_TOKEN', 'CART_SERVICE_TOKEN'):
        if name not in configuration:
            raise SystemExit('Existing Phase 1-A configuration incomplete: ' + name)
    if any(name.startswith(('INVENTORY_DB_', 'CART_DB_', 'INVENTORY_MIGRATION_', 'CART_MIGRATION_'))
           and not value.startswith('REPLACE_') for name, value in configuration.items()):
        raise SystemExit('New-service credentials already exist. Inspect partial state; no changes made.')
    configs = ROOT / '.idea/runConfigurations'
    if any((configs / (s.title() + 'Service_Local.xml')).exists() for s in SERVICES):
        raise SystemExit('New-service IDEA configuration already exists; no changes made.')

    def sql(statement):
        result = subprocess.run([str(args.mysql_client.resolve()), '--no-defaults', '--protocol=TCP',
                                 '--host=127.0.0.1', f'--port={args.port}', '--user=' + args.bootstrap_user,
                                 '--batch', '--skip-column-names', '--default-character-set=utf8mb4'],
                                input=statement, text=True, capture_output=True, timeout=20,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            error = re.search(r'ERROR\s+(\d+)', result.stderr)
            raise RuntimeError('Bootstrap rejected; MySQL error ' + (error.group(1) if error else 'unknown') +
                               '. Inspect retained configuration; no automatic reset.')
        return result.stdout.strip()

    schemas = sql("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name IN ('ms_inventory','ms_cart');")
    accounts = sql("SELECT COUNT(*) FROM mysql.user WHERE user IN ('inventory_app','inventory_migrate','cart_app','cart_migrate');")
    if schemas != '0' or accounts != '0':
        raise SystemExit('An Inventory/Cart schema/account exists; refusing to overwrite it.')
    version = sql('SELECT VERSION();')
    additions = {}
    for service in SERVICES:
        prefix = service.upper()
        additions |= {
            prefix + '_DB_URL': f'jdbc:mysql://127.0.0.1:{args.port}/ms_{service}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&connectTimeout=1000&socketTimeout=2000&allowPublicKeyRetrieval=true&useSSL=false',
            prefix + '_DB_USER': service + '_app', prefix + '_DB_PASSWORD': secrets.token_hex(24),
            prefix + '_MIGRATION_USER': service + '_migrate', prefix + '_MIGRATION_PASSWORD': secrets.token_hex(24),
        }
    if 'PRODUCT_BASE_URL' not in configuration:
        additions['PRODUCT_BASE_URL'] = 'http://127.0.0.1:8082'
    text = env_path.read_text(encoding='utf-8-sig')
    extra = []
    for name, value in additions.items():
        pattern = r'^' + re.escape(name) + r'=.*$'
        if re.search(pattern, text, re.M):
            text = re.sub(pattern, lambda match, n=name, v=value: n + '=' + v, text, flags=re.M)
        else:
            extra.append(name + '=' + value)
    text += '\n# Phase 1-B Inventory/Cart local development (ignored secrets)\n' + '\n'.join(extra) + '\n'
    env_path.write_text(text, encoding='utf-8')
    configuration |= additions
    for service in SERVICES:
        prefix = service.upper()
        sql(f'CREATE DATABASE ms_{service} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;')
        for role in ('app', 'migrate'):
            password = configuration[prefix + ('_DB_PASSWORD' if role == 'app' else '_MIGRATION_PASSWORD')]
            grants = 'SELECT,INSERT,UPDATE,DELETE' + (',CREATE,ALTER,DROP,INDEX,REFERENCES' if role == 'migrate' else '')
            account = service + '_' + role
            sql(f"CREATE USER '{account}'@'127.0.0.1' IDENTIFIED BY '{password}'; GRANT {grants} ON ms_{service}.* TO '{account}'@'127.0.0.1';")
    configs.mkdir(parents=True, exist_ok=True)
    for service, port in (('inventory', 8083), ('cart', 8084)):
        component = ET.Element('component', name='ProjectRunConfigurationManager')
        run = ET.SubElement(component, 'configuration', {'default': 'false', 'name': service + '-service Local', 'type': 'Application', 'factoryName': 'Application'})
        for name, value in [('MAIN_CLASS_NAME', f'local.ms.{service}.{service.title()}Application'),
                            ('ALTERNATIVE_JRE_PATH', args.java_home.resolve().as_posix()),
                            ('ALTERNATIVE_JRE_PATH_ENABLED', 'true'), ('VM_PARAMETERS', '-Duser.timezone=UTC'),
                            ('WORKING_DIRECTORY', '$PROJECT_DIR$')]:
            ET.SubElement(run, 'option', name=name, value=value)
        ET.SubElement(run, 'module', name=service + '-service')
        envs = ET.SubElement(run, 'envs')
        selected = {name: value for name, value in configuration.items()
                    if name.startswith(service.upper() + '_') or name in ('JWT_PUBLIC_KEY_PATH', 'JWT_KID', 'ORDER_SERVICE_TOKEN', 'PRODUCT_BASE_URL')}
        selected |= {'PORT': str(port), 'BIND_ADDRESS': '127.0.0.1'}
        for name, value in selected.items():
            ET.SubElement(envs, 'env', name=name, value=value)
        method = ET.SubElement(run, 'method', v='2')
        ET.SubElement(method, 'option', name='Make', enabled='true')
        ET.indent(component)
        ET.ElementTree(component).write(configs / (service.title() + 'Service_Local.xml'), encoding='utf-8', xml_declaration=True)
    metadata = {'timeUtc': datetime.now(timezone.utc).isoformat(), 'mysqlVersion': version,
                'schemas': ['ms_inventory', 'ms_cart'], 'accounts': [s + '_' + r for s in SERVICES for r in ('app', 'migrate')],
                'bootstrapPasswordStored': False, 'existingCredentialsReplaced': False}
    directory = ROOT / '.local/development'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'phase1b-setup.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    print('Created only ms_inventory/ms_cart and four restricted accounts; MySQL ' + version)
    print('Appended ignored .env and created Inventory/Cart IDEA configs. Existing credentials unchanged.')


if __name__ == '__main__':
    main()
