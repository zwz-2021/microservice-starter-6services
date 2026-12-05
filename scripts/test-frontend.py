"""Run the Vue browser acceptance against six real local JVMs and existing MySQL.

No database resets or mock business services. Test records are retained.
--serve runs the development UI until interrupted; otherwise build first and
run the Playwright suite against the production preview. Only owned processes stop.
Credentials remain in child environments and are never printed.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def load_smoke():
    spec = importlib.util.spec_from_file_location('six_smoke', ROOT / 'scripts/smoke-six-services.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env')
    parser.add_argument('--mysql-client', type=Path, default=Path('C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe'))
    parser.add_argument('--java-home', type=Path, default=Path('D:/JDK/JDK21'))
    parser.add_argument('--node', type=Path, default=Path(shutil.which('node') or 'node'))
    parser.add_argument('--jvm-timezone', default='Asia/Shanghai')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--port', type=int)
    parser.add_argument('--demo-manifest', type=Path, help='Run the opt-in local demo identity workflow using an ignored local manifest.')
    args = parser.parse_args()
    node = args.node.resolve()
    version = subprocess.check_output([str(node), '--version'], text=True, creationflags=FLAGS).strip()
    if int(version.lstrip('v').split('.')[0]) < 22:
        raise SystemExit('Use Node 22.12+ or Node 24 with --node; the system default is too old.')
    if not args.serve and not (FRONTEND / 'dist/index.html').is_file():
        raise SystemExit('Build frontend first: npm run build')
    smoke = load_smoke()
    acceptance = smoke.Acceptance(args)
    preview = None
    preview_log = None
    result = 1
    evidence = {'suite': 'Vue + six real services', 'node': version, 'mockBusinessServices': False}
    try:
        acceptance.preflight()
        demo_manifest = None
        if args.demo_manifest:
            demo_manifest = args.demo_manifest.resolve()
            if not demo_manifest.is_relative_to(ROOT / '.local') or args.serve:
                raise ValueError('Demo manifest must be under .local and used in test mode')
            demo = json.loads(demo_manifest.read_text(encoding='utf-8'))
            acceptance.redactions.update(user['username'] for user in demo['users'])
            acceptance.redactions.add(demo['password'])
        # This suite does not inject faults or need the existing smoke proxy.
        acceptance.environments['order']['PAYMENT_BASE_URL'] = f'http://127.0.0.1:{acceptance.ports["payment"]}'
        acceptance.proxy.close()
        acceptance.proxy = None
        for service in smoke.SERVICES:
            acceptance.start(service, 'frontend')
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(acceptance.ready, smoke.SERVICES))
        evidence['servicePids'] = {name: process.pid for name, process in acceptance.processes.items()}
        evidence['servicePorts'] = acceptance.ports
        print('READY: six real services, separate JVMs, existing local MySQL', flush=True)
        port = args.port or (5173 if args.serve else smoke.base.free_ports(1)[0])
        child_env = os.environ.copy()
        # Vite receives addresses only. Do not copy the root .env to the browser project.
        for name in acceptance.config:
            child_env.pop(name, None)
        for name in ('user', 'product', 'inventory', 'cart', 'order'):
            child_env[f'API_{name.upper()}_TARGET'] = f'http://127.0.0.1:{acceptance.ports[name]}'
        child_env['PATH'] = str(node.parent) + os.pathsep + child_env.get('PATH', '')
        vite = [str(node), str(FRONTEND / 'node_modules/vite/bin/vite.js')]
        if not args.serve:
            vite.append('preview')
        vite += ['--host', '127.0.0.1', '--port', str(port), '--strictPort']
        preview_log = (acceptance.run / 'frontend-vite.log').open('wb')
        preview = subprocess.Popen(vite, cwd=FRONTEND, env=child_env, stdout=preview_log, stderr=subprocess.STDOUT, creationflags=FLAGS)
        address = f'http://127.0.0.1:{port}'
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if preview.poll() is not None:
                raise RuntimeError('Frontend preview exited; check retained local log')
            try:
                with urllib.request.urlopen(address, timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError('Frontend preview startup timeout')
        print('WEB: ' + address, flush=True)
        evidence['baseURL'] = address
        if args.serve:
            print('Development preview ready. Press Ctrl+C to stop only this runner\'s processes.', flush=True)
            while preview.poll() is None:
                time.sleep(1)
            result = preview.returncode
        else:
            child_env['E2E_BASE_URL'] = address
            child_env['E2E_ADMIN_USERNAME'] = acceptance.config['ADMIN_USERNAME']
            child_env['E2E_ADMIN_PASSWORD'] = acceptance.config['ADMIN_PASSWORD']
            child_env['E2E_ARTIFACT_DIR'] = str(acceptance.run)
            command = [str(node), str(FRONTEND / 'node_modules/@playwright/test/cli.js'), 'test']
            if demo_manifest:
                child_env['E2E_DEMO_MANIFEST'] = str(demo_manifest)
                command.append('tests/e2e/local-demo.spec.ts')
            completed = subprocess.run(command, cwd=FRONTEND, env=child_env, creationflags=FLAGS, timeout=300,
                                       capture_output=True, text=True, encoding='utf-8', errors='replace')
            console = completed.stdout + completed.stderr
            for secret in sorted(acceptance.redactions | {acceptance.config['ADMIN_USERNAME']}, key=len, reverse=True):
                if secret:
                    console = console.replace(secret, '[redacted]')
            (acceptance.run / 'frontend-playwright.log').write_text(console, encoding='utf-8')
            print(console, flush=True)
            result = completed.returncode
            evidence['playwrightExitCode'] = result
    except KeyboardInterrupt:
        result = 0 if args.serve else 130
    except Exception as error:
        # Omit secret-bearing subprocess/environment details.
        print('FAIL: ' + type(error).__name__ + '; inspect retained local logs', flush=True)
        evidence['failureType'] = type(error).__name__
    finally:
        if preview is not None and preview.poll() is None:
            preview.terminate()
            try:
                preview.wait(timeout=10)
            except subprocess.TimeoutExpired:
                preview.kill()
                preview.wait(timeout=5)
        if preview_log:
            preview_log.close()
        for service in list(acceptance.processes):
            acceptance.stop(service)
        if acceptance.proxy:
            acceptance.proxy.close()
        for log in acceptance.logs:
            log.close()
        evidence['exitCode'] = result
        evidence['ownedProcessesStopped'] = True
        (acceptance.run / 'frontend-evidence.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        print('Evidence: ' + str(acceptance.run / 'frontend-evidence.json'), flush=True)
    return result


if __name__ == '__main__':
    raise SystemExit(main())
