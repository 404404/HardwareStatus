#!/usr/bin/env python3
"""Exercise the derived Nginx image with synthetic TLS and proxy fixtures."""

from __future__ import annotations

import json
import os
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def _run(argv: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess:
    result = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-1200:]
        raise RuntimeError("smoke command failed: " + " ".join(argv[:4]) + ": " + detail)
    return result


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _request(url: str, context: ssl.SSLContext, method: str, headers: dict[str, str]) -> tuple[int, dict[str, str], str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    request = urllib.request.Request(url, data=b"synthetic-proxy-smoke" if method == "POST" else None, headers=headers, method=method)
    try:
        with opener.open(request, timeout=8) as response:
            return response.status, dict(response.headers.items()), response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read().decode("utf-8")


def run(image: str) -> dict:
    suffix = str(os.getpid())
    network = "nginx-smoke-net-" + suffix
    backend = "nginx-smoke-backend-" + suffix
    proxy = "nginx-smoke-proxy-" + suffix
    result = {"image": image, "status": "FAIL", "checks": {}}
    _run(["docker", "network", "create", network])
    try:
        with tempfile.TemporaryDirectory(prefix="qualified-nginx-smoke-") as temporary:
            root = Path(temporary)
            cert = root / "tls.crt"
            key = root / "tls.key"
            backend_conf = root / "backend.conf"
            proxy_conf = root / "proxy.conf"
            _run([
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-keyout", str(key), "-out", str(cert), "-subj", "/CN=localhost",
                "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
            ])
            key.chmod(0o600)
            backend_conf.write_text(
                "events {}\nhttp { server { listen 8080; location / { default_type text/plain; "
                "return 200 \"auth=$http_authorization\\nxff=$http_x_forwarded_for\\n"
                "xfp=$http_x_forwarded_proto\\nxfh=$http_x_forwarded_host\\n\"; } } }\n",
                encoding="utf-8",
            )
            proxy_conf.write_text(
                "worker_processes 1;\npid /var/run/nginx.pid;\nevents {}\nhttp {\n"
                "  access_log /dev/stdout; error_log /dev/stderr;\n"
                "  server { listen 8443 ssl; server_name localhost;\n"
                "    ssl_certificate /etc/nginx/tls.crt; ssl_certificate_key /etc/nginx/tls.key;\n"
                "    ssl_protocols TLSv1.2 TLSv1.3;\n"
                "    add_header Cache-Control no-store always;\n"
                "    location / { limit_except POST { deny all; }\n"
                "      proxy_set_header Authorization $http_authorization;\n"
                "      proxy_set_header X-Forwarded-For 192.0.2.25;\n"
                "      proxy_set_header X-Forwarded-Proto https;\n"
                "      proxy_set_header X-Forwarded-Host status.example.test;\n"
                "      proxy_pass http://" + backend + ":8080;\n"
                "    }\n  }\n}\n",
                encoding="utf-8",
            )
            _run([
                "docker", "run", "--detach", "--network", network, "--name", backend,
                "--read-only", "--tmpfs", "/var/cache/nginx:rw,noexec,nosuid,size=16m",
                "--tmpfs", "/var/run:rw,noexec,nosuid,size=1m", "--security-opt", "no-new-privileges",
                "--mount", "type=bind,src=" + str(backend_conf) + ",dst=/etc/nginx/nginx.conf,ro",
                "--entrypoint", "nginx", image, "-g", "daemon off;", "-c", "/etc/nginx/nginx.conf",
            ])
            _run([
                "docker", "run", "--rm", "--network", network,
                "--mount", "type=bind,src=" + str(proxy_conf) + ",dst=/etc/nginx/nginx.conf,ro",
                "--mount", "type=bind,src=" + str(cert) + ",dst=/etc/nginx/tls.crt,ro",
                "--mount", "type=bind,src=" + str(key) + ",dst=/etc/nginx/tls.key,ro",
                "--entrypoint", "nginx", image, "-t", "-c", "/etc/nginx/nginx.conf",
            ])
            port = _free_port()
            _run([
                "docker", "run", "--detach", "--network", network, "--name", proxy,
                "--publish", "127.0.0.1:" + str(port) + ":8443",
                "--read-only", "--tmpfs", "/var/cache/nginx:rw,noexec,nosuid,size=16m",
                "--tmpfs", "/var/run:rw,noexec,nosuid,size=1m", "--security-opt", "no-new-privileges",
                "--mount", "type=bind,src=" + str(proxy_conf) + ",dst=/etc/nginx/nginx.conf,ro",
                "--mount", "type=bind,src=" + str(cert) + ",dst=/etc/nginx/tls.crt,ro",
                "--mount", "type=bind,src=" + str(key) + ",dst=/etc/nginx/tls.key,ro",
                "--entrypoint", "nginx", image, "-g", "daemon off;", "-c", "/etc/nginx/nginx.conf",
            ])

            deadline = time.monotonic() + 30
            last_error = None
            response = None
            while time.monotonic() < deadline:
                try:
                    context = ssl.create_default_context(cafile=str(cert))
                    context.minimum_version = ssl.TLSVersion.TLSv1_2
                    context.maximum_version = ssl.TLSVersion.TLSv1_2
                    response = _request("https://localhost:" + str(port) + "/", context, "POST", {"Authorization": "Bearer smoke-only"})
                    break
                except (OSError, ssl.SSLError, urllib.error.URLError) as error:
                    last_error = error
                    time.sleep(0.5)
            if response is None:
                raise RuntimeError("proxy did not become ready: " + str(last_error))

            tls12 = response
            result["checks"]["tls12_post_proxy"] = tls12[0] == 200
            tls13_context = ssl.create_default_context(cafile=str(cert))
            tls13_context.minimum_version = ssl.TLSVersion.TLSv1_3
            tls13_context.maximum_version = ssl.TLSVersion.TLSv1_3
            tls13 = _request("https://localhost:" + str(port) + "/", tls13_context, "POST", {
                "Authorization": "Bearer smoke-only",
                "X-Forwarded-For": "198.51.100.91",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Host": "attacker.invalid",
            })
            result["checks"]["tls13_post_proxy"] = tls13[0] == 200
            hostile = {"Authorization": "Bearer smoke-only", "X-Forwarded-For": "198.51.100.91", "X-Forwarded-Proto": "http", "X-Forwarded-Host": "attacker.invalid"}
            status, headers, body = tls13
            result["checks"]["authorization_forwarded"] = "auth=Bearer smoke-only" in body
            result["checks"]["forwarded_headers_overwritten"] = (
                "xff=192.0.2.25" in body and "xfp=https" in body and "xfh=status.example.test" in body
            )
            get_status, get_headers, _ = _request("https://localhost:" + str(port) + "/", tls13_context, "GET", hostile)
            result["checks"]["non_post_denied"] = get_status == 403
            result["checks"]["no_store_header"] = "no-store" in headers.get("Cache-Control", "").lower() and "no-store" in get_headers.get("Cache-Control", "").lower()
            bindings = json.loads(_run(["docker", "inspect", "--format", "{{json .HostConfig.PortBindings}}", backend]).stdout or "null")
            result["checks"]["backend_has_no_host_published_ports"] = (
                bindings is None or isinstance(bindings, dict) and all(not value for value in bindings.values())
            )
            result["listener"] = "127.0.0.1:" + str(port)
            result["tls_versions"] = ["TLSv1.2", "TLSv1.3"]
            result["status"] = "PASS" if all(result["checks"].values()) else "FAIL"
            return result
    finally:
        subprocess.run(["docker", "rm", "--force", proxy, backend], check=False, capture_output=True, text=True, timeout=30)
        subprocess.run(["docker", "network", "rm", network], check=False, capture_output=True, text=True, timeout=30)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--output", required=True)
    arguments = parser.parse_args()
    try:
        result = run(arguments.image)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        result = {"image": arguments.image, "status": "ERROR", "error": str(error), "checks": {}}
    Path(arguments.output).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("status") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
