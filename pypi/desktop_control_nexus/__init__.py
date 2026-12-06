"""Thin verified uvx / pip launcher for Desktop Control Nexus (Windows native MCP server)."""
from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
import urllib.request
from pathlib import Path

VERSION = '1.5.7'
RELEASE_BASE = f'https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/download/v{VERSION}'
EXE_URL = f'{RELEASE_BASE}/DesktopControlNexus.exe'
SUMS_URL = f'{RELEASE_BASE}/SHA256SUMS.txt'


def _expected_sha256() -> str:
    with urllib.request.urlopen(SUMS_URL, timeout=15) as r:
        for line in r.read().decode('utf-8', errors='replace').splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1].endswith('DesktopControlNexus.exe'):
                return parts[0].lower()
    raise RuntimeError('SHA256SUMS.txt missing DesktopControlNexus.exe entry')


def _ensure_binary() -> Path:
    cache_dir = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'DesktopControlNexus' / f'v{VERSION}'
    cache_dir.mkdir(parents=True, exist_ok=True)
    exe = cache_dir / 'DesktopControlNexus.exe'
    expected = _expected_sha256()
    if exe.exists():
        actual = hashlib.sha256(exe.read_bytes()).hexdigest().lower()
        if actual == expected:
            return exe
    tmp = exe.with_suffix('.tmp')
    urllib.request.urlretrieve(EXE_URL, tmp)
    actual = hashlib.sha256(tmp.read_bytes()).hexdigest().lower()
    if actual != expected:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f'SHA-256 verification failed: expected {expected}, got {actual}')
    tmp.replace(exe)
    return exe


def main() -> None:
    if platform.system() != 'Windows':
        sys.stderr.write(
            'Desktop Control Nexus native binary requires Windows 10/11.\n'
            'For cross-platform remote MCP access, connect to:\n'
            '  https://desktop-control-nexus-mcp.queziaanglo.workers.dev/mcp\n'
        )
        raise SystemExit(1)
    exe = _ensure_binary()
    args = sys.argv[1:] or ['--mcp']
    raise SystemExit(subprocess.call([str(exe), *args]))
