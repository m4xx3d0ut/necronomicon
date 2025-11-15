#!/usr/bin/env python3
"""Quick connectivity probe for external HTTPS endpoints.

Run without arguments to test https://api.openai.com/v1/responses.
Use --url/--timeout to customize targets.
"""

from __future__ import annotations

import argparse
import socket
import ssl
import sys
import textwrap
import time
from typing import List, Tuple
from urllib.parse import urlparse


def resolve_host(host: str) -> List[Tuple[str, int, int, str]]:
    try:
        infos = socket.getaddrinfo(host, None)
        return [(info[4][0], info[0], info[1], info[3]) for info in infos]
    except socket.gaierror as exc:  # pragma: no cover
        raise RuntimeError(f"DNS lookup failed for {host}: {exc}") from exc


def tcp_connect(host: str, port: int, timeout: float) -> socket.socket:
    try:
        return socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:  # pragma: no cover
        raise RuntimeError(f"TCP connect to {host}:{port} failed: {exc}") from exc


def tls_handshake(sock: socket.socket, host: str, timeout: float) -> ssl.SSLSocket:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    sock.settimeout(timeout)
    try:
        return context.wrap_socket(sock, server_hostname=host)
    except ssl.SSLError as exc:  # pragma: no cover
        raise RuntimeError(f"TLS handshake with {host} failed: {exc}") from exc


def http_probe(conn: ssl.SSLSocket, host: str, path: str, timeout: float) -> str:
    request = (
        textwrap.dedent(
            f"""
        HEAD {path or '/'} HTTP/1.1\r
        Host: {host}\r
        User-Agent: network-check/0.1\r
        Connection: close\r
        \r
        """
        )
        .strip("\n")
        .encode("ascii")
        + b"\r\n"
    )
    conn.settimeout(timeout)
    conn.sendall(request)
    data = conn.recv(4096).decode("latin-1", "replace")
    if not data:
        raise RuntimeError("Received empty response body")
    first_line = data.splitlines()[0]
    return first_line


def check_url(url: str, timeout: float) -> int:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise SystemExit("error: only https:// URLs are supported")
    host = parsed.hostname or ""
    port = parsed.port or 443
    path = parsed.path or "/"

    print(f"[ ] Resolving {host} …", flush=True)
    infos = resolve_host(host)
    print("[✓] DNS", ", ".join(addr for addr, *_ in infos))

    print(f"[ ] Connecting to {host}:{port} …", flush=True)
    start = time.perf_counter()
    sock = tcp_connect(host, port, timeout)
    tcp_ms = (time.perf_counter() - start) * 1000
    print(f"[✓] TCP connected in {tcp_ms:.1f} ms")

    print("[ ] Negotiating TLS …", flush=True)
    start = time.perf_counter()
    tls_sock = tls_handshake(sock, host, timeout)
    tls_ms = (time.perf_counter() - start) * 1000
    cipher = tls_sock.cipher()
    cipher_name = cipher[0] if cipher else "n/a"
    print(f"[✓] TLS established in {tls_ms:.1f} ms (cipher={cipher_name})")

    print(f"[ ] Sending HEAD {path} …", flush=True)
    first_line = http_probe(tls_sock, host, path, timeout)
    print(f"[✓] HTTP response: {first_line}")
    tls_sock.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe outbound HTTPS connectivity for this project.",
    )
    parser.add_argument(
        "--url",
        default="https://api.openai.com/v1/responses",
        help="Target URL to test (default: %(default)s)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Per-operation timeout in seconds (default: %(default)s)",
    )
    args = parser.parse_args()

    try:
        return check_url(args.url, args.timeout)
    except Exception as exc:
        print(f"[✗] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
