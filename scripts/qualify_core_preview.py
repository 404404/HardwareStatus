#!/usr/bin/env python3
"""Exercise a loopback-only preview with synthetic data and disposable state."""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', type=Path, required=True)
    parser.add_argument('--browser', action='store_true')
    parser.add_argument('--artifacts', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='hardwarestatus-preview-') as temporary:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        process = subprocess.Popen([
            'python3', str(ROOT / 'preview/design-lab/serve.py'),
            '--web-dir', str(ROOT / 'web'), '--fixture', str(ROOT / 'preview/design-lab/synthetic-global.json'),
            '--state-dir', temporary, '--backend', str(args.backend.resolve()), '--bind', '127.0.0.1', '--port', str(port),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def request(path, method='GET', data=None, headers=None):
            req = urllib.request.Request(url + path, data=data, headers=headers or {}, method=method)
            with opener.open(req, timeout=5) as response:
                return response.read()

        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError('preview startup failed')
                try:
                    request('/lab-health')
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('preview startup timed out')
            stats = json.loads(request('/json/stats.json'))
            assert stats['topology']['version'] == 1 and len(stats['servers']) >= 2
            print('PASS synthetic topology')
            image = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII=')
            request('/api/background', 'PUT', image, {'Content-Type':'image/png'})
            assert request('/json/background') == image
            request('/api/background', 'DELETE')
            print('PASS isolated shared background')
            if args.browser:
                env = dict(os.environ, CORE_PREVIEW_URL=url)
                if args.artifacts:
                    env['CORE_PREVIEW_ARTIFACT_DIR'] = str(args.artifacts.resolve())
                result = subprocess.run(['node', str(ROOT / 'scripts/browser_core_preview.mjs')], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
                if result.returncode:
                    for stage in ('cards', 'switch', 'topology', 'drawer'):
                        if ('FAIL browser ' + stage).encode() in result.stdout:
                            print('FAIL browser ' + stage)
                    raise RuntimeError('browser qualification failed')
                print('PASS isolated browser')
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        raise SystemExit('FAIL isolated preview qualification') from None
