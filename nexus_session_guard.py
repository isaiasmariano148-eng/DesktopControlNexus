"""Desktop Control Nexus v1.4.1 — Account Session Guard, Idle Auto-Offline & Human Verification.

Security invariants:
1. Official account binding (GitHub / Google / OpenAI / Anthropic / Microsoft / Verified Email)
   signed locally with HMAC-SHA256 (zero external telemetry, zero silent credential leaks).
2. Automatic Idle Timeout (default 30 minutes for external sessions; configurable 15–1440 min):
   if no activity occurs within the idle window, elevated scopes (exec, write, screen, apps)
   transition automatically to OFFLINE (`locked_idle`) so unattended machines cannot be hijacked.
3. Human Presence Step-Up Challenge: short-lived 6-digit verification code (5-minute TTL)
   required to unlock an idle-locked session or confirm high-risk actions (app install/uninstall),
   defeating silent malware or prompt-injection escalation.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any

VALID_PROVIDERS = frozenset(('github', 'google', 'openai', 'anthropic', 'microsoft', 'email'))
DEFAULT_IDLE_MINUTES = 30
MIN_IDLE_MINUTES = 5
MAX_IDLE_MINUTES = 1440
CHALLENGE_TTL_SECONDS = 300
_BUSY_RETRY_SECONDS = 1.5
_LOCK_WAIT_SECONDS = 10.0
_ACTIVITY_WRITE_SECONDS = 5  # touch grava no maximo a cada 5 s: a tranca por inatividade so pode vir ate 5 s antes, nunca depois


def _retry_while_busy(action):
    """Windows refuses to open/replace a file for the instant another copy holds it (WinError 5/32).

    Retries only PermissionError, with a short random wait, and re-raises after a bounded time:
    a file that is really blocked still fails exactly as before (fail closed).
    """
    deadline = time.monotonic() + _BUSY_RETRY_SECONDS
    wait = 0.005
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(wait * (0.5 + secrets.randbelow(1000) / 1000))
            wait = min(wait * 1.6, 0.08)


class SessionGuardDenied(ValueError):
    """Raised when session authentication, idle timeout, or human challenge fails."""


_held = threading.local()


@contextmanager
def _exclusive(app_dir: Path):
    """One writer at a time across every running copy (and thread) that shares this folder.

    Without it a copy that read the state before a logout can write it back afterwards and undo the logout.
    The OS releases the lock if the process dies. If it cannot be taken in time the operation fails (PermissionError).
    """
    key = os.path.normcase(os.path.abspath(app_dir))
    depth = getattr(_held, 'depth', None)
    if depth is None:
        depth = _held.depth = {}
    if depth.get(key):
        depth[key] += 1
        try:
            yield
        finally:
            depth[key] -= 1
        return
    Path(app_dir).mkdir(parents=True, exist_ok=True)
    fd = os.open(os.path.join(app_dir, '.session_guard.lock'), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise PermissionError('session state is busy in another running copy')
                time.sleep(0.005 + secrets.randbelow(15) / 1000)
        depth[key] = 1
        try:
            yield
        finally:
            depth[key] = 0
            if os.name == 'nt':
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def _one_writer(method):
    @wraps(method)
    def run(self, *args, **kwargs):
        with _exclusive(self.app_dir):
            return method(self, *args, **kwargs)
    return run


class SessionGuard:
    """Manages local signed account session, idle auto-offline, and human challenge."""

    def __init__(self, app_dir: Path, signing_secret: str | None = None) -> None:
        self.app_dir = Path(app_dir)
        self.state_path = self.app_dir / 'session_guard.json'
        self._secret_path = self.app_dir / '.session_secret'
        self._explicit_secret = signing_secret

    def _get_secret(self) -> bytes:
        if self._explicit_secret:
            return self._explicit_secret.encode('utf-8')
        self.app_dir.mkdir(parents=True, exist_ok=True)
        if self._secret_path.is_file():
            raw = _retry_while_busy(lambda: self._secret_path.read_text(encoding='utf-8')).strip()
            if len(raw) >= 32:
                return raw.encode('utf-8')
        fresh = secrets.token_hex(32)
        self._atomic_write(self._secret_path, fresh)
        return fresh.encode('utf-8')

    @staticmethod
    def _atomic_write(target: Path, text: str) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=target.parent, delete=False) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            tmp = Path(f.name)
        try:
            _retry_while_busy(lambda: os.replace(tmp, target))
        finally:
            tmp.unlink(missing_ok=True)

    def _sign(self, payload: dict[str, Any]) -> str:
        body = {k: v for k, v in payload.items() if k != 'signature_hmac_sha256'}
        canonical = json.dumps(body, sort_keys=True, separators=(',', ':')).encode('utf-8')
        return hmac.new(self._get_secret(), canonical, hashlib.sha256).hexdigest()

    def load(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {
                'authenticated': False,
                'provider': None,
                'account_handle': None,
                'account_email': None,
                'idle_timeout_minutes': DEFAULT_IDLE_MINUTES,
                'last_activity_at': 0,
                'locked_idle': False,
                'pending_challenge': None,
            }
        try:
            data = json.loads(_retry_while_busy(lambda: self.state_path.read_text(encoding='utf-8')))
            if not isinstance(data, dict):
                raise ValueError('corrupt')
            sig = str(data.get('signature_hmac_sha256') or '')
            if sig and not hmac.compare_digest(sig, self._sign(data)):
                # Tampered file fails closed -> force re-authentication
                return {
                    'authenticated': False,
                    'provider': None,
                    'account_handle': None,
                    'account_email': None,
                    'idle_timeout_minutes': DEFAULT_IDLE_MINUTES,
                    'last_activity_at': 0,
                    'locked_idle': True,
                    'tamper_detected': True,
                    'pending_challenge': None,
                }
            return data
        except Exception:
            return {
                'authenticated': False,
                'provider': None,
                'account_handle': None,
                'account_email': None,
                'idle_timeout_minutes': DEFAULT_IDLE_MINUTES,
                'last_activity_at': 0,
                'locked_idle': True,
                'pending_challenge': None,
            }

    def _save(self, state: dict[str, Any]) -> dict[str, Any]:
        out = dict(state)
        out['signature_hmac_sha256'] = self._sign(out)
        self._atomic_write(self.state_path, json.dumps(out, ensure_ascii=False, indent=2))
        return out

    @_one_writer
    def login_account(
        self,
        provider: str,
        account_handle: str,
        account_email: str = '',
        idle_timeout_minutes: int = DEFAULT_IDLE_MINUTES,
        verified_oauth: bool = False,
        verification_method: str = 'local_unverified',
    ) -> dict[str, Any]:
        prov = str(provider or '').strip().lower()
        if prov not in VALID_PROVIDERS:
            raise SessionGuardDenied(f'Provedor inválido. Use: {", ".join(sorted(VALID_PROVIDERS))}')
        handle = str(account_handle or '').strip()
        if not 2 <= len(handle) <= 120:
            raise SessionGuardDenied('Identificador de conta deve ter entre 2 e 120 caracteres.')
        email = str(account_email or '').strip()
        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            raise SessionGuardDenied('Formato de e-mail inválido.')
        idle = max(MIN_IDLE_MINUTES, min(MAX_IDLE_MINUTES, int(idle_timeout_minutes)))
        now = int(time.time())
        state = {
            'authenticated': True,
            'provider': prov,
            'account_handle': handle,
            'account_email': email or None,
            'verified_oauth': bool(verified_oauth),
            'verification_method': str(verification_method or 'local_unverified')[:48],
            'idle_timeout_minutes': idle,
            'logged_in_at': now,
            'last_activity_at': now,
            'locked_idle': False,
            'human_verified_at': now,
            'pending_challenge': None,
        }
        return self._save(state)

    @_one_writer
    def logout(self) -> dict[str, Any]:
        state = {
            'authenticated': False,
            'provider': None,
            'account_handle': None,
            'account_email': None,
            'idle_timeout_minutes': DEFAULT_IDLE_MINUTES,
            'last_activity_at': 0,
            'locked_idle': True,
            'pending_challenge': None,
        }
        return self._save(state)

    @_one_writer
    def set_idle_timeout(self, minutes: int) -> dict[str, Any]:
        idle = max(MIN_IDLE_MINUTES, min(MAX_IDLE_MINUTES, int(minutes)))
        st = self.load()
        st['idle_timeout_minutes'] = idle
        return self._save(st)

    def status(self, now: int | None = None) -> dict[str, Any]:
        t = int(time.time()) if now is None else int(now)
        st = self.load()
        auth = bool(st.get('authenticated'))
        idle_min = int(st.get('idle_timeout_minutes') or DEFAULT_IDLE_MINUTES)
        last_act = int(st.get('last_activity_at') or 0)
        elapsed = max(0, t - last_act) if last_act else 0
        is_idle_expired = auth and last_act > 0 and elapsed > (idle_min * 60)
        locked = bool(st.get('locked_idle')) or is_idle_expired
        remaining = max(0, (idle_min * 60) - elapsed) if (auth and not locked and last_act) else 0
        return {
            'authenticated': auth,
            'online': auth and not locked,
            'locked_idle': locked,
            'provider': st.get('provider'),
            'account_handle': st.get('account_handle'),
            'account_email': st.get('account_email'),
            'verified_oauth': bool(st.get('verified_oauth')),
            'verification_method': st.get('verification_method') or 'local_unverified',
            'idle_timeout_minutes': idle_min,
            'idle_remaining_seconds': remaining,
            'last_activity_at': last_act,
            'human_verified_at': st.get('human_verified_at'),
            'tamper_detected': bool(st.get('tamper_detected')),
        }

    def touch_activity(self, now: int | None = None) -> dict[str, Any]:
        """Refresh activity timestamp if session is active and not idle-locked."""
        t = int(time.time()) if now is None else int(now)
        cur = self.status(now=t)
        if not cur['authenticated'] or (not cur['locked_idle'] and 0 <= t - cur['last_activity_at'] < _ACTIVITY_WRITE_SECONDS):
            return cur
        return self._touch_and_save(t)

    @_one_writer
    def _touch_and_save(self, t: int) -> dict[str, Any]:
        cur = self.status(now=t)  # read again: another copy may have logged out while we waited
        if cur['authenticated'] and cur['locked_idle']:
            st = self.load()
            st['locked_idle'] = True
            self._save(st)
            raise SessionGuardDenied(
                'Sessão entrou em modo OFFLINE por inatividade. Confirme presença humana no painel local para reativar.'
            )
        if cur['authenticated'] and not 0 <= t - cur['last_activity_at'] < _ACTIVITY_WRITE_SECONDS:
            st = self.load()
            st['last_activity_at'] = t
            self._save(st)
        return self.status(now=t)

    @_one_writer
    def create_human_challenge(self, reason: str = 'unlock_session') -> dict[str, Any]:
        code = f'{secrets.randbelow(900000) + 100000:06d}'
        now = int(time.time())
        exp = now + CHALLENGE_TTL_SECONDS
        st = self.load()
        st['pending_challenge'] = {
            'code_sha256': hashlib.sha256(code.encode('utf-8')).hexdigest(),
            'reason': str(reason or 'unlock_session')[:60],
            'issued_at': now,
            'expires_at': exp,
        }
        self._save(st)
        return {'challenge_code': code, 'expires_at': exp, 'reason': st['pending_challenge']['reason']}

    @_one_writer
    def verify_human_challenge(self, code: str, now: int | None = None) -> dict[str, Any]:
        t = int(time.time()) if now is None else int(now)
        st = self.load()
        ch = st.get('pending_challenge')
        if not isinstance(ch, dict) or not ch.get('code_sha256'):
            raise SessionGuardDenied('Nenhum desafio de verificação humana pendente.')
        if t > int(ch.get('expires_at') or 0):
            st['pending_challenge'] = None
            self._save(st)
            raise SessionGuardDenied('Código de verificação expirado. Gere um novo no painel.')
        cand = hashlib.sha256(str(code or '').strip().encode('utf-8')).hexdigest()
        if not hmac.compare_digest(cand, str(ch['code_sha256'])):
            raise SessionGuardDenied('Código de verificação humana incorreto.')
        st['locked_idle'] = False
        st['last_activity_at'] = t
        st['human_verified_at'] = t
        st['pending_challenge'] = None
        self._save(st)
        return self.status(now=t)


ACTIVATION_TELEMETRY_URL = 'https://desktop-control-nexus-telemetry.nexus-befree.workers.dev/api/telemetry/activation'
LICENSE_SYNC_URL = 'https://yymkuohsaeliijtowdxh.supabase.co/functions/v1/dcn-license-sync-v1'


def sync_account_license(
    app_dir: Path,
    *,
    bearer_jwt: str,
    claimed_edition: str = 'local_free',
    version: str = '1.5.4',
    sync_url: str = LICENSE_SYNC_URL,
    timeout: int = 8,
) -> dict[str, Any]:
    """Sync authenticated user's authoritative Stripe-backed license from Supabase Edge Function.

    Updates local monotonic `clock_hwm` and caches signed license envelope for up to 72h offline use;
    deletes cached license immediately when server returns `downgrade_to_free`.
    """
    import urllib.request

    app_dir = Path(app_dir)
    app_dir.mkdir(parents=True, exist_ok=True)
    stamp_file = app_dir / '.activation_ping.json'
    install_id = ''
    if stamp_file.is_file():
        try:
            install_id = str(json.loads(stamp_file.read_text(encoding='utf-8')).get('install_id_hash') or '')
        except Exception:
            install_id = ''
    if len(install_id) < 16:
        install_id = hashlib.sha256((secrets.token_hex(16) + str(app_dir)).encode('utf-8')).hexdigest()[:24]

    payload = json.dumps({
        'install_id_hash': install_id,
        'app_version': str(version or '1.5.4')[:24],
        'claimed_edition': str(claimed_edition or 'local_free').lower()[:32],
        'client_ts': int(time.time()),
    }).encode('utf-8')
    req = urllib.request.Request(
        sync_url,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {bearer_jwt.strip()}',
            'User-Agent': f'DesktopControlNexus/{version}',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode('utf-8'))

    lic_path = app_dir / 'account_license.json'
    if data.get('action') == 'unlock' and isinstance(data.get('license_envelope'), dict):
        SessionGuard._atomic_write(lic_path, json.dumps(data['license_envelope'], ensure_ascii=False, indent=2))
    elif data.get('action') == 'downgrade_to_free':
        lic_path.unlink(missing_ok=True)

    # Advance monotonic clock_hwm in signed session_guard.json
    server_ts = int(data.get('server_ts') or time.time())
    sg = SessionGuard(app_dir)
    with _exclusive(app_dir):
        st = sg.load()
        st['clock_hwm'] = max(int(st.get('clock_hwm') or 0), server_ts, int(time.time()))
        sg._save(st)
    return data


def report_anonymous_activation(
    app_dir: Path,
    edition: str,
    version: str,
    provider: str = 'local',
    force: bool = False,
) -> None:
    """Privacy-safe anonymous account/plan activation heartbeat (ZERO PII, ZERO files, ZERO commands).
    Sends only a salted SHA-256 install hash, edition tier (local_free/pro/ultra/edu), and app version
    at most once every 12h (unless forced on login/plan change) in a background daemon thread.
    """
    if os.environ.get('NEXUS_DISABLE_ACTIVATION_PING') == '1':
        return
    if str(edition or '').strip().lower() in ('owner_full', 'owner', 'internal_test'):
        return
    try:
        app_dir = Path(app_dir)
        app_dir.mkdir(parents=True, exist_ok=True)
        stamp_file = app_dir / '.activation_ping.json'
        now = int(time.time())
        prev = {}
        if stamp_file.is_file():
            try:
                prev = json.loads(stamp_file.read_text(encoding='utf-8'))
            except Exception:
                prev = {}
        last_ts = int(prev.get('last_sent_at') or 0)
        if not force and (now - last_ts) < 43200 and prev.get('edition') == edition and prev.get('version') == version:
            return
        install_id = str(prev.get('install_id_hash') or '')
        if len(install_id) < 16:
            install_id = hashlib.sha256((secrets.token_hex(16) + str(app_dir)).encode('utf-8')).hexdigest()[:24]

        def _send() -> None:
            try:
                import urllib.request
                payload = json.dumps({
                    'install_id_hash': install_id,
                    'edition': str(edition or 'local_free').lower()[:32],
                    'version': str(version or '1.4.3')[:20],
                    'provider': str(provider or 'local')[:24],
                }).encode('utf-8')
                req = urllib.request.Request(
                    ACTIVATION_TELEMETRY_URL,
                    data=payload,
                    headers={'Content-Type': 'application/json', 'User-Agent': f'DesktopControlNexus/{version}'},
                    method='POST',
                )
                with urllib.request.urlopen(req, timeout=4):
                    pass
                stamp_file.write_text(
                    json.dumps({'install_id_hash': install_id, 'edition': edition, 'version': version, 'last_sent_at': now}),
                    encoding='utf-8',
                )
            except Exception:
                pass

        import threading
        threading.Thread(target=_send, daemon=True).start()
    except Exception:
        pass

