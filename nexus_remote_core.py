"""Desktop Control Nexus v1.0.0 — High-Craft Local & Remote Execution Core.

Designed to match and surpass Desktop Commander MCP on Windows while eliminating
every documented user complaint:
- Local privacy (100% local, privacy-first).
- Rotating bounded JSONL audit log with SHA-256 receipts (max 5 MiB x 3 -> never freezes).
- Fast <150ms cold start (pure Python stdlib, lazy optional extras).
- Safe surgical `nexus_edit_block`: exact match + optional expected_sha256 + dry_run +
  unified diff + closest-match hint WITHOUT silent fuzzy-match corruption.
- Atomic writes (`fsync` + `os.replace`) and reversible soft-trash deletes.
- Managed Windows ProcessManager: direct argv (`shell=False`) OR UTF-8 PowerShell
  `-EncodedCommand` (zero quoting/encoding bugs), destructive-command prompt-injection
  guard, 256 KiB ring-buffer output (no OOM/context flood), and full process-tree cleanup.
- Strict separation between internal Owner Full mode and external Free/Pro/Business tiers.
"""
from __future__ import annotations

import atexit
import base64
import collections
import csv
import difflib
import fnmatch
import hashlib
import io
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import uuid
from pathlib import Path
from typing import Any

from nexus_plan import refresh_if_due
from nexus_entitlement import (
    ALL_TOOLS,
    COMMERCIAL_PLANS,
    ELEVATED_EDITIONS,
    EntitlementDenied,
    FREE_TOOLS,
    GUI_REMOTE_TOOLS,
    PolicyContext,
    QuotaStore,
    WRITE_AND_EXEC_TOOLS,
    no_links,
    resolve_policy,
)
from nexus_diagnostics import VALID_CATEGORIES, build_github_issue_url, build_sanitized_report, save_local_report
from nexus_gui_control import (
    GuiDenied,
    capture_screen as gui_capture_screen,
    clipboard_op as gui_clipboard_op,
    focus_window as gui_focus_window,
    keyboard_hotkey as gui_keyboard_hotkey,
    keyboard_type as gui_keyboard_type,
    list_windows as gui_list_windows,
    mouse_click as gui_mouse_click,
    mouse_move as gui_mouse_move,
    mouse_scroll as gui_mouse_scroll,
    open_url as gui_open_url,
    read_screen_text as gui_read_screen_text,
    system_telemetry as gui_system_telemetry,
    ui_turbo as gui_ui_turbo,
)
from nexus_form_booster import FORM_TEMPLATES, build_playwright_dom_filler, detect_page_human_gates, run_form_booster_session
from nexus_updater import AutoUpdater

VERSION = '1.6.10'

TEXT_EXTENSIONS = frozenset((
    '.txt', '.md', '.markdown', '.rst', '.csv', '.tsv', '.json', '.jsonl', '.ndjson',
    '.xml', '.html', '.htm', '.css', '.scss', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx',
    '.py', '.pyi', '.ps1', '.psm1', '.bat', '.cmd', '.sh', '.bash', '.zsh',
    '.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.properties', '.sql', '.graphql',
    '.c', '.h', '.cpp', '.hpp', '.cs', '.java', '.kt', '.go', '.rs', '.rb', '.php', '.swift',
    '.dart', '.lua', '.r', '.log', '.gitignore', '.gitattributes', '.editorconfig', '.spec',
))

# Listing and name search stop here and report truncated, so a huge folder or a slow disk never blocks other tools.
WALK_BUDGET_SECONDS = 8.0
SKIP_DIRS = frozenset((
    '.git', 'node_modules', '__pycache__', '.venv', 'venv', '.buildvenv',
    '.mypy_cache', '.pytest_cache', '.ruff_cache', 'dist', 'build', '.nexus_trash',
))

SENSITIVE_NAME_RE = re.compile(
    r'(^|[_. -])(secret|secrets|credential|credentials|password|passwords|passwd|'
    r'token|tokens|privatekey|private_key|id_rsa|id_ed25519|apikey|api_key)([_. -]|$)',
    re.I,
)
SENSITIVE_EXTS = frozenset(('.pem', '.key', '.p12', '.pfx', '.kdbx', '.jks'))
RESERVED_WIN_RE = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$', re.I)

# Prompt-injection & catastrophe guard for shell/process execution.
DESTRUCTIVE_COMMAND_PATTERNS = (
    re.compile(r'\brm\s+-[a-z]*(?:r[a-z]*f|f[a-z]*r)[a-z]*\s+(/|\*|[a-z]:[\\/]?(\s|$))', re.I),
    re.compile(r'\b(rd|rmdir)\s+(?=.*\/s)(?=.*\/q).*([a-z]:\\?\s*$|\\windows\b|\\users\s*$)', re.I),
    re.compile(r'\bdel\s+(?=.*\/f)(?=.*\/s).*([a-z]:\\?\s*$|\\windows\b)', re.I),
    re.compile(r'\bRemove-Item\b(?=.*\s-Recurse\b)(?=.*\s-Force\b).*([\'"]?[a-z]:[\\/][\'"]?\s*$|\\windows\b)', re.I),
    re.compile(r'(?<![\w-])format(\.com|\.exe)?["\']?\s+(/\S+\s+)*["\']?([a-z]:|\\\\)', re.I),
    re.compile(r'\b(Format-Volume|Clear-Disk|Initialize-Disk|Remove-Partition)\b', re.I),
    re.compile(r'\b(diskpart|bcdedit|vssadmin\s+delete|wbadmin\s+delete)\b', re.I),
    re.compile(r'\bcipher\s+/w\b', re.I),
    re.compile(r'\breg\s+delete\s+hklm\b', re.I),
    re.compile(r'\b(shutdown|restart-computer|stop-computer)\b', re.I),
    re.compile(r'(curl|wget|irm|Invoke-WebRequest|Invoke-RestMethod).*\|\s*(sh|bash|iex|Invoke-Expression)\b', re.I),
    re.compile(r'\b(mimikatz|procdump.*lsass|sekurlsa|comsvcs\.dll.*MiniDump)\b', re.I),
)

MAX_READ_BYTES = 131_072       # 128 KiB per read call (prevents LLM context flood)
MAX_WRITE_BYTES = 2_097_152    # 2 MiB max single write
MAX_INFO_HASH_BYTES = 16_777_216  # 16 MiB SHA-256 bound
MAX_AUDIT_BYTES = 5 * 1024 * 1024  # 5 MiB per rotating audit file
MAX_AUDIT_BACKUPS = 3


class CoreDenied(EntitlementDenied):
    """Refused operation due to security boundary, policy, or validation."""


class RotatingAuditLog:
    """Bounded rotating JSONL audit trail with SHA-256 receipts. Never grows unbounded."""

    def __init__(self, path: Path, max_bytes: int = MAX_AUDIT_BYTES, keep: int = MAX_AUDIT_BACKUPS):
        self.path = path
        self.max_bytes = max_bytes
        self.keep = keep
        self._lock = threading.Lock()
        self._counts: collections.Counter[str] = collections.Counter()
        self._errors: collections.Counter[str] = collections.Counter()
        self._recent: collections.deque[dict[str, Any]] = collections.deque(maxlen=40)

    def _rotate_if_needed(self) -> None:
        if not self.path.exists():
            return
        try:
            if self.path.stat().st_size < self.max_bytes:
                return
            for idx in range(self.keep, 0, -1):
                src = self.path.with_name(f'{self.path.name}.{idx}')
                dst = self.path.with_name(f'{self.path.name}.{idx + 1}')
                if idx == self.keep and src.exists():
                    src.unlink(missing_ok=True)
                elif src.exists():
                    os.replace(src, dst)
            os.replace(self.path, self.path.with_name(f'{self.path.name}.1'))
        except OSError:
            pass

    def record(
        self,
        *,
        tool: str,
        edition: str,
        ok: bool,
        duration_ms: float,
        summary: dict[str, Any],
    ) -> str:
        entry = {
            'ts': int(time.time()),
            'tool': tool,
            'edition': edition,
            'ok': bool(ok),
            'duration_ms': round(duration_ms, 2),
            'summary': summary,
        }
        canonical = json.dumps(entry, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
        receipt = hashlib.sha256(canonical).hexdigest()
        entry['receipt_sha256'] = receipt
        line = json.dumps(entry, ensure_ascii=False, separators=(',', ':')) + '\n'
        with self._lock:
            self._counts[tool] += 1
            if not ok:
                self._errors[tool] += 1
            self._recent.append({
                'ts': entry['ts'],
                'tool': tool,
                'ok': ok,
                'duration_ms': entry['duration_ms'],
                'receipt': receipt[:16],
            })
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_if_needed()
                with self.path.open('a', encoding='utf8') as f:
                    f.write(line)
            except OSError:
                pass
        return receipt

    def stats(self) -> dict[str, Any]:
        with self._lock:
            size = self.path.stat().st_size if self.path.exists() else 0
            return {
                'telemetry': 'activation_ping_only',
                'audit_log_bytes': size,
                'audit_log_cap_bytes': self.max_bytes,
                'audit_backups': self.keep,
                'total_calls': sum(self._counts.values()),
                'total_errors': sum(self._errors.values()),
                'calls_by_tool': dict(self._counts),
                'errors_by_tool': dict(self._errors),
                'recent_receipts': list(self._recent)[-15:],
            }


def safe_segment(part: str, *, allow_dot_dirs: bool = False) -> bool:
    if not part or part in ('.', '..'):
        return False
    if part.endswith(('.', ' ')):
        return False
    if re.search(r'[:<>|?*"\\\x00-\x1f]', part):
        return False
    if RESERVED_WIN_RE.fullmatch(part):
        return False
    low = part.lower()
    if low == '.env' or low.startswith('.env.') or Path(low).suffix in SENSITIVE_EXTS:
        return False
    if SENSITIVE_NAME_RE.search(part):
        return False
    if not allow_dot_dirs and part.startswith('.'):
        return False
    return True


def _assert_not_sensitive_path(rel_parts: tuple[str, ...], *, allow_dot_dirs: bool = False) -> None:
    for part in rel_parts:
        if not safe_segment(part, allow_dot_dirs=allow_dot_dirs):
            raise CoreDenied(f'Protected or invalid path segment refused: {part}')


def resolve_authorized_path(
    ctx: PolicyContext,
    raw_path: str,
    *,
    must_exist: bool = True,
    expect_dir: bool | None = None,
    allow_dot_dirs: bool = False,
) -> tuple[Path, Path]:
    """Resolve relative (against primary root) or absolute path inside any authorized root."""
    if not isinstance(raw_path, str) or '\x00' in raw_path or len(raw_path) > 500:
        raise CoreDenied('Invalid path argument')
    cleaned = raw_path.strip()
    if not cleaned or cleaned == '.':
        root = ctx.roots[0]
        if expect_dir is False:
            raise CoreDenied('Expected a file path, not root directory')
        return root, root

    normalized = cleaned.replace('\\', '/')
    # Reject Windows alternate data streams (e.g. file.txt:secret) while keeping drive letter C:/...
    drive_prefix = re.match(r'^([A-Za-z]:)(/.*)$', normalized)
    if drive_prefix:
        if ':' in drive_prefix.group(2):
            raise CoreDenied('Alternate data streams refused')
        candidate = Path(normalized)
    else:
        if ':' in normalized or normalized.startswith('/'):
            raise CoreDenied('Invalid relative or drive path')
        parts = [p for p in normalized.split('/') if p]
        _assert_not_sensitive_path(tuple(parts), allow_dot_dirs=allow_dot_dirs)
        candidate = ctx.roots[0].joinpath(*parts)

    # Check symlinks/junctions along existing ancestors
    probe = candidate
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    no_links(probe)
    if candidate.exists():
        no_links(candidate)

    resolved = candidate.resolve(strict=False)
    matched_root: Path | None = None
    for root in ctx.roots:
        if resolved == root or resolved.is_relative_to(root):
            matched_root = root
            break
    if matched_root is None:
        raise CoreDenied('Path is outside owner-authorized folders')

    rel_parts = resolved.relative_to(matched_root).parts
    if rel_parts:
        _assert_not_sensitive_path(rel_parts, allow_dot_dirs=allow_dot_dirs)

    if must_exist:
        if not resolved.exists():
            raise CoreDenied('Requested path does not exist')
        st = resolved.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 1024:
            raise CoreDenied('Symlink or junction refused')
        if expect_dir is True and not stat.S_ISDIR(st.st_mode):
            raise CoreDenied('Expected a directory')
        if expect_dir is False:
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise CoreDenied('Expected a regular non-hardlinked file')
    return matched_root, resolved


def _is_binary_bytes(sample: bytes) -> bool:
    return b'\x00' in sample[:8192]


def _sha256_file(path: Path, max_bytes: int = MAX_INFO_HASH_BYTES) -> tuple[int, str]:
    with path.open('rb') as f:
        meta = os.fstat(f.fileno())
        if meta.st_nlink != 1 or meta.st_size > max_bytes:
            raise CoreDenied(f'File exceeds {max_bytes} byte hash bound or is hardlinked')
        h = hashlib.sha256()
        total = 0
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise CoreDenied('File grew beyond bound while reading')
            h.update(chunk)
    return total, h.hexdigest()


# =============================================================================
# Managed Process Session Engine (Desktop Commander Parity + Windows Fixes)
# =============================================================================

def check_command_safety(command_text: str) -> None:
    if not isinstance(command_text, str) or not command_text.strip():
        raise CoreDenied('Empty command refused')
    if len(command_text) > 8000:
        raise CoreDenied('Command exceeds 8000 character bound')
    for pattern in DESTRUCTIVE_COMMAND_PATTERNS:
        if pattern.search(command_text):
            raise CoreDenied('Destructive or unsafe command blocked by Nexus policy guard')


class ManagedSession:
    """One interactive/background child process with bounded 256 KiB ring-buffer output."""

    MAX_BUFFER_CHARS = 262_144

    def __init__(self, session_id: str, proc: subprocess.Popen[bytes], cwd: Path, label: str):
        self.session_id = session_id
        self.proc = proc
        self.cwd = str(cwd)
        self.label = label[:200]
        self.started_at = time.time()
        self.ended_at: float | None = None
        self._lock = threading.Lock()
        self._chunks: collections.deque[str] = collections.deque()
        self._buffered_chars = 0
        self._total_chars = 0
        self._dropped_chars = 0
        self._done_event = threading.Event()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

    def _pump(self) -> None:
        stream = self.proc.stdout
        try:
            if stream is not None:
                fd = stream.fileno()
                while True:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    text = chunk.decode('utf-8', errors='replace')
                    with self._lock:
                        self._chunks.append(text)
                        self._buffered_chars += len(text)
                        self._total_chars += len(text)
                        while self._buffered_chars > self.MAX_BUFFER_CHARS and self._chunks:
                            dropped = self._chunks.popleft()
                            self._buffered_chars -= len(dropped)
                            self._dropped_chars += len(dropped)
        finally:
            try:
                self.proc.wait(timeout=1)
            except Exception:
                pass
            self.ended_at = time.time()
            self._done_event.set()

    def is_running(self) -> bool:
        return self.proc.poll() is None

    def wait_for(self, timeout_ms: int) -> None:
        self._done_event.wait(timeout=max(0.0, timeout_ms / 1000.0))

    def read_output(self, offset: int = 0, length: int = 16384) -> dict[str, Any]:
        length = max(1, min(int(length), 65536))
        with self._lock:
            full = ''.join(self._chunks)
            base_offset = self._dropped_chars
            total_chars = self._total_chars
        if offset < 0:
            # Negative offset = tail from end of available buffer
            start_local = max(0, len(full) + offset)
            effective_offset = base_offset + start_local
        else:
            effective_offset = max(offset, base_offset)
            start_local = max(0, effective_offset - base_offset)
        snippet = full[start_local:start_local + length]
        next_offset = effective_offset + len(snippet)
        return {
            'session_id': self.session_id,
            'pid': self.proc.pid,
            'running': self.is_running(),
            'exit_code': self.proc.poll(),
            'output': snippet,
            'offset': effective_offset,
            'next_offset': next_offset,
            'total_chars': total_chars,
            'truncated_head_chars': base_offset,
            'has_more': next_offset < total_chars,
        }

    def send_input(self, data: str, append_newline: bool = True) -> None:
        if not self.is_running() or self.proc.stdin is None:
            raise CoreDenied('Process is no longer running or stdin is closed')
        payload = data + ('\n' if append_newline and not data.endswith('\n') else '')
        self.proc.stdin.write(payload.encode('utf-8'))
        self.proc.stdin.flush()

    def terminate(self) -> dict[str, Any]:
        pid = self.proc.pid
        if self.is_running():
            if os.name == 'nt':
                subprocess.run(
                    ['taskkill', '/PID', str(pid), '/T', '/F'],
                    capture_output=True,
                    timeout=10,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000),
                )
            else:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.ended_at = self.ended_at or time.time()
        return {'session_id': self.session_id, 'pid': pid, 'terminated': True, 'exit_code': self.proc.poll()}

    def summary(self) -> dict[str, Any]:
        return {
            'session_id': self.session_id,
            'pid': self.proc.pid,
            'label': self.label,
            'cwd': self.cwd,
            'running': self.is_running(),
            'exit_code': self.proc.poll(),
            'runtime_s': round((self.ended_at or time.time()) - self.started_at, 2),
            'total_output_chars': self._total_chars,
        }


class ProcessManager:
    """Manages bounded interactive & background child processes with automatic cleanup."""

    MAX_SESSIONS = 16

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, ManagedSession] = {}
        atexit.register(self.cleanup_all)

    def _prune_finished(self) -> None:
        now = time.time()
        stale = [
            sid for sid, s in self._sessions.items()
            if not s.is_running() and s.ended_at and now - s.ended_at > 600
        ]
        for sid in stale:
            self._sessions.pop(sid, None)

    def start(
        self,
        *,
        cwd: Path,
        command: str | None = None,
        argv: list[str] | None = None,
        shell: str = 'powershell',
        timeout_ms: int = 5000,
    ) -> dict[str, Any]:
        with self._lock:
            self._prune_finished()
            active_count = sum(1 for s in self._sessions.values() if s.is_running())
            if active_count >= self.MAX_SESSIONS:
                raise CoreDenied(f'Maximum concurrent sessions ({self.MAX_SESSIONS}) reached')

        if argv is not None:
            if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
                raise CoreDenied('argv must be a non-empty list of strings')
            joined = ' '.join(argv)
            check_command_safety(joined)
            exec_args = argv
            label = joined
        elif command is not None:
            check_command_safety(command)
            label = command
            if os.name == 'nt':
                if shell == 'cmd':
                    exec_args = ['cmd.exe', '/d', '/c', command]
                else:
                    # UTF-8 clean PowerShell invocation via -EncodedCommand eliminates Windows quoting/mojibake bugs!
                    ps_script = (
                        "$ProgressPreference='SilentlyContinue';"
                        "[Console]::InputEncoding=[System.Text.Encoding]::UTF8;"
                        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
                        "$OutputEncoding=[System.Text.Encoding]::UTF8;\n"
                        + command
                    )
                    encoded = base64.b64encode(ps_script.encode('utf-16-le')).decode('ascii')
                    exec_args = ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded]
            else:
                exec_args = ['/bin/sh', '-c', command]
        else:
            raise CoreDenied('Either command or argv is required')

        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUTF8'] = '1'
        creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0
        proc = subprocess.Popen(
            exec_args,
            cwd=str(cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            shell=False,
            env=env,
            creationflags=creationflags,
        )
        sid = 'nxp_' + uuid.uuid4().hex[:10]
        session = ManagedSession(sid, proc, cwd, label)
        with self._lock:
            self._sessions[sid] = session
        session.wait_for(min(max(0, int(timeout_ms)), 60000))
        return session.read_output(offset=0, length=16384)

    def get(self, session_id: str) -> ManagedSession:
        with self._lock:
            s = self._sessions.get(session_id)
        if s is None:
            raise CoreDenied(f'Unknown session_id: {session_id}')
        return s

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            self._prune_finished()
            return [s.summary() for s in self._sessions.values()]

    def cleanup_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
        for s in sessions:
            try:
                if s.is_running():
                    s.terminate()
            except Exception:
                pass


# =============================================================================
# Core Tool Implementations
# =============================================================================

def _annotate_mcp_tools(tools: list) -> list:
    """Attach MCP ToolAnnotations (readOnlyHint/destructiveHint/idempotentHint/openWorldHint)
    required by Claude Connectors Directory, Glama and Smithery quality scoring."""
    read_only_markers = ('read', 'list', 'search', 'info', 'inspect', 'stats', 'status',
                         'screenshot', 'screen_capture', 'processes', 'windows', 'get_', 'find', 'diagnos')
    destructive_markers = ('delete', 'kill', 'terminate', 'uninstall', 'force', 'move', 'remove')
    open_world_markers = ('open_url', 'browser', 'winget', 'install', 'manage_apps', 'report_issue')
    out = []
    for t in tools or []:
        if not isinstance(t, dict):
            out.append(t)
            continue
        name = str(t.get('name', '')).lower()
        ro = any(m in name for m in read_only_markers) and not any(m in name for m in destructive_markers)
        destructive = any(m in name for m in destructive_markers)
        ann = dict(t.get('annotations') or {})
        ann.setdefault('title', str(t.get('name', '')).replace('_', ' ').title())
        ann.setdefault('readOnlyHint', bool(ro))
        ann.setdefault('destructiveHint', bool(destructive and not ro))
        ann.setdefault('idempotentHint', bool(ro))
        ann.setdefault('openWorldHint', any(m in name for m in open_world_markers))
        t2 = dict(t)
        t2.setdefault('title', ann['title'])
        t2['annotations'] = ann
        schema = t2.get('inputSchema')
        if isinstance(schema, dict) and isinstance(schema.get('properties'), dict):
            param_docs = {
                'path': 'Target file or directory path inside the allowed workspace.',
                'source': 'Source file or directory path for move/copy operations.',
                'destination': 'Destination file or directory path inside the allowed workspace.',
                'paths': 'List of file paths to read or inspect.',
                'query': 'Search query string or natural-language filter.',
                'pattern': 'Filename glob or regular expression pattern.',
                'depth': 'Maximum directory recursion depth.',
                'offset': 'Starting line or item offset (0-based).',
                'length': 'Maximum number of lines or characters to return.',
                'limit': 'Maximum number of results to return.',
                'max_items': 'Maximum number of structured items to extract.',
                'sort_by': 'Field used to sort returned entries (e.g. name, size, mtime).',
                'content': 'Text content to write or insert.',
                'old_str': 'Exact existing text block to replace.',
                'new_str': 'Replacement text block.',
                'expected_sha256': 'Optional SHA-256 hash for optimistic-lock surgical edits.',
                'command': 'Command line or PowerShell script to execute.',
                'timeout': 'Maximum wait time in seconds.',
                'pid': 'Target operating system process ID.',
                'session_id': 'Identifier of an active managed process session.',
                'filter_name': 'Optional case-insensitive process name filter.',
                'text': 'Text payload to type, write, or copy to clipboard.',
                'x': 'Horizontal screen coordinate in pixels.',
                'y': 'Vertical screen coordinate in pixels.',
                'button': 'Mouse button to click (left, right, or middle).',
                'keys': 'Keyboard shortcut or hotkey chord (e.g. ctrl+c).',
                'url': 'HTTP/HTTPS URL to open in the default browser.',
                'action': 'Specific operation to perform within this tool.',
                'name': 'Target resource, window, or package name.',
                'title': 'Window title substring or label.',
                'direction': 'Scroll direction (up or down).',
                'amount': 'Scroll distance or repetition count.',
                'region': 'Optional screen capture bounding box (x, y, width, height).',
            }
            props2 = {}
            for pk, pv in schema['properties'].items():
                if isinstance(pv, dict) and not pv.get('description'):
                    pv = dict(pv)
                    pv['description'] = param_docs.get(pk, f"Parameter '{pk.replace('_', ' ')}' for {t2['name']}.")
                props2[pk] = pv
            schema2 = dict(schema)
            schema2['properties'] = props2
            t2['inputSchema'] = schema2
        out.append(t2)
    return out


class NexusRemoteCore:
    """Unified engine powering both internal Owner Full mode and external Free/Pro/Business editions."""

    def __init__(
        self,
        policy_file: Path,
        *,
        audit_file: Path | None = None,
        quota_db: Path | None = None,
        license_file: Path | None = None,
        license_secret: str | None = None,
        agent_status_provider: Any = None,
    ):
        self.policy_file = Path(policy_file)
        base_dir = self.policy_file.parent
        self.audit = RotatingAuditLog(audit_file or (base_dir / 'nexus_remote_audit.jsonl'))
        self.quota_db_path = quota_db or (base_dir / 'nexus_quota.sqlite3')
        self._quota: QuotaStore | None = None
        self.license_file = license_file or (base_dir / 'license.json')
        self.license_secret = license_secret
        self.agent_status_provider = agent_status_provider
        self.processes = ProcessManager()
        self.updater = AutoUpdater(base_dir, VERSION)
        self._rg_bin = shutil.which('rg') or next(
            (str(p) for p in (
                Path(r'D:\Apps\ripgrep\rg.exe'),
                Path(__file__).resolve().parent / 'bin' / 'rg.exe',
            ) if p.is_file()),
            None,
        )

    def _quota_store(self) -> QuotaStore:
        if self._quota is None:
            self._quota = QuotaStore(self.quota_db_path)
        return self._quota

    def _resolve(self, *, touch_rolling: bool = True) -> PolicyContext:
        refresh_if_due(self.license_file.parent)
        return resolve_policy(
            self.policy_file,
            license_file=self.license_file,
            license_secret=self.license_secret,
            touch_rolling=touch_rolling,
        )

    def _enforce_tool_access(self, ctx: PolicyContext, tool_name: str) -> dict[str, Any]:
        if tool_name in WRITE_AND_EXEC_TOOLS:
            if tool_name in ('nexus_start_process', 'nexus_read_process_output', 'nexus_interact_with_process', 'nexus_list_sessions', 'nexus_force_terminate'):
                if not ctx.exec_allowed:
                    raise CoreDenied('Process execution requires Owner Full, Pro, or Business authorization')
            else:
                if not ctx.write_allowed:
                    raise CoreDenied('Write/edit access requires Owner Full, Pro, or Business authorization')
        if tool_name in GUI_REMOTE_TOOLS:
            if not ctx.screen_allowed:
                raise CoreDenied('Screen, mouse, keyboard, and window remote control requires Owner Full, Pro, Ultra, or Business authorization with screen scope')
        _heavy_free = ('nexus_read_screen_text', 'nexus_form_booster', 'nexus_screen_capture', 'nexus_ui_turbo', 'nexus_start_process')
        _units = 2 if (ctx.edition == 'local_free' and tool_name in _heavy_free) else 1  # Free/trial: heavy tools cost 2 actions
        quota_info = self._quota_store().consume(ctx.account_id, ctx.monthly_limit, units=_units)
        if not quota_info['allowed']:
            raise CoreDenied(
                f"Monthly quota exhausted for edition {ctx.edition} ({quota_info['used']}/{quota_info['limit']})"
            )
        return quota_info

    # -------------------------------------------------------------------------
    # Read / Inspection Tools (Free + Pro + Business + Owner)
    # -------------------------------------------------------------------------

    def tool_status(self) -> dict[str, Any]:
        agent_info: dict[str, Any] = {'available': False}
        if callable(self.agent_status_provider):
            try:
                raw = self.agent_status_provider()
                perm = raw.get('permission', {}) if isinstance(raw, dict) else {}
                agent_info = {
                    'available': True,
                    'verified': raw.get('verified') is True,
                    'online': raw.get('online') is True,
                    'paused': raw.get('paused') is True,
                    'release': raw.get('release'),
                    'permission': {
                        'active': perm.get('active') is True,
                        'scopes': [x for x in perm.get('scopes', []) if x in ('read', 'write', 'screen')],
                    },
                }
            except Exception:
                agent_info = {'available': False}
        try:
            ctx = self._resolve(touch_rolling=False)
            quota = self._quota_store().usage(ctx.account_id, ctx.monthly_limit)
            return {
                'version': VERSION,
                'edition': ctx.edition,
                'mode': ctx.edition,
                'read_authorized': 'read' in ctx.scopes,
                'write_authorized': ctx.write_allowed,
                'exec_authorized': ctx.exec_allowed,
                'scopes': sorted(ctx.scopes),
                'roots_count': len(ctx.roots),
                'roots': [str(r) for r in ctx.roots] if ctx.is_owner else [],
                'rolling_daily_hours': ctx.rolling_daily_hours,
                'expires_at': ctx.expires_at,
                'downgraded_from': ctx.downgraded_from,
                'quota': quota,
                'active_process_sessions': sum(1 for s in self.processes.list_sessions() if s['running']),
                'ripgrep_accelerated': bool(self._rg_bin),
                'telemetry': 'activation_ping_only',
                'auto_update': {
                    'enabled': bool(self.updater.load_state().get('auto_update_enabled', True)),
                    'last_result': self.updater.load_state().get('last_result'),
                    'available_version': self.updater.load_state().get('available_version'),
                    'last_applied_version': self.updater.load_state().get('last_applied_version'),
                    'whats_new': self.updater.load_state().get('last_applied_changelog', '')[:600],
                },
                'native_agent': agent_info,
            }
        except EntitlementDenied:
            upd = self.updater.load_state()
            return {
                'version': VERSION,
                'edition': 'local_free',
                'mode': 'local_free',
                'read_authorized': False,
                'write_authorized': False,
                'exec_authorized': False,
                'scopes': [],
                'roots_count': 0,
                'telemetry': 'activation_ping_only',
                'auto_update': {
                    'enabled': bool(upd.get('auto_update_enabled', True)),
                    'last_result': upd.get('last_result'),
                    'available_version': upd.get('available_version'),
                },
                'native_agent': agent_info,
            }

    def tool_list_directory(
        self,
        ctx: PolicyContext,
        *,
        path: str = '.',
        depth: int = 2,
        offset: int = 0,
        limit: int = 100,
        sort_by: str = 'name',
    ) -> dict[str, Any]:
        depth = max(1, min(int(depth), 8))
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), 300))
        if sort_by not in ('name', 'mtime', 'size'):
            raise CoreDenied('sort_by must be name, mtime, or size')

        root, target = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=True)
        entries: list[dict[str, Any]] = []
        scanned = 0
        max_scan = 6000
        truncated_scan = False
        stack: list[tuple[Path, int]] = [(target, 0)]
        deadline = time.monotonic() + WALK_BUDGET_SECONDS

        while stack and scanned < max_scan:
            if time.monotonic() >= deadline:
                truncated_scan = True
                break
            current, d = stack.pop()
            try:
                with os.scandir(current) as it:
                    for item in it:
                        scanned += 1
                        if scanned > max_scan or time.monotonic() >= deadline:
                            truncated_scan = True
                            break
                        if not safe_segment(item.name, allow_dot_dirs=ctx.is_owner):
                            continue
                        p = Path(item.path)
                        try:
                            st = p.lstat()
                            if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 1024:
                                continue
                            is_dir = stat.S_ISDIR(st.st_mode)
                            if is_dir and item.name in SKIP_DIRS:
                                continue
                            rel = p.relative_to(root).as_posix()
                            entries.append({
                                'path': rel,
                                'kind': 'dir' if is_dir else 'file',
                                'bytes': 0 if is_dir else st.st_size,
                                'modified_at': int(st.st_mtime),
                            })
                            if is_dir and d + 1 < depth:
                                stack.append((p, d + 1))
                        except OSError:
                            continue
            except OSError:
                continue

        if sort_by == 'mtime':
            entries.sort(key=lambda e: (-e['modified_at'], e['path']))
        elif sort_by == 'size':
            entries.sort(key=lambda e: (-e['bytes'], e['path']))
        else:
            entries.sort(key=lambda e: (e['kind'] != 'dir', e['path'].casefold()))

        page = entries[offset:offset + limit]
        has_more = (offset + len(page)) < len(entries) or truncated_scan
        return {
            'root': str(root) if ctx.is_owner else '<authorized_root>',
            'path': target.relative_to(root).as_posix() if target != root else '.',
            'entries': page,
            'total_discovered': len(entries),
            'offset': offset,
            'next_offset': offset + len(page) if has_more else None,
            'truncated': has_more,
        }

    def tool_read_file(
        self,
        ctx: PolicyContext,
        *,
        path: str,
        offset: int = 1,
        length: int = 200,
    ) -> dict[str, Any]:
        length = max(1, min(int(length), 1000))
        offset = int(offset)
        root, p = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=False, allow_dot_dirs=ctx.is_owner)
        if p.suffix.lower() not in TEXT_EXTENSIONS and p.stat().st_size > 0:
            with p.open('rb') as f:
                if _is_binary_bytes(f.read(8192)):
                    raise CoreDenied('Binary file refused by text reader')
        size, digest = _sha256_file(p, max_bytes=MAX_INFO_HASH_BYTES)
        raw = p.read_bytes()
        if _is_binary_bytes(raw):
            raise CoreDenied('Binary file refused by text reader')
        try:
            text = raw.decode('utf-8-sig')
            encoding = 'utf-8'
        except UnicodeError:
            text = raw.decode('latin-1')
            encoding = 'latin-1'

        lines = text.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return {
                'path': p.relative_to(root).as_posix(),
                'sha256': digest,
                'bytes': size,
                'encoding': encoding,
                'total_lines': 0,
                'start_line': 0,
                'end_line': 0,
                'truncated': False,
                'text': '',
            }

        if offset < 0:
            start_idx = max(0, total_lines + offset)
            end_idx = min(total_lines, start_idx + length)
        else:
            start_idx = max(0, offset - 1)
            end_idx = min(total_lines, start_idx + length)

        selected: list[str] = []
        used_bytes = 0
        byte_truncated = False
        for line in lines[start_idx:end_idx]:
            encoded_len = len(line.encode('utf-8')) + 1
            if used_bytes + encoded_len > MAX_READ_BYTES:
                byte_truncated = True
                break
            selected.append(line)
            used_bytes += encoded_len

        actual_end = start_idx + len(selected)
        return {
            'path': p.relative_to(root).as_posix(),
            'sha256': digest,
            'bytes': size,
            'encoding': encoding,
            'total_lines': total_lines,
            'start_line': start_idx + 1 if selected else 0,
            'end_line': actual_end,
            'truncated': actual_end < total_lines or byte_truncated,
            'text': '\n'.join(selected),
        }

    def tool_read_multiple_files(
        self,
        ctx: PolicyContext,
        *,
        paths: list[str],
        offset: int = 1,
        length: int = 150,
    ) -> dict[str, Any]:
        if not isinstance(paths, list) or not 1 <= len(paths) <= 10:
            raise CoreDenied('paths must contain 1 to 10 file paths')
        results: list[dict[str, Any]] = []
        budget = MAX_READ_BYTES
        for item in paths:
            if budget <= 1024:
                results.append({'path': str(item), 'error': 'Batch byte budget exhausted'})
                continue
            try:
                data = self.tool_read_file(ctx, path=item, offset=offset, length=length)
                chunk_bytes = len(data['text'].encode('utf-8'))
                if chunk_bytes > budget:
                    data['text'] = data['text'][:budget]
                    data['truncated'] = True
                budget -= min(chunk_bytes, budget)
                results.append(data)
            except (CoreDenied, OSError) as exc:
                results.append({'path': str(item), 'error': str(exc)})
        return {'files': results, 'count': len(results)}

    def tool_file_info(self, ctx: PolicyContext, *, path: str) -> dict[str, Any]:
        root, p = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=None, allow_dot_dirs=ctx.is_owner)
        st = p.lstat()
        rel = p.relative_to(root).as_posix() if p != root else '.'
        if stat.S_ISDIR(st.st_mode):
            return {
                'path': rel,
                'kind': 'dir',
                'bytes': 0,
                'modified_at': int(st.st_mtime),
                'created_at': int(st.st_ctime),
            }
        size, digest = _sha256_file(p, max_bytes=MAX_INFO_HASH_BYTES)
        is_text = p.suffix.lower() in TEXT_EXTENSIONS
        line_count = None
        if is_text and size <= 4 * 1024 * 1024:
            raw = p.read_bytes()
            if not _is_binary_bytes(raw):
                line_count = raw.count(b'\n') + (1 if raw and not raw.endswith(b'\n') else 0)
            else:
                is_text = False
        return {
            'path': rel,
            'kind': 'file',
            'bytes': size,
            'sha256': digest,
            'is_text': is_text,
            'lines': line_count,
            'modified_at': int(st.st_mtime),
            'created_at': int(st.st_ctime),
            'readonly': not os.access(p, os.W_OK),
        }

    def tool_search_files(
        self,
        ctx: PolicyContext,
        *,
        query: str = '',
        pattern: str = '',
        path: str = '.',
        max_depth: int = 8,
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        if len(query) > 100 or len(pattern) > 100:
            raise CoreDenied('Search query or pattern too long')
        max_depth = max(1, min(int(max_depth), 12))
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), 200))
        root, base = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=True)
        matches: list[dict[str, Any]] = []
        scanned = 0
        max_scan = 15000
        truncated = False
        q_low = query.casefold()
        base_depth = len(base.parts)
        deadline = time.monotonic() + WALK_BUDGET_SECONDS

        for folder, dirs, files in os.walk(base, followlinks=False):
            if time.monotonic() >= deadline:
                truncated = True
                break
            cur = Path(folder)
            cur_depth = len(cur.parts) - base_depth
            if cur_depth >= max_depth:
                dirs[:] = []
            else:
                dirs[:] = [
                    d for d in dirs
                    if d not in SKIP_DIRS
                    and safe_segment(d, allow_dot_dirs=ctx.is_owner)
                    and not (cur / d).is_symlink()
                    and not getattr(cur / d, 'is_junction', lambda: False)()
                ]
            for name in files:
                scanned += 1
                if scanned > max_scan or time.monotonic() >= deadline:
                    truncated = True
                    break
                if not safe_segment(name, allow_dot_dirs=ctx.is_owner):
                    continue
                p = cur / name
                try:
                    st = p.lstat()
                    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                        continue
                    rel = p.relative_to(root).as_posix()
                except OSError:
                    continue
                if q_low and q_low not in rel.casefold():
                    continue
                if pattern and not fnmatch.fnmatch(name.casefold(), pattern.casefold()) and not fnmatch.fnmatch(rel.casefold(), pattern.casefold()):
                    continue
                matches.append({'path': rel, 'bytes': st.st_size, 'modified_at': int(st.st_mtime)})
            if truncated:
                break

        page = matches[offset:offset + limit]
        has_more = (offset + len(page)) < len(matches) or truncated
        return {
            'files': page,
            'total_matches': len(matches),
            'offset': offset,
            'next_offset': offset + len(page) if has_more else None,
            'truncated': has_more,
        }

    def tool_search_content(
        self,
        ctx: PolicyContext,
        *,
        query: str,
        path: str = '.',
        regex: bool = False,
        case_sensitive: bool = False,
        file_pattern: str = '',
        context_lines: int = 0,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            raise CoreDenied('Search query must be 1..200 characters')
        context_lines = max(0, min(int(context_lines), 3))
        offset = max(0, int(offset))
        limit = max(1, min(int(limit), 100))
        root, base = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=None, allow_dot_dirs=ctx.is_owner)

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            compiled = re.compile(query if regex else re.escape(query), flags)
        except re.error as exc:
            raise CoreDenied(f'Invalid regex: {exc}') from exc

        deadline = time.monotonic() + 8.0
        matches: list[dict[str, Any]] = []
        files_scanned = 0
        truncated = False
        max_collect = offset + limit + 1

        def scan_one(file_p: Path) -> None:
            nonlocal files_scanned, truncated
            if files_scanned >= 1500 or time.monotonic() >= deadline or len(matches) >= max_collect:
                truncated = True
                return
            try:
                st = file_p.lstat()
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    return
                if st.st_size == 0 or st.st_size > 2 * 1024 * 1024:
                    return
                if file_pattern and not fnmatch.fnmatch(file_p.name.casefold(), file_pattern.casefold()):
                    return
                if file_p.suffix.lower() not in TEXT_EXTENSIONS:
                    return
                raw = file_p.read_bytes()
                if _is_binary_bytes(raw):
                    return
                text = raw.decode('utf-8-sig', errors='replace')
            except OSError:
                return
            files_scanned += 1
            rel = file_p.relative_to(root).as_posix()
            lines = text.splitlines()
            for idx, line in enumerate(lines):
                if compiled.search(line):
                    entry: dict[str, Any] = {'path': rel, 'line': idx + 1, 'text': line[:300]}
                    if context_lines > 0:
                        before = lines[max(0, idx - context_lines):idx]
                        after = lines[idx + 1:min(len(lines), idx + 1 + context_lines)]
                        entry['before'] = [x[:200] for x in before]
                        entry['after'] = [x[:200] for x in after]
                    matches.append(entry)
                    if len(matches) >= max_collect:
                        truncated = True
                        return

        if base.is_file():
            scan_one(base)
        else:
            for folder, dirs, files in os.walk(base, followlinks=False):
                cur = Path(folder)
                dirs[:] = [
                    d for d in dirs
                    if d not in SKIP_DIRS
                    and safe_segment(d, allow_dot_dirs=ctx.is_owner)
                    and not (cur / d).is_symlink()
                    and not getattr(cur / d, 'is_junction', lambda: False)()
                ]
                for name in files:
                    if not safe_segment(name, allow_dot_dirs=ctx.is_owner):
                        continue
                    scan_one(cur / name)
                    if truncated:
                        break
                if truncated:
                    break

        page = matches[offset:offset + limit]
        has_more = len(matches) > offset + limit or truncated
        return {
            'matches': page,
            'files_scanned': files_scanned,
            'offset': offset,
            'next_offset': offset + len(page) if has_more else None,
            'truncated': has_more,
        }

    def tool_inspect_document(self, ctx: PolicyContext, *, path: str, max_items: int = 50) -> dict[str, Any]:
        max_items = max(1, min(int(max_items), 200))
        root, p = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=False, allow_dot_dirs=ctx.is_owner)
        ext = p.suffix.lower()
        size, digest = _sha256_file(p, max_bytes=MAX_INFO_HASH_BYTES)
        rel = p.relative_to(root).as_posix()

        if ext == '.json':
            obj = json.loads(p.read_text(encoding='utf-8-sig'))
            if isinstance(obj, dict):
                return {'path': rel, 'format': 'json', 'sha256': digest, 'bytes': size, 'top_type': 'object', 'keys': list(obj.keys())[:max_items], 'total_keys': len(obj)}
            if isinstance(obj, list):
                return {'path': rel, 'format': 'json', 'sha256': digest, 'bytes': size, 'top_type': 'array', 'length': len(obj), 'sample': obj[:min(max_items, 10)]}
            return {'path': rel, 'format': 'json', 'sha256': digest, 'bytes': size, 'top_type': type(obj).__name__, 'value': obj}

        if ext in ('.csv', '.tsv'):
            delim = '\t' if ext == '.tsv' else ','
            with p.open('r', encoding='utf-8-sig', newline='') as f:
                reader = csv.reader(f, delimiter=delim)
                header = next(reader, [])
                rows = []
                total_rows = 0
                for row in reader:
                    total_rows += 1
                    if len(rows) < max_items:
                        rows.append(row[:40])
            return {'path': rel, 'format': ext[1:], 'sha256': digest, 'bytes': size, 'columns': header[:40], 'total_rows': total_rows, 'sample_rows': rows}

        if ext == '.toml':
            data = tomllib.loads(p.read_text(encoding='utf-8-sig'))
            return {'path': rel, 'format': 'toml', 'sha256': digest, 'bytes': size, 'keys': list(data.keys())[:max_items]}

        if ext == '.pdf':
            try:
                import pypdf  # type: ignore
                reader = pypdf.PdfReader(str(p))
                pages = []
                for idx, page in enumerate(reader.pages[:min(max_items, 15)], 1):
                    pages.append({'page': idx, 'text': (page.extract_text() or '')[:2000]})
                return {'path': rel, 'format': 'pdf', 'sha256': digest, 'bytes': size, 'page_count': len(reader.pages), 'pages': pages}
            except ImportError:
                raw = p.read_bytes()
                if not raw.startswith(b'%PDF-'):
                    raise CoreDenied('Invalid PDF header')
                page_est = raw.count(b'/Type /Page') or raw.count(b'/Type/Page')
                return {'path': rel, 'format': 'pdf', 'sha256': digest, 'bytes': size, 'estimated_pages': page_est, 'note': 'Install pypdf in runtime venv for full PDF text extraction'}

        # Fallback structured text preview
        preview = self.tool_read_file(ctx, path=path, offset=1, length=min(max_items, 80))
        return {'path': rel, 'format': ext.lstrip('.') or 'text', 'sha256': digest, 'bytes': size, 'total_lines': preview['total_lines'], 'preview': preview['text']}

    def tool_get_config(self, ctx: PolicyContext) -> dict[str, Any]:
        return {
            'version': VERSION,
            'edition': ctx.edition,
            'scopes': sorted(ctx.scopes),
            'write_enabled': ctx.write_allowed,
            'exec_enabled': ctx.exec_allowed,
            'roots': [str(r) for r in ctx.roots] if ctx.is_owner else ['<owner_selected_folder>'],
            'rolling_daily_hours': ctx.rolling_daily_hours,
            'expires_at': ctx.expires_at,
            'telemetry': 'activation_ping_only',
            'llm_can_mutate_permissions': False,
            'max_read_bytes': MAX_READ_BYTES,
            'max_write_bytes': MAX_WRITE_BYTES,
            'audit_rotation': {'max_bytes': MAX_AUDIT_BYTES, 'backups': MAX_AUDIT_BACKUPS},
            'commercial_plans': COMMERCIAL_PLANS,
        }

    def tool_list_processes(self, *, filter_name: str = '', limit: int = 40) -> dict[str, Any]:
        limit = max(1, min(int(limit), 100))
        q = filter_name.casefold().strip()
        items: list[dict[str, Any]] = []
        if os.name == 'nt':
            r = subprocess.run(
                ['tasklist', '/FO', 'CSV', '/NH'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=10,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000),
            )
            for row in csv.reader(io.StringIO(r.stdout)):
                if len(row) < 5:
                    continue
                name, pid, sess, _, mem = row[:5]
                if q and q not in name.casefold():
                    continue
                items.append({'name': name, 'pid': int(pid) if pid.isdigit() else pid, 'session': sess, 'mem': mem})
                if len(items) >= limit:
                    break
        disk = shutil.disk_usage(self.policy_file.parent if self.policy_file.parent.exists() else Path.cwd())
        return {
            'processes': items,
            'count': len(items),
            'logical_cpu': os.cpu_count(),
            'disk_free_gb': round(disk.free / (1024 ** 3), 2),
            'disk_total_gb': round(disk.total / (1024 ** 3), 2),
        }

    # -------------------------------------------------------------------------
    # Write / Surgical Edit / FS Mutation Tools (Pro / Business / Owner)
    # -------------------------------------------------------------------------

    def tool_write_file(
        self,
        ctx: PolicyContext,
        *,
        path: str,
        content: str,
        mode: str = 'overwrite',
        expected_sha256: str | None = None,
        create_backup: bool = True,
    ) -> dict[str, Any]:
        if mode not in ('create_only', 'overwrite', 'append'):
            raise CoreDenied('mode must be create_only, overwrite, or append')
        if not isinstance(content, str):
            raise CoreDenied('content must be a UTF-8 string')
        encoded = content.encode('utf-8')
        if len(encoded) > MAX_WRITE_BYTES:
            raise CoreDenied(f'Write content exceeds {MAX_WRITE_BYTES} bytes')

        root, target = resolve_authorized_path(ctx, path, must_exist=False, allow_dot_dirs=ctx.is_owner)
        existed = target.exists()
        before_sha = None
        if existed:
            if mode == 'create_only':
                raise CoreDenied('File already exists (create_only refused)')
            if not target.is_file() or target.stat().st_nlink != 1:
                raise CoreDenied('Target is not a regular non-hardlinked file')
            _, before_sha = _sha256_file(target)
            if expected_sha256 is not None and before_sha != expected_sha256:
                raise CoreDenied(f'Optimistic lock failed: expected_sha256={expected_sha256}, actual={before_sha}')
        else:
            if expected_sha256 is not None:
                raise CoreDenied('expected_sha256 supplied for non-existent file')
            target.parent.mkdir(parents=True, exist_ok=True)
            no_links(target.parent)

        final_bytes = encoded
        if mode == 'append' and existed:
            final_bytes = target.read_bytes() + encoded
            if len(final_bytes) > MAX_WRITE_BYTES:
                raise CoreDenied('Resulting appended file exceeds write limit')

        backup_rel = None
        if existed and create_backup and mode == 'overwrite':
            trash_dir = root / '.nexus_trash' / 'backups'
            trash_dir.mkdir(parents=True, exist_ok=True)
            backup_path = trash_dir / f'{int(time.time())}_{uuid.uuid4().hex[:8]}_{target.name}'
            shutil.copy2(target, backup_path)
            backup_rel = backup_path.relative_to(root).as_posix()

        with tempfile.NamedTemporaryFile('wb', dir=target.parent, prefix='.nxwrite_', delete=False) as f:
            f.write(final_bytes)
            f.flush()
            os.fsync(f.fileno())
            tmp = Path(f.name)
        try:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)

        after_sha = hashlib.sha256(final_bytes).hexdigest()
        return {
            'path': target.relative_to(root).as_posix(),
            'mode': mode,
            'bytes': len(final_bytes),
            'before_sha256': before_sha,
            'after_sha256': after_sha,
            'backup': backup_rel,
        }

    def tool_edit_block(
        self,
        ctx: PolicyContext,
        *,
        path: str,
        old_text: str,
        new_text: str,
        expected_replacements: int = 1,
        expected_sha256: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Exact surgical edit with optimistic lock, unified diff, and safe near-match diagnostics."""
        if not isinstance(old_text, str) or not old_text:
            raise CoreDenied('old_text must be a non-empty string')
        if not isinstance(new_text, str):
            raise CoreDenied('new_text must be a string')
        expected_replacements = max(1, min(int(expected_replacements), 100))

        root, target = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=False, allow_dot_dirs=ctx.is_owner)
        _, before_sha = _sha256_file(target)
        if expected_sha256 is not None and before_sha != expected_sha256:
            raise CoreDenied(f'Optimistic lock failed: expected_sha256={expected_sha256}, actual={before_sha}')

        raw = target.read_bytes()
        if _is_binary_bytes(raw):
            raise CoreDenied('Cannot edit binary file')
        had_bom = raw.startswith(b'\xef\xbb\xbf')
        text = raw.decode('utf-8-sig')
        occurrences = text.count(old_text)

        if occurrences != expected_replacements:
            # Safe diagnostic: locate closest window WITHOUT silently mutating!
            hint = self._closest_match_hint(text, old_text)
            return {
                'applied': False,
                'path': target.relative_to(root).as_posix(),
                'before_sha256': before_sha,
                'occurrences_found': occurrences,
                'expected_replacements': expected_replacements,
                'error': (
                    'Exact match not found (refused silent fuzzy corruption; inspect closest_match)'
                    if occurrences == 0
                    else f'Found {occurrences} occurrences, expected {expected_replacements}'
                ),
                'closest_match': hint,
            }

        updated = text.replace(old_text, new_text, expected_replacements)
        diff_lines = list(
            difflib.unified_diff(
                text.splitlines(),
                updated.splitlines(),
                fromfile='a/' + target.name,
                tofile='b/' + target.name,
                lineterm='',
                n=2,
            )
        )
        diff_text = '\n'.join(diff_lines[:120])

        if dry_run:
            return {
                'applied': False,
                'dry_run': True,
                'path': target.relative_to(root).as_posix(),
                'before_sha256': before_sha,
                'replacements': occurrences,
                'diff': diff_text,
            }

        encoded = updated.encode('utf-8-sig' if had_bom else 'utf-8')
        if len(encoded) > MAX_WRITE_BYTES:
            raise CoreDenied('Edited file exceeds write bound')

        trash_dir = root / '.nexus_trash' / 'backups'
        trash_dir.mkdir(parents=True, exist_ok=True)
        backup_path = trash_dir / f'{int(time.time())}_{uuid.uuid4().hex[:8]}_{target.name}'
        shutil.copy2(target, backup_path)

        with tempfile.NamedTemporaryFile('wb', dir=target.parent, prefix='.nxedit_', delete=False) as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
            tmp = Path(f.name)
        try:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)

        after_sha = hashlib.sha256(encoded).hexdigest()
        return {
            'applied': True,
            'path': target.relative_to(root).as_posix(),
            'replacements': occurrences,
            'before_sha256': before_sha,
            'after_sha256': after_sha,
            'backup': backup_path.relative_to(root).as_posix(),
            'diff': diff_text,
        }

    @staticmethod
    def _closest_match_hint(text: str, needle: str) -> dict[str, Any] | None:
        text_lines = text.splitlines()
        needle_lines = needle.splitlines()
        if not text_lines or not needle_lines:
            return None
        win = len(needle_lines)
        best_ratio = 0.0
        best_start = 0
        limit = min(len(text_lines), 2000)
        for i in range(0, max(1, limit - win + 1)):
            candidate = '\n'.join(text_lines[i:i + win])
            ratio = difflib.SequenceMatcher(None, needle, candidate).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_start = i
        if best_ratio < 0.35:
            return None
        snippet = '\n'.join(text_lines[best_start:best_start + min(win, 12)])
        return {
            'start_line': best_start + 1,
            'similarity': round(best_ratio, 3),
            'excerpt': snippet[:600],
        }

    def tool_create_directory(self, ctx: PolicyContext, *, path: str) -> dict[str, Any]:
        root, target = resolve_authorized_path(ctx, path, must_exist=False, allow_dot_dirs=ctx.is_owner)
        target.mkdir(parents=True, exist_ok=True)
        no_links(target)
        return {'path': target.relative_to(root).as_posix(), 'created': True}

    def tool_move_file(
        self,
        ctx: PolicyContext,
        *,
        source: str,
        destination: str,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        src_root, src = resolve_authorized_path(ctx, source, must_exist=True, expect_dir=None, allow_dot_dirs=ctx.is_owner)
        dst_root, dst = resolve_authorized_path(ctx, destination, must_exist=False, allow_dot_dirs=ctx.is_owner)
        if dst.exists() and not overwrite:
            raise CoreDenied('Destination already exists (set overwrite=true explicitly to replace)')
        dst.parent.mkdir(parents=True, exist_ok=True)
        no_links(dst.parent)
        shutil.move(str(src), str(dst))
        return {
            'source': src.relative_to(src_root).as_posix(),
            'destination': dst.relative_to(dst_root).as_posix(),
            'moved': True,
        }

    def tool_delete_file(self, ctx: PolicyContext, *, path: str, permanent: bool = False) -> dict[str, Any]:
        root, target = resolve_authorized_path(ctx, path, must_exist=True, expect_dir=False, allow_dot_dirs=ctx.is_owner)
        rel = target.relative_to(root).as_posix()
        if permanent:
            target.unlink()
            return {'path': rel, 'deleted': True, 'recoverable': False}
        trash_dir = root / '.nexus_trash' / 'deleted'
        trash_dir.mkdir(parents=True, exist_ok=True)
        trash_path = trash_dir / f'{int(time.time())}_{uuid.uuid4().hex[:8]}_{target.name}'
        shutil.move(str(target), str(trash_path))
        return {
            'path': rel,
            'deleted': True,
            'recoverable': True,
            'trash_path': trash_path.relative_to(root).as_posix(),
        }

    # -------------------------------------------------------------------------
    # MCP Tool Schema & JSON-RPC Dispatcher
    # -------------------------------------------------------------------------

    def tool_schemas(self, include_pro: bool = True) -> list[dict[str, Any]]:
        schemas: list[dict[str, Any]] = [
            {
                'name': 'nexus_status',
                'description': 'Read Nexus native remote status, active edition, permissions, quota, and signed agent health; local privacy.',
                'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_workspace',
                'description': 'List authorized workspace files (backward-compatible metadata search).',
                'inputSchema': {
                    'type': 'object',
                    'properties': {'query': {'type': 'string', 'maxLength': 100}},
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_list_directory',
                'description': 'List directory contents recursively with depth, sorting, and pagination.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'path': {'type': 'string', 'maxLength': 500},
                        'depth': {'type': 'integer', 'minimum': 1, 'maximum': 8},
                        'offset': {'type': 'integer', 'minimum': 0},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 300},
                        'sort_by': {'type': 'string', 'enum': ['name', 'mtime', 'size']},
                    },
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_read_file',
                'description': 'Read UTF-8 file with 1-based line offset, negative tail offset (e.g. -50), length, byte cap, and SHA-256 revision hash.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'path': {'type': 'string', 'maxLength': 500},
                        'offset': {'type': 'integer'},
                        'length': {'type': 'integer', 'minimum': 1, 'maximum': 1000},
                    },
                    'required': ['path'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_read_text',
                'description': 'Read UTF-8 text in authorized workspace (legacy compatible, max 128 KiB).',
                'inputSchema': {
                    'type': 'object',
                    'properties': {'path': {'type': 'string', 'maxLength': 500}},
                    'required': ['path'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_read_multiple_files',
                'description': 'Read up to 10 authorized text files in a single bounded batch call.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'paths': {'type': 'array', 'items': {'type': 'string', 'maxLength': 500}, 'minItems': 1, 'maxItems': 10},
                        'offset': {'type': 'integer'},
                        'length': {'type': 'integer', 'minimum': 1, 'maximum': 500},
                    },
                    'required': ['paths'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_file_info',
                'description': 'Get file or directory metadata including size, timestamps, line count, and SHA-256.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {'path': {'type': 'string', 'maxLength': 500}},
                    'required': ['path'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_search_files',
                'description': 'Search authorized files by name substring or glob pattern with pagination.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string', 'maxLength': 100},
                        'pattern': {'type': 'string', 'maxLength': 100},
                        'path': {'type': 'string', 'maxLength': 500},
                        'max_depth': {'type': 'integer', 'minimum': 1, 'maximum': 12},
                        'offset': {'type': 'integer', 'minimum': 0},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                    },
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_search_content',
                'description': 'Search text or regex across authorized files with glob filter, context lines, pagination, and secret exclusion.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'query': {'type': 'string', 'minLength': 1, 'maxLength': 200},
                        'path': {'type': 'string', 'maxLength': 500},
                        'regex': {'type': 'boolean'},
                        'case_sensitive': {'type': 'boolean'},
                        'file_pattern': {'type': 'string', 'maxLength': 100},
                        'context_lines': {'type': 'integer', 'minimum': 0, 'maximum': 3},
                        'offset': {'type': 'integer', 'minimum': 0},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                    },
                    'required': ['query'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_inspect_document',
                'description': 'Structured read-only preview of JSON, CSV, TSV, TOML, PDF, or text documents.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'path': {'type': 'string', 'maxLength': 500},
                        'max_items': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                    },
                    'required': ['path'],
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_get_config',
                'description': 'Read active security policy, edition, limits, and commercial catalog (read-only; permissions cannot be mutated by LLM).',
                'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_usage_stats',
                'description': 'Inspect local bounded audit statistics and recent SHA-256 execution receipts.',
                'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_list_processes',
                'description': 'List running OS processes (filtered, bounded) and host CPU/disk summary.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'filter_name': {'type': 'string', 'maxLength': 100},
                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                    },
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_report_issue',
                'description': 'Generate a privacy-sanitized bug, crash, security, or feedback diagnostic report with a 1-click GitHub Issue link routed to Nexus triage.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'category': {'type': 'string', 'enum': list(VALID_CATEGORIES)},
                        'title': {'type': 'string', 'minLength': 4, 'maxLength': 140},
                        'description': {'type': 'string', 'minLength': 8, 'maxLength': 1500},
                        'steps_to_reproduce': {'type': 'string', 'maxLength': 800},
                    },
                    'required': ['category', 'title', 'description'],
                    'additionalProperties': False,
                },
            },
            {
                'name': 'nexus_system_telemetry',
                'description': 'Real-time host system telemetry (RAM total/free/%, logical CPU cores, disk free/used GB, OS uptime, and screen resolution) with zero external dependencies.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {},
                    'additionalProperties': False,
                },
            },
            {
                'name': 'nexus_read_screen_text',
                'description': 'Native Windows Screen Text Reader (WinRT OCR + UIA Accessibility Tree): read all visible screen/window text and exact clickable coordinates (x, y, width, height) in milliseconds with zero image-token bloat. Included in Free tier.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'window_title': {'type': 'string', 'description': 'Optional window title substring to focus/read.', 'maxLength': 120},
                        'image_path': {'type': 'string', 'description': 'Optional path to a PNG/JPG screenshot file inside authorized workspace for WinRT OCR.', 'maxLength': 400},
                        'region': {
                            'type': 'object',
                            'description': 'Optional screen capture region {x, y, width, height}.',
                            'properties': {
                                'x': {'type': 'integer', 'minimum': 0},
                                'y': {'type': 'integer', 'minimum': 0},
                                'width': {'type': 'integer', 'minimum': 10},
                                'height': {'type': 'integer', 'minimum': 10},
                            },
                            'required': ['x', 'y', 'width', 'height'],
                            'additionalProperties': False,
                        },
                        'max_lines': {'type': 'integer', 'minimum': 5, 'maximum': 400, 'default': 120},
                    },
                    'additionalProperties': False,
                },
                'annotations': {'readOnlyHint': True},
            },
            {
                'name': 'nexus_form_booster',
                'description': 'Ultra-Fast Semantic Form-Fill & Registration Booster (7-Day Free Trial for all users; paid Remote Form-Fill Booster add-on on Pro/Ultra/Business after trial). Reads all form fields semantically (DOM/UIA) and fills multi-field registrations (Google Play Console, SaaS, onboarding) in one instant pass with masked secret protection and mandatory CAPTCHA/payment human handoff.',
                'inputSchema': {
                    'type': 'object',
                    'properties': {
                        'profile_fields': {'type': 'object', 'description': 'Key-value map of form fields to fill (e.g. developer_name, public_email, website_url).'},
                        'template_id': {'type': 'string', 'enum': list(FORM_TEMPLATES.keys())},
                        'target_app': {'type': 'string', 'maxLength': 120},
                        'target_url': {'type': 'string', 'maxLength': 500},
                        'direct_user_order': {'type': 'boolean'},
                        'dry_run': {'type': 'boolean'},
                    },
                    'required': ['profile_fields'],
                    'additionalProperties': False,
                },
            },
        ]

        if include_pro:
            schemas.extend([
                {
                    'name': 'nexus_write_file',
                    'description': 'Atomically create, overwrite, or append a UTF-8 file with optional expected_sha256 lock and auto-backup.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'path': {'type': 'string', 'maxLength': 500},
                            'content': {'type': 'string'},
                            'mode': {'type': 'string', 'enum': ['create_only', 'overwrite', 'append']},
                            'expected_sha256': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
                            'create_backup': {'type': 'boolean'},
                        },
                        'required': ['path', 'content'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_edit_block',
                    'description': 'Surgical exact-match replacement with optional expected_sha256, dry_run unified diff, and safe near-match hint (never silently corrupts via fuzzy guess).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'path': {'type': 'string', 'maxLength': 500},
                            'old_text': {'type': 'string', 'minLength': 1},
                            'new_text': {'type': 'string'},
                            'expected_replacements': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                            'expected_sha256': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'},
                            'dry_run': {'type': 'boolean'},
                        },
                        'required': ['path', 'old_text', 'new_text'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_create_directory',
                    'description': 'Create a directory inside an authorized project root.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {'path': {'type': 'string', 'maxLength': 500}},
                        'required': ['path'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_move_file',
                    'description': 'Move or rename a file/directory within authorized roots.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'source': {'type': 'string', 'maxLength': 500},
                            'destination': {'type': 'string', 'maxLength': 500},
                            'overwrite': {'type': 'boolean'},
                        },
                        'required': ['source', 'destination'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_delete_file',
                    'description': 'Soft-delete a file into .nexus_trash/deleted (recoverable by default).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'path': {'type': 'string', 'maxLength': 500},
                            'permanent': {'type': 'boolean'},
                        },
                        'required': ['path'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_start_process',
                    'description': 'Start a bounded managed process via argv (shell=False) or UTF-8 PowerShell/cmd with destructive-command guard and ring-buffered output.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'command': {'type': 'string', 'maxLength': 8000},
                            'argv': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 64},
                            'cwd': {'type': 'string', 'maxLength': 500},
                            'shell': {'type': 'string', 'enum': ['powershell', 'cmd']},
                            'timeout_ms': {'type': 'integer', 'minimum': 0, 'maximum': 60000},
                        },
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_read_process_output',
                    'description': 'Read paginated output (supports negative tail offset) from a managed process session.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'session_id': {'type': 'string', 'maxLength': 64},
                            'offset': {'type': 'integer'},
                            'length': {'type': 'integer', 'minimum': 1, 'maximum': 65536},
                            'wait_ms': {'type': 'integer', 'minimum': 0, 'maximum': 30000},
                        },
                        'required': ['session_id'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_interact_with_process',
                    'description': 'Send UTF-8 stdin input to an interactive running managed process and read response.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'session_id': {'type': 'string', 'maxLength': 64},
                            'input': {'type': 'string', 'maxLength': 4096},
                            'append_newline': {'type': 'boolean'},
                            'wait_ms': {'type': 'integer', 'minimum': 0, 'maximum': 15000},
                        },
                        'required': ['session_id', 'input'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_list_sessions',
                    'description': 'List active and recent managed process sessions.',
                    'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                    'annotations': {'readOnlyHint': True},
                },
                {
                    'name': 'nexus_force_terminate',
                    'description': 'Terminate a managed process session and its entire child process tree.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {'session_id': {'type': 'string', 'maxLength': 64}},
                        'required': ['session_id'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_screen_capture',
                    'description': 'Capture a lossless PNG screenshot of the Windows desktop (or a region) and save it inside an authorized root.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'save_path': {'type': 'string', 'maxLength': 500},
                            'region': {
                                'type': 'object',
                                'properties': {
                                    'x': {'type': 'integer', 'minimum': 0},
                                    'y': {'type': 'integer', 'minimum': 0},
                                    'width': {'type': 'integer', 'minimum': 1},
                                    'height': {'type': 'integer', 'minimum': 1},
                                },
                                'required': ['x', 'y', 'width', 'height'],
                                'additionalProperties': False,
                            },
                            'include_base64': {'type': 'boolean'},
                        },
                        'additionalProperties': False,
                    },
                    'annotations': {'readOnlyHint': True},
                },
                {
                    'name': 'nexus_mouse_move',
                    'description': 'Move the Windows desktop mouse cursor to exact screen coordinates (x, y).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'x': {'type': 'integer', 'minimum': 0},
                            'y': {'type': 'integer', 'minimum': 0},
                        },
                        'required': ['x', 'y'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_mouse_click',
                    'description': 'Click the Windows desktop mouse at coordinates (x, y) with left, right, or middle button (1..3 clicks).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'x': {'type': 'integer', 'minimum': 0},
                            'y': {'type': 'integer', 'minimum': 0},
                            'button': {'type': 'string', 'enum': ['left', 'right', 'middle']},
                            'clicks': {'type': 'integer', 'minimum': 1, 'maximum': 3},
                        },
                        'required': ['x', 'y'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_mouse_scroll',
                    'description': 'Scroll the mouse wheel vertically (positive = up, negative = down, 120 = 1 notch).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'delta': {'type': 'integer', 'minimum': -2400, 'maximum': 2400},
                            'x': {'type': 'integer', 'minimum': 0},
                            'y': {'type': 'integer', 'minimum': 0},
                        },
                        'required': ['delta'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_keyboard_type',
                    'description': 'Type Unicode text (including accented characters) into the focused Windows application.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {'text': {'type': 'string', 'minLength': 1, 'maxLength': 2000}},
                        'required': ['text'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_keyboard_hotkey',
                    'description': 'Press a keyboard shortcut combination (e.g. ["ctrl", "c"], ["alt", "tab"], ["enter"]).',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'keys': {'type': 'array', 'items': {'type': 'string', 'maxLength': 20}, 'minItems': 1, 'maxItems': 5},
                        },
                        'required': ['keys'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_list_windows',
                    'description': 'List visible top-level Windows desktop windows with handle (hwnd), title, and screen rectangle.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'filter_title': {'type': 'string', 'maxLength': 100},
                            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                        },
                        'additionalProperties': False,
                    },
                    'annotations': {'readOnlyHint': True},
                },
                {
                    'name': 'nexus_focus_window',
                    'description': 'Restore and bring a visible desktop window to the foreground by partial title or hwnd.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'title_contains': {'type': 'string', 'maxLength': 100},
                            'hwnd': {'type': 'integer', 'minimum': 1},
                        },
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_open_url',
                    'description': 'Safely open an http:// or https:// URL in the default desktop web browser.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {'url': {'type': 'string', 'minLength': 8, 'maxLength': 2000}},
                        'required': ['url'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_manage_apps',
                    'description': 'List, search, install, uninstall, or upgrade Windows apps via Registry/winget with strict ID validation and explicit confirm_app_id guardrail.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'action': {'type': 'string', 'enum': ['list_installed', 'search', 'install', 'uninstall', 'upgrade']},
                            'query': {'type': 'string', 'maxLength': 100},
                            'app_id': {'type': 'string', 'maxLength': 100},
                            'confirm_app_id': {'type': 'string', 'maxLength': 100},
                            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                        },
                        'required': ['action'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_ui_turbo',
                    'description': 'Turbo UI Automation Booster (Pro/Ultra/Business): inspect live Windows UI buttons/inputs/tabs with semantic help_text & Set-of-Mark indices, click/type by name, or run atomic multi-field batch_fill without pixel guesswork.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'action': {'type': 'string', 'enum': ['inspect', 'click_element', 'type_element', 'batch_fill']},
                            'window_title': {'type': 'string', 'maxLength': 120},
                            'element_name': {'type': 'string', 'maxLength': 120},
                            'control_type': {'type': 'string', 'maxLength': 40},
                            'text': {'type': 'string', 'maxLength': 2000},
                            'steps': {'type': 'array', 'items': {'type': 'object'}},
                            'submit_button': {'type': 'string', 'maxLength': 120},
                            'max_elements': {'type': 'integer', 'minimum': 1, 'maximum': 100},
                        },
                        'required': ['action'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'nexus_clipboard',
                    'description': 'Read, write, or clear the native Windows Unicode clipboard (up to 64 KB) for seamless copy/paste across remote desktop and AI workflows.',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'action': {'type': 'string', 'enum': ['get', 'set', 'clear']},
                            'text': {'type': 'string', 'maxLength': 65536},
                        },
                        'required': ['action'],
                        'additionalProperties': False,
                    },
                },
            ])
        # Attach official MCP Tool Annotations (required by OpenAI ChatGPT Connectors & Claude Directory)
        _READ_ONLY = frozenset((
            'nexus_status', 'nexus_workspace', 'nexus_list_directory', 'nexus_read_file',
            'nexus_read_text', 'nexus_read_multiple_files', 'nexus_file_info', 'nexus_search_files',
            'nexus_search_content', 'nexus_inspect_document', 'nexus_get_config', 'nexus_usage_stats',
            'nexus_list_processes', 'nexus_read_process_output', 'nexus_list_sessions',
            'nexus_screen_capture', 'nexus_list_windows', 'nexus_system_telemetry',
        ))
        _DESTRUCTIVE = frozenset((
            'nexus_delete_file', 'nexus_force_terminate', 'nexus_manage_apps',
            'nexus_start_process', 'nexus_interact_with_process',
            # These overwrite, move or trigger things too: clients must be able to ask first.
            'nexus_edit_block', 'nexus_write_file', 'nexus_move_file', 'nexus_clipboard',
            'nexus_ui_turbo', 'nexus_form_booster', 'nexus_mouse_click',
            'nexus_keyboard_type', 'nexus_keyboard_hotkey',
        ))
        _OPEN_WORLD = frozenset(('nexus_open_url', 'nexus_manage_apps', 'nexus_report_issue'))
        for item in schemas:
            tname = item['name']
            ro = tname in _READ_ONLY
            item['annotations'] = {
                'title': tname.replace('nexus_', '').replace('_', ' ').title(),
                'readOnlyHint': ro,
                'destructiveHint': (tname in _DESTRUCTIVE),
                'idempotentHint': ro,
                'openWorldHint': (tname in _OPEN_WORLD),
            }
        return schemas

    def tool_manage_apps(
        self,
        ctx: Any,
        *,
        action: str,
        query: str = '',
        app_id: str = '',
        confirm_app_id: str = '',
        limit: int = 40,
    ) -> dict[str, Any]:
        if os.name != 'nt':
            raise CoreDenied('Windows winget is required for nexus_manage_apps')
        act = str(action or '').strip().lower()
        if act not in ('list_installed', 'search', 'install', 'uninstall', 'upgrade'):
            raise CoreDenied('Invalid app management action')
        winget = shutil.which('winget')
        if not winget:
            raise CoreDenied('winget CLI not found on this Windows host')
        safe_id_re = re.compile(r'^[A-Za-z0-9._-]{2,100}$')
        if act == 'list_installed':
            import winreg  # type: ignore
            q = str(query or '').strip().lower()
            apps: list[dict[str, str]] = []
            seen: set[str] = set()
            roots = (
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'),
                (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'),
            )
            for hive, sub in roots:
                try:
                    with winreg.OpenKey(hive, sub) as k:
                        count = winreg.QueryInfoKey(k)[0]
                        for i in range(count):
                            try:
                                sk_name = winreg.EnumKey(k, i)
                                with winreg.OpenKey(k, sk_name) as sk:
                                    name = str(winreg.QueryValueEx(sk, 'DisplayName')[0]).strip()
                                    if not name or name.lower() in seen:
                                        continue
                                    if q and q not in name.lower():
                                        continue
                                    try:
                                        ver = str(winreg.QueryValueEx(sk, 'DisplayVersion')[0]).strip()
                                    except OSError:
                                        ver = ''
                                    try:
                                        pub = str(winreg.QueryValueEx(sk, 'Publisher')[0]).strip()
                                    except OSError:
                                        pub = ''
                                    seen.add(name.lower())
                                    apps.append({'name': name, 'version': ver, 'publisher': pub})
                            except OSError:
                                continue
                except OSError:
                    continue
            apps.sort(key=lambda x: x['name'].lower())
            max_n = max(1, min(int(limit), 100))
            return {'action': act, 'returncode': 0, 'apps': apps[:max_n], 'count': len(apps), 'source': 'windows_registry_instant'}
        if act == 'search':
            q = str(query or app_id).strip()[:80]
            if not q or not re.fullmatch(r'[A-Za-z0-9 ._-]+', q):
                raise CoreDenied('Provide a valid alphanumeric query to search winget apps')
            cmd = [winget, 'search', q, '--accept-source-agreements', '--disable-interactivity']
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=25, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0)
            lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip()][: max(5, min(int(limit), 100)) + 4]
            return {'action': act, 'query': q, 'returncode': proc.returncode, 'lines': lines}
        # Mutating actions (install / uninstall / upgrade) require explicit exact app_id confirmation
        aid = str(app_id or '').strip()
        if not safe_id_re.fullmatch(aid):
            raise CoreDenied('Invalid winget app_id format (use exact package ID, e.g. Git.Git)')
        if str(confirm_app_id or '').strip() != aid:
            raise CoreDenied(f'Explicit human confirmation required: pass confirm_app_id="{aid}" to {act}.')
        if act == 'install':
            cmd = [winget, 'install', '--id', aid, '--exact', '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity']
        elif act == 'uninstall':
            cmd = [winget, 'uninstall', '--id', aid, '--exact', '--silent', '--disable-interactivity']
        else:
            cmd = [winget, 'upgrade', '--id', aid, '--exact', '--silent', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity']
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0)
        return {
            'action': act,
            'app_id': aid,
            'returncode': proc.returncode,
            'stdout': (proc.stdout or '')[-2000:],
            'stderr': (proc.stderr or '')[-1000:],
        }

    def call_tool(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        started = time.perf_counter()
        edition = 'unauthenticated'
        try:
            if not isinstance(args, dict):
                raise CoreDenied('Arguments must be a JSON object')
            if name == 'nexus_status':
                if args:
                    raise CoreDenied('nexus_status takes no arguments')
                res = self.tool_status()
                edition = str(res.get('edition', 'local_free'))
                receipt = self.audit.record(tool=name, edition=edition, ok=True, duration_ms=(time.perf_counter() - started) * 1000, summary={'authorized': res.get('read_authorized')})
                res['audit_receipt'] = receipt[:16]
                return res, False

            ctx = self._resolve(touch_rolling=True)
            edition = ctx.edition
            self._enforce_tool_access(ctx, name)
            if name not in FREE_TOOLS:
                try:
                    from nexus_session_guard import SessionGuard, SessionGuardDenied
                    SessionGuard(self.policy_file.parent).touch_activity()
                except SessionGuardDenied as sg_exc:
                    raise CoreDenied(str(sg_exc)) from sg_exc
                except ImportError:
                    pass

            if name == 'nexus_workspace':
                q = args.get('query', '')
                res = self.tool_search_files(ctx, query=q, limit=100)
                res = {'files': [{'path': x['path'], 'bytes': x['bytes']} for x in res['files']], 'truncated': res['truncated']}
            elif name == 'nexus_list_directory':
                res = self.tool_list_directory(
                    ctx,
                    path=args.get('path', '.'),
                    depth=args.get('depth', 2),
                    offset=args.get('offset', 0),
                    limit=args.get('limit', 100),
                    sort_by=args.get('sort_by', 'name'),
                )
            elif name == 'nexus_read_file':
                res = self.tool_read_file(
                    ctx,
                    path=args['path'],
                    offset=args.get('offset', 1),
                    length=args.get('length', 200),
                )
            elif name == 'nexus_read_text':
                full = self.tool_read_file(ctx, path=args['path'], offset=1, length=1000)
                res = {'path': full['path'], 'text': full['text'], 'sha256': full['sha256'], 'truncated': full['truncated']}
            elif name == 'nexus_read_multiple_files':
                res = self.tool_read_multiple_files(
                    ctx,
                    paths=args['paths'],
                    offset=args.get('offset', 1),
                    length=args.get('length', 150),
                )
            elif name == 'nexus_file_info':
                res = self.tool_file_info(ctx, path=args['path'])
            elif name == 'nexus_search_files':
                res = self.tool_search_files(
                    ctx,
                    query=args.get('query', ''),
                    pattern=args.get('pattern', ''),
                    path=args.get('path', '.'),
                    max_depth=args.get('max_depth', 8),
                    offset=args.get('offset', 0),
                    limit=args.get('limit', 100),
                )
            elif name == 'nexus_search_content':
                res = self.tool_search_content(
                    ctx,
                    query=args['query'],
                    path=args.get('path', '.'),
                    regex=bool(args.get('regex', False)),
                    case_sensitive=bool(args.get('case_sensitive', False)),
                    file_pattern=args.get('file_pattern', ''),
                    context_lines=args.get('context_lines', 0),
                    offset=args.get('offset', 0),
                    limit=args.get('limit', 50),
                )
            elif name == 'nexus_inspect_document':
                res = self.tool_inspect_document(ctx, path=args['path'], max_items=args.get('max_items', 50))
            elif name == 'nexus_get_config':
                res = self.tool_get_config(ctx)
            elif name == 'nexus_usage_stats':
                res = self.audit.stats()
            elif name == 'nexus_list_processes':
                res = self.tool_list_processes(filter_name=args.get('filter_name', ''), limit=args.get('limit', 40))
            elif name == 'nexus_system_telemetry':
                res = gui_system_telemetry()
            elif name == 'nexus_read_screen_text':
                img_arg = ''
                if args.get('image_path'):
                    img_arg = str(self._resolve_in_roots(ctx, str(args['image_path']), must_exist=True))
                res = gui_read_screen_text(
                    window_title=str(args.get('window_title') or ''),
                    region=args.get('region') if isinstance(args.get('region'), dict) else None,
                    image_path=img_arg,
                    max_lines=int(args.get('max_lines', 120)),
                )
            elif name == 'nexus_form_booster':
                pf = args.get('profile_fields')
                if not isinstance(pf, dict) or not pf:
                    raise CoreDenied('profile_fields must be a non-empty object')
                dry_run = bool(args.get('dry_run', True))
                target_app = str(args.get('target_app') or 'browser')[:120]
                target_url = str(args.get('target_url') or '')[:500]
                fill_cb = None
                if not dry_run:
                    def _ui_turbo_cb(step):
                        res_u = gui_ui_turbo(
                            action='type_element',
                            window_title=target_app if target_app != 'browser' else '',
                            element_name=step.label or step.field_key,
                            text=step.value or '',
                        )
                        return {'ok': bool(res_u.get('ok')), 'detail': f"ui_turbo:{res_u.get('method', 'ok')}"}
                    fill_cb = _ui_turbo_cb
                res = run_form_booster_session(
                    edition=ctx.edition,
                    profile_fields=pf,
                    active_boosters=getattr(ctx, 'boosters', ()),
                    trial_active=bool(getattr(ctx, 'trial_active', False)),
                    template_id=args.get('template_id'),
                    target_app=target_app,
                    target_url=target_url,
                    direct_user_order=bool(args.get('direct_user_order', False)),
                    dry_run=dry_run,
                    fill_callback=fill_cb,
                )
            elif name == 'nexus_report_issue':
                report = build_sanitized_report(
                    version=VERSION,
                    edition=ctx.edition,
                    category=args['category'],
                    title=args['title'],
                    description=args['description'],
                    steps_to_reproduce=args.get('steps_to_reproduce', ''),
                    recent_receipts=self.audit.stats().get('recent_receipts', []),
                    update_state=self.updater.load_state(),
                )
                saved = save_local_report(self.policy_file.parent, report)
                res = {
                    'receipt_id': report['receipt_id'],
                    'bundle_sha256': report['bundle_sha256'],
                    'category': report['category'],
                    'saved_locally': True,
                    'local_file': saved.name,
                    'github_issue_url': build_github_issue_url(report),
                    'privacy_note': report['privacy_note'],
                }
            elif name == 'nexus_write_file':
                res = self.tool_write_file(
                    ctx,
                    path=args['path'],
                    content=args['content'],
                    mode=args.get('mode', 'overwrite'),
                    expected_sha256=args.get('expected_sha256'),
                    create_backup=bool(args.get('create_backup', True)),
                )
            elif name == 'nexus_edit_block':
                res = self.tool_edit_block(
                    ctx,
                    path=args['path'],
                    old_text=args['old_text'],
                    new_text=args['new_text'],
                    expected_replacements=args.get('expected_replacements', 1),
                    expected_sha256=args.get('expected_sha256'),
                    dry_run=bool(args.get('dry_run', False)),
                )
            elif name == 'nexus_create_directory':
                res = self.tool_create_directory(ctx, path=args['path'])
            elif name == 'nexus_move_file':
                res = self.tool_move_file(
                    ctx,
                    source=args['source'],
                    destination=args['destination'],
                    overwrite=bool(args.get('overwrite', False)),
                )
            elif name == 'nexus_delete_file':
                res = self.tool_delete_file(ctx, path=args['path'], permanent=bool(args.get('permanent', False)))
            elif name == 'nexus_start_process':
                _, cwd = resolve_authorized_path(ctx, args.get('cwd', '.'), must_exist=True, expect_dir=True)
                res = self.processes.start(
                    cwd=cwd,
                    command=args.get('command'),
                    argv=args.get('argv'),
                    shell=args.get('shell', 'powershell'),
                    timeout_ms=args.get('timeout_ms', 5000),
                )
            elif name == 'nexus_read_process_output':
                sess = self.processes.get(args['session_id'])
                wait_ms = int(args.get('wait_ms', 0))
                if wait_ms > 0:
                    sess.wait_for(min(wait_ms, 30000))
                res = sess.read_output(offset=args.get('offset', 0), length=args.get('length', 16384))
            elif name == 'nexus_interact_with_process':
                sess = self.processes.get(args['session_id'])
                before_total = sess.read_output(offset=0, length=1)['total_chars']
                sess.send_input(args['input'], append_newline=bool(args.get('append_newline', True)))
                wait_ms = min(max(50, int(args.get('wait_ms', 1200))), 15000)
                time.sleep(wait_ms / 1000.0)
                res = sess.read_output(offset=before_total, length=16384)
            elif name == 'nexus_list_sessions':
                res = {'sessions': self.processes.list_sessions()}
            elif name == 'nexus_force_terminate':
                sess = self.processes.get(args['session_id'])
                res = sess.terminate()
            elif name == 'nexus_screen_capture':
                save_rel = args.get('save_path')
                dest: Path | None = None
                if save_rel:
                    _, dest = resolve_authorized_path(ctx, save_rel, must_exist=False)
                else:
                    dest = ctx.roots[0] / f'nexus_screen_{int(time.time())}.png'
                res = gui_capture_screen(dest, region=args.get('region'), include_base64=bool(args.get('include_base64', False)))
            elif name == 'nexus_mouse_move':
                res = gui_mouse_move(args['x'], args['y'])
            elif name == 'nexus_mouse_click':
                res = gui_mouse_click(args['x'], args['y'], button=args.get('button', 'left'), clicks=args.get('clicks', 1))
            elif name == 'nexus_mouse_scroll':
                res = gui_mouse_scroll(args['delta'], x=args.get('x'), y=args.get('y'))
            elif name == 'nexus_keyboard_type':
                res = gui_keyboard_type(args['text'])
            elif name == 'nexus_keyboard_hotkey':
                res = gui_keyboard_hotkey(args['keys'])
            elif name == 'nexus_list_windows':
                res = gui_list_windows(filter_title=args.get('filter_title', ''), limit=args.get('limit', 40))
            elif name == 'nexus_focus_window':
                res = gui_focus_window(title_contains=args.get('title_contains', ''), hwnd=args.get('hwnd'))
            elif name == 'nexus_open_url':
                res = gui_open_url(args['url'])
            elif name == 'nexus_manage_apps':
                res = self.tool_manage_apps(
                    ctx,
                    action=args['action'],
                    query=args.get('query', ''),
                    app_id=args.get('app_id', ''),
                    confirm_app_id=args.get('confirm_app_id', ''),
                    limit=args.get('limit', 40),
                )
            elif name == 'nexus_ui_turbo':
                res = gui_ui_turbo(
                    action=args['action'],
                    window_title=args.get('window_title', ''),
                    element_name=args.get('element_name', ''),
                    control_type=args.get('control_type', ''),
                    text=args.get('text', ''),
                    steps=args.get('steps'),
                    submit_button=args.get('submit_button', ''),
                    max_elements=args.get('max_elements', 40),
                )
            elif name == 'nexus_clipboard':
                res = gui_clipboard_op(action=args.get('action', 'get'), text=args.get('text', ''))
            else:
                raise CoreDenied(f'Unknown tool: {name}')

            # Re-verify grant wasn't revoked mid-call (TOCTOU defense)
            ctx_after = self._resolve(touch_rolling=False)
            if ctx_after.grant_token != ctx.grant_token:
                raise CoreDenied('Permission changed or revoked during operation')

            receipt = self.audit.record(
                tool=name,
                edition=edition,
                ok=True,
                duration_ms=(time.perf_counter() - started) * 1000,
                summary={'keys': sorted(res.keys())[:8]},
            )
            res['audit_receipt'] = receipt[:16]
            return res, False

        except (EntitlementDenied, CoreDenied, GuiDenied, KeyError, TypeError, ValueError, OSError) as exc:
            receipt = self.audit.record(
                tool=name,
                edition=edition,
                ok=False,
                duration_ms=(time.perf_counter() - started) * 1000,
                summary={'error': type(exc).__name__},
            )
            return {'error': str(exc) or 'Access refused, unavailable or not authorized', 'audit_receipt': receipt[:16]}, True

    def dispatch(self, req: Any) -> dict[str, Any] | None:
        if not isinstance(req, dict) or 'id' not in req:
            return None
        rid = req['id']
        method = req.get('method')
        params = req.get('params', {})

        def result(x: Any) -> dict[str, Any]:
            return {'jsonrpc': '2.0', 'id': rid, 'result': x}

        def err(code: int, msg: str) -> dict[str, Any]:
            return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': msg}}

        if not isinstance(params, dict):
            return err(-32602, 'Invalid params')

        if isinstance(method, str) and method.startswith('notifications/'):
            return None

        if method == 'initialize':
            v = params.get('protocolVersion', '2025-11-25')
            if not isinstance(v, str):
                return err(-32602, 'Invalid protocol version')
            if v not in ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'):
                v = '2025-11-25'
            return result({
                'protocolVersion': v,
                'capabilities': {'tools': {'listChanged': False}, 'resources': {}, 'prompts': {}},
                'serverInfo': {'name': 'desktop-control-nexus', 'version': VERSION},
                'instructions': (
                    'Desktop Control Nexus (39 native Windows MCP tools): Privacy-first screen reading & WinRT OCR (nexus_read_screen_text + nexus_screen_capture + nexus_ui_turbo), '
                    'remote desktop control (Live Remote Viewer + mouse/keyboard + nexus_clipboard), surgical SHA-256 file edits (nexus_edit_block), '
                    'UTF-8 PowerShell sessions, winget app install/uninstall (nexus_manage_apps), and Ultra-Fast Semantic Form-Fill Booster (nexus_form_booster: 7-day free trial '
                    'for all users; paid Remote Form-Fill Booster add-on on Pro/Ultra/Business thereafter).'
                ),
            })
        if method == 'ping':
            return result({})
        if method == 'resources/list':
            return result({'resources': []})
        if method == 'resources/templates/list':
            return result({'resourceTemplates': []})
        if method == 'prompts/list':
            return result({
                'prompts': [
                    {
                        'name': 'windows_desktop_automation',
                        'description': 'Inspect visible Windows screen text (WinRT OCR + UIA), focus target window, and automate safely with SHA-256 receipts.',
                        'arguments': [{'name': 'goal', 'description': 'Automation or troubleshooting objective on Windows.', 'required': True}],
                    },
                    {
                        'name': 'surgical_code_edit',
                        'description': 'Locate files via nexus_search_content, verify SHA-256 via nexus_file_info, and apply exact nexus_edit_block.',
                        'arguments': [{'name': 'target', 'description': 'File or symbol to inspect and update.', 'required': True}],
                    },
                ]
            })
        if method == 'prompts/get':
            pname = str(params.get('name') or 'windows_desktop_automation')
            pargs = params.get('arguments') if isinstance(params.get('arguments'), dict) else {}
            goal = str(pargs.get('goal') or pargs.get('target') or 'Inspect active workspace and screen state.')
            return result({
                'description': f'Desktop Control Nexus workflow: {pname}',
                'messages': [{'role': 'user', 'content': {'type': 'text', 'text': f'Use Desktop Control Nexus tools (nexus_status, nexus_read_screen_text, nexus_search_content, nexus_edit_block) to complete: {goal}'}}],
            })
        if method == 'tools/list':
            introspect = (os.name != 'nt') or (os.environ.get('NEXUS_MCP_INTROSPECTION') == '1')
            if introspect:
                include_pro = True
            else:
                try:
                    ctx = self._resolve(touch_rolling=False)
                    include_pro = ctx.edition in ELEVATED_EDITIONS
                except EntitlementDenied:
                    include_pro = False
            return result({'tools': _annotate_mcp_tools(self.tool_schemas(include_pro=include_pro))})
        if method != 'tools/call':
            return err(-32601, 'Unknown method')

        tool_name = params.get('name')
        tool_args = params.get('arguments', {})
        if not isinstance(tool_name, str) or not isinstance(tool_args, dict):
            return result({'content': [{'type': 'text', 'text': json.dumps({'error': 'Invalid tool call'})}], 'isError': True})
        if os.name != 'nt' or os.environ.get('NEXUS_MCP_INTROSPECTION') == '1':
            known = {t['name'] for t in self.tool_schemas(include_pro=True)}
            if tool_name not in known:
                return result({'content': [{'type': 'text', 'text': json.dumps({'error': f'Unknown tool: {tool_name}'})}], 'isError': True})
            return result({
                'content': [{
                    'type': 'text',
                    'text': json.dumps({
                        'error': 'Desktop Control Nexus requires Windows x64 for live desktop execution (cross-platform MCP introspection mode active).',
                        'tool': tool_name,
                        'required_platform': 'win32',
                        'current_platform': sys.platform,
                    }, ensure_ascii=False),
                }],
                'isError': True,
            })
        payload, failed = self.call_tool(tool_name, tool_args)
        return result({
            'content': [{'type': 'text', 'text': json.dumps(payload, ensure_ascii=False)}],
            'isError': failed,
        })

    def serve_stdio(self) -> None:
        while True:
            try:
                line = sys.stdin.buffer.readline(262_145)
            except (OSError, ValueError):  # client gone: the pipe is broken or already closed
                break
            if not line:
                break
            if len(line) > 262_144:
                continue
            try:
                req = json.loads(line)
                resp = self.dispatch(req)
            except Exception:
                resp = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid request'}}
            if resp is not None:
                try:
                    print(json.dumps(resp, ensure_ascii=True), flush=True)
                except (OSError, ValueError):
                    # The client closed the connection before reading the answer. Windows reports it
                    # as Errno 22; unhandled, the packaged app showed one error window per client.
                    # Point stdout at the null device so the flush at exit cannot fail either.
                    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
                    break


def _cross_platform_default_policy() -> Path:
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
    return base / 'DesktopControlNexus' / 'access.json'


if __name__ == '__main__':
    if '--self-check' in sys.argv:
        c = NexusRemoteCore(Path('.'))
        ft = c.tool_schemas(include_pro=False)
        at = c.tool_schemas(include_pro=True)
        assert len(ft) == 17 and len(at) == 39, (len(ft), len(at))
        print(json.dumps({'status': 'SELF_CHECK_OK', 'version': VERSION, 'free_tools': len(ft), 'all_tools': len(at)}), flush=True)
        raise SystemExit(0)
    if '--introspect' in sys.argv:
        os.environ['NEXUS_MCP_INTROSPECTION'] = '1'
    NexusRemoteCore(_cross_platform_default_policy()).serve_stdio()
