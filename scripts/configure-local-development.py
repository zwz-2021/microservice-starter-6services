"""Provision fresh User/Product development schemas, ignored secrets and IDEA configs.

Read the bootstrap password only from MYSQL_PWD. Refuse to overwrite any existing
project credentials, schemas or accounts. Never store the bootstrap password.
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

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-client', type=Path, required=True)
    parser.add_argument('--java-home', type=Path, required=True)
    parser.add_argument('--port', type=int, default=3306)
    args = parser.parse_args()
    if not os.environ.get('MYSQL_PWD'):
        raise SystemExit('Set MYSQL_PWD in the invoking process for bootstrap only.')
    java_home = args.java_home.resolve()
    if not (java_home / 'bin/java.exe').is_file():
        raise SystemExit('Selected Java home is missing java.exe.')
    development = ROOT / '.local/development'
    key_directory = development / 'jwt'
    configs = ROOT / '.idea/runConfigurations'
    targets = [ROOT / '.env', key_directory / 'private.pem', key_directory / 'public.pem',
               configs / 'UserService_Local.xml', configs / 'ProductService_Local.xml',
               ROOT / 'scripts/http-client.private.env.json']
    if any(path.exists() for path in targets):
        raise SystemExit('A development secret/config file already exists; refusing to replace it.')

    def sql(statement):
        result = subprocess.run([str(args.mysql_client.resolve()), '--no-defaults', '--protocol=TCP',
                                 '--host=127.0.0.1', f'--port={args.port}', '--user=root',
                                 '--batch', '--skip-column-names', '--default-character-set=utf8mb4'],
                                input=statement, text=True, capture_output=True, timeout=20)
        if result.returncode:
            # Do not echo SQL or native error text containing credential literals.
            match = re.search(r'ERROR\s+(\d+)', result.stderr)
            raise RuntimeError('MySQL command rejected; error ' + (match.group(1) if match else 'unavailable'))
        return result.stdout.strip()

    occupied = sql("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name IN ('ms_user','ms_product');")
    accounts = sql("SELECT COUNT(*) FROM mysql.user WHERE user IN ('user_app','user_migrate','product_app','product_migrate');")
    if occupied != '0' or accounts != '0':
        raise SystemExit('A project schema/account already exists; no changes made.')
    version = sql('SELECT VERSION();')
    configuration = {
        'JWT_PUBLIC_KEY_PATH': (key_directory / 'public.pem').as_posix(),
        'JWT_PRIVATE_KEY_PATH': (key_directory / 'private.pem').as_posix(),
        'JWT_KID': 'dev-' + datetime.now(timezone.utc).strftime('%Y%m%d') + '-' + secrets.token_hex(3),
        'ADMIN_USERNAME': 'local_admin', 'ADMIN_PASSWORD': secrets.token_hex(24),
        'ORDER_SERVICE_TOKEN': secrets.token_hex(24), 'CART_SERVICE_TOKEN': secrets.token_hex(24),
        'INVENTORY_SERVICE_TOKEN': secrets.token_hex(24),
    }
    for service in ('user', 'product'):
        prefix = service.upper()
        configuration |= {
            f'{prefix}_DB_URL': f'jdbc:mysql://127.0.0.1:{args.port}/ms_{service}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true&connectTimeout=1000&socketTimeout=2000&allowPublicKeyRetrieval=true&useSSL=false',
            f'{prefix}_DB_USER': service + '_app', f'{prefix}_DB_PASSWORD': secrets.token_hex(24),
            f'{prefix}_MIGRATION_USER': service + '_migrate', f'{prefix}_MIGRATION_PASSWORD': secrets.token_hex(24),
        }
    key_directory.mkdir(parents=True, exist_ok=True)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    targets[1].write_bytes(private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    targets[2].write_bytes(private_key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    template = (ROOT / '.env.example').read_text(encoding='utf-8')
    template = re.sub(r'^# Template only;.*$', '# Local development secrets generated from .env.example; ignored by Git.', template, count=1, flags=re.M)
    for name, value in configuration.items():
        template = re.sub(r'^#?\s*' + re.escape(name) + r'=.*$', lambda match, v=value, n=name: n + '=' + v, template, flags=re.M)
    targets[0].write_text(template, encoding='utf-8')

    # Save generated credentials before DDL: preserve recoverability if MySQL DDL partly fails.
    # No DROP/ALTER USER, existing object replacement, persistent data reset or root password changes.
    for service in ('user', 'product'):
        prefix = service.upper()
        sql(f'CREATE DATABASE ms_{service} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs;')
        for role, password_key in (('app', f'{prefix}_DB_PASSWORD'), ('migrate', f'{prefix}_MIGRATION_PASSWORD')):
            account = service + '_' + role
            password = configuration[password_key]
            grants = 'SELECT,INSERT,UPDATE,DELETE'
            if role == 'migrate':
                grants += ',CREATE,ALTER,DROP,INDEX,REFERENCES'
            sql(f"CREATE USER '{account}'@'127.0.0.1' IDENTIFIED BY '{password}'; GRANT {grants} ON ms_{service}.* TO '{account}'@'127.0.0.1';")

    configs.mkdir(parents=True, exist_ok=True)
    for service, config_name, main_class in (
        ('user', 'UserService_Local.xml', 'local.ms.user.UserApplication'),
        ('product', 'ProductService_Local.xml', 'local.ms.product.ProductApplication'),
    ):
        component = ET.Element('component', name='ProjectRunConfigurationManager')
        run = ET.SubElement(component, 'configuration', {'default': 'false', 'name': service + '-service Local', 'type': 'Application', 'factoryName': 'Application'})
        for name, value in [('MAIN_CLASS_NAME', main_class), ('ALTERNATIVE_JRE_PATH', java_home.as_posix()),
                            ('ALTERNATIVE_JRE_PATH_ENABLED', 'true'), ('VM_PARAMETERS', '-Duser.timezone=UTC'),
                            ('WORKING_DIRECTORY', '$PROJECT_DIR$')]:
            ET.SubElement(run, 'option', name=name, value=value)
        ET.SubElement(run, 'module', name=service + '-service')
        envs = ET.SubElement(run, 'envs')
        selected = {name: value for name, value in configuration.items() if name.startswith(service.upper() + '_') or name in ('JWT_PUBLIC_KEY_PATH', 'JWT_KID', 'ORDER_SERVICE_TOKEN')}
        selected['PORT'] = '8081' if service == 'user' else '8082'
        selected['BIND_ADDRESS'] = '127.0.0.1'
        if service == 'user':
            selected |= {name: configuration[name] for name in ('JWT_PRIVATE_KEY_PATH', 'ADMIN_USERNAME', 'ADMIN_PASSWORD')}
        else:
            selected |= {name: configuration[name] for name in ('CART_SERVICE_TOKEN', 'INVENTORY_SERVICE_TOKEN')}
        for name, value in selected.items():
            ET.SubElement(envs, 'env', name=name, value=value)
        method = ET.SubElement(run, 'method', v='2')
        ET.SubElement(method, 'option', name='Make', enabled='true')
        ET.indent(component)
        ET.ElementTree(component).write(configs / config_name, encoding='utf-8', xml_declaration=True)
    targets[-1].write_text(json.dumps({'local': {'adminUsername': configuration['ADMIN_USERNAME'], 'adminPassword': configuration['ADMIN_PASSWORD']}}, indent=2) + '\n', encoding='utf-8')
    metadata = {'timeUtc': datetime.now(timezone.utc).isoformat(), 'mysqlVersion': version, 'host': '127.0.0.1', 'port': args.port,
                'schemas': ['ms_user', 'ms_product'], 'accounts': ['user_app', 'user_migrate', 'product_app', 'product_migrate'],
                'bootstrapPasswordStored': False, 'javaHome': java_home.as_posix()}
    (development / 'setup.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    print('Created ms_user/ms_product, four restricted accounts, RSA-3072 keys and .env.')
    print('Prepared two ignored IDEA configurations and the private HTTP Client environment.')
    print('MySQL version: ' + version + '; no bootstrap password persisted.')


if __name__ == '__main__':
    main()
