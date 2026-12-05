"""Report Linux cloud prerequisites without starting services or reading secrets.

Exit 0 means the requested tool/dependency checks passed, not that Phase 3.7
collection or model publication passed. Use --require-docker for its local-engine
prerequisites. Actual image builds, short capture and durable storage need separate
evidence before starting the existing 18-hour protocol.
"""
import argparse
from datetime import datetime, timezone
import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def command(args):
    try:
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                                timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (result.stdout + result.stderr).strip() if result.returncode == 0 else None


def tool(name):
    return shutil.which(name)


def collect(args):
    checks = []

    def check(name, ok, observed, required):
        checks.append(dict(name=name, ok=bool(ok), observed=observed, required=required))

    expected_python = (ROOT / 'detection-platform/.python-version').read_text().strip()
    check('platform', platform.system() == 'Linux', platform.system(), 'Linux')
    check('python', platform.python_implementation() == 'CPython'
          and platform.python_version() == expected_python,
          platform.python_implementation() + ' ' + platform.python_version(),
          'CPython ' + expected_python)
    java_home = os.environ.get('JAVA_HOME')
    java = str(Path(java_home) / 'bin/java') if java_home else tool('java')
    javac = str(Path(java_home) / 'bin/javac') if java_home else tool('javac')
    java_output = command([java, '-version']) if java else None
    javac_output = command([javac, '-version']) if javac else None
    # Java echoes JAVA_TOOL_OPTIONS; keep only the version, never arbitrary options.
    java_match = re.search(r'version "([\w.+-]+)"', java_output or '')
    javac_match = re.search(r'\bjavac ([\w.+-]+)', javac_output or '')
    java_version = java_match.group(1) if java_match else None
    javac_version = javac_match.group(1) if javac_match else None
    check('java', bool(java_version and java_version.split('.')[0] == '21'), java_version, 'JDK 21')
    check('javac', bool(javac_version and javac_version.split('.')[0] == '21'), javac_version, 'JDK 21 compiler')
    check('shell', bool(tool('bash') and tool('sh')), bool(tool('bash') and tool('sh')), 'bash and sh')
    check('openssl', bool(tool('openssl')), bool(tool('openssl')), 'openssl for fresh local credentials')
    check('maven_wrapper', (ROOT / 'mvnw').is_file()
          and (ROOT / '.mvn/wrapper/maven-wrapper.properties').is_file(),
          'sh mvnw', 'repository Maven wrapper')
    if args.with_frontend:
        node_version = command(['node', '--version']) if tool('node') else None
        match = re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)', node_version or '')
        version = tuple(map(int, match.groups())) if match else (0, 0, 0)
        allowed = (version[0] == 20 and version >= (20, 19, 0)) or version >= (22, 12, 0)
        check('node', allowed, node_version, '^20.19.0 || >=22.12.0')
        npm_version = command(['npm', '--version']) if tool('npm') else None
        check('npm', bool(npm_version), npm_version, 'npm with npm ci support')

    if not args.runtimes_only:
        for lock in ('requirements-test.txt', 'requirements-if.txt'):
            for line in (ROOT / 'detection-platform' / lock).read_text().splitlines():
                match = re.match(r'^([\w.-]+)==([\w.]+)', line)
                if not match or ('sys_platform == "win32"' in line and platform.system() != 'Windows'):
                    continue
                name, expected = match.groups()
                try:
                    actual = metadata.version(name)
                except metadata.PackageNotFoundError:
                    actual = None
                check(name, actual == expected, actual, expected)
        for name in ('numpy', 'scipy', 'sklearn', 'joblib'):
            try:
                importlib.import_module(name)
                loaded = True
            except Exception:
                loaded = False
            check(name + '_import', loaded, loaded, 'importable in this interpreter')

    docker = {'environmentConsistent': True, 'localUnixEngine': False,
              'composeAvailable': False, 'daemonAvailable': False, 'linuxContainers': False}
    if tool('docker'):
        if os.environ.get('DOCKER_CONTEXT'):
            endpoint = command(['docker', 'context', 'inspect', os.environ['DOCKER_CONTEXT'],
                                '--format', '{{.Endpoints.docker.Host}}'])
        else:
            endpoint = os.environ.get('DOCKER_HOST') or command(
                ['docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}'])
        # The runner checks DOCKER_HOST first, while the CLI prefers CONTEXT.
        # Even `context inspect default` can reflect DOCKER_HOST. Require one
        # selector instead of trusting an ambiguous comparison of endpoints.
        if os.environ.get('DOCKER_CONTEXT') and os.environ.get('DOCKER_HOST'):
            docker['environmentConsistent'] = False
        docker['localUnixEngine'] = bool(endpoint and endpoint.startswith('unix://'))
        docker['composeAvailable'] = command(['docker', 'compose', 'version', '--short']) is not None
        # Do not connect to a remote daemon or emit interpolated Docker diagnostics.
        if docker['localUnixEngine'] and docker['environmentConsistent']:
            docker['daemonAvailable'] = command(['docker', 'info', '--format', '{{.ServerVersion}}']) is not None
            docker['linuxContainers'] = command(['docker', 'info', '--format', '{{.OSType}}']) == 'linux'
    if args.require_docker:
        for key, value in docker.items():
            required = 'set only one of DOCKER_HOST and DOCKER_CONTEXT' if key == 'environmentConsistent' else True
            check(key, value, value, required)

    memory = None
    if hasattr(os, 'sysconf'):
        try:
            memory = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
        except (ValueError, OSError):
            pass
    report = {
        'checkedAtUtc': datetime.now(timezone.utc).isoformat(),
        'scope': 'runtimes' if args.runtimes_only else 'development_dependencies',
        'status': 'PASSED' if all(item['ok'] for item in checks) else 'BLOCKED',
        'checks': checks,
        'dockerPrerequisites': docker,
        'resources': {'logicalCpus': os.cpu_count(), 'hostMemoryBytes': memory,
                      'checkoutDiskFreeBytes': shutil.disk_usage(ROOT).free},
        'collectionValidation': 'NOT_RUN',
        'remainingCollectionChecks': [
            'Generate fresh ignored credentials with infrastructure/provision.py.',
            'Build all six service images with a new explicit prefix; cache pinned infrastructure images.',
            'Prepare a unique run, ensure log directories are writable by container UID 65532.',
            'Run and inspect a short capture on this machine before the full protocol.',
            'Confirm continuous 18-hour execution plus startup/finalization and preserve .local evidence.',
            'Keep the 256/100/100 gates and independent test data; collect real publication/rollback evidence.',
        ],
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtimes-only', action='store_true')
    parser.add_argument('--with-frontend', action='store_true')
    parser.add_argument('--require-docker', action='store_true')
    parser.add_argument('--output', type=Path, help='Optional JSON report, normally under .local/.')
    args = parser.parse_args()
    report = collect(args)
    text = json.dumps(report, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
    print(text, end='')
    raise SystemExit(0 if report['status'] == 'PASSED' else 1)


if __name__ == '__main__':
    main()
