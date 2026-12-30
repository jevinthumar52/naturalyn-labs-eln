"""Networking utilities: local Wi-Fi IP discovery and host-local detection."""

from __future__ import annotations

import ipaddress
import os
import socket
import subprocess
import sys
from pathlib import Path

from fastapi import Request


def get_lan_ipv4() -> str:
    """Best-effort detection of the host PC's active LAN/Wi-Fi IPv4 address."""
    # UDP socket trick never actually sends packets on the wire
    for target in ("192.168.1.1", "10.0.0.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.2)
                s.connect((target, 80))
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                    return ip
        except OSError:
            continue

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass

    return "127.0.0.1"


def get_all_lan_urls(port: int) -> list[str]:
    """Return candidate local network URLs for client laptops."""
    primary = get_lan_ipv4()
    urls: list[str] = []
    if primary != "127.0.0.1":
        urls.append(f"http://{primary}:{port}")
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                url = f"http://{ip}:{port}"
                if url not in urls:
                    urls.append(url)
    except OSError:
        pass
    if not urls:
        urls.append(f"http://127.0.0.1:{port}")
    return urls


def is_local_request(request: Request) -> bool:
    """Return True if the HTTP request originates from the host PC itself."""
    client_host = request.client.host if request.client else ""
    if not client_host:
        return False
    if client_host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return True
    try:
        ip = ipaddress.ip_address(client_host)
        if ip.is_loopback:
            return True
        if str(ip) == get_lan_ipv4():
            return True
    except ValueError:
        pass
    return False


def open_in_default_app(path: Path) -> None:
    """Open a file with the OS default application (e.g., ChemDraw, PDF viewer)."""
    resolved = path.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"File not found: {resolved}")
    if sys.platform.startswith("win"):
        os.startfile(str(resolved))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved)])
