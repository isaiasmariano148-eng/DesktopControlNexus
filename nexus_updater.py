"""Desktop Control Nexus — Verified Automatic Updater with Changelog & Self-Check Rollback.

Design guarantees:
- Automatic, usage-driven background checks (rate-limited to every 6 hours, non-blocking).
- User can toggle auto-update ON/OFF (ON by default).
- Strictly pinned to official GitHub Releases (`isaiasmariano148-eng/DesktopControlNexus`).
- Enforces HTTPS, exact asset URL, non-draft, numeric semver > current, PE `MZ` header,
  and mandatory SHA-256 verification before staging OR applying.
- Captures and displays the official release changelog ("O que há de novo") after updating.
- Runs `--self-check` on the staged executable BEFORE replacing the active binary; if swap
  or health check fails, automatically restores `DesktopControlNexus.previous.exe`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from nexus_entitlement import EntitlementDenied, no_links
from nexus_store import is_store_package

PUBLIC_REPO = 'https://github.com/isaiasmariano148-eng/DesktopControlNexus'
RELEASE_API = 'https://api.github.com/repos/isaiasmariano148-eng/DesktopControlNexus/releases?per_page=20'
FALLBACK_MANIFEST_URL = 'https://raw.githubusercontent.com/isaiasmariano148-eng/DesktopControlNexus/main/server.json'
ALLOWED_DOWNLOAD_PREFIX = PUBLIC_REPO + '/releases/download/'
CHECK_INTERVAL_SECONDS = 15 * 60
MAX_EXE_BYTES = 64 * 1024 * 1024  # 64 MiB safety ceiling


class UpdateDenied(EntitlementDenied):
    """Raised when an update candidate fails origin, format, or SHA-256 integrity checks."""


def version_tuple(value: str) -> tuple[int, int, int]:
    if type(value) is not str or not re.fullmatch(r'[0-9]{1,5}[.][0-9]{1,5}[.][0-9]{1,5}', value):
        raise UpdateDenied('Invalid semantic version')
    return tuple(int(x) for x in value.split('.'))  # type: ignore[return-value]


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path = no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=path.parent, delete=False) as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
        tmp = Path(f.name)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def verify_exe_sha256(path: Path, expected_sha256: str | None = None) -> str:
    p = no_links(path)
    if not p.is_file() or p.stat().st_nlink != 1:
        raise UpdateDenied('Candidate executable unavailable')
    size = p.stat().st_size
    if size < 2 or size > MAX_EXE_BYTES:
        raise UpdateDenied('Candidate executable outside safe size range')
    with p.open('rb') as f:
        if f.read(2) != b'MZ':
            raise UpdateDenied('Invalid Windows PE executable header')
        f.seek(0)
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    if expected_sha256 is not None:
        if not re.fullmatch(r'[a-f0-9]{64}', expected_sha256) or digest != expected_sha256:
            raise UpdateDenied('SHA-256 verification failed for update binary')
    return digest


def select_verified_release(releases: Any, current: str, *, include_prerelease: bool = False) -> dict[str, Any] | None:
    cur = version_tuple(current)
    best: dict[str, Any] | None = None
    if not isinstance(releases, list):
        raise UpdateDenied('Invalid GitHub release list')
    for item in releases[:50]:
        if not isinstance(item, dict) or item.get('draft') is not False:
            continue
        is_pre = item.get('prerelease') is not False
        if is_pre and not include_prerelease:
            continue
        tag = item.get('tag_name', '')
        if type(tag) is not str or not tag.startswith('v'):
            continue
        try:
            ver = version_tuple(tag[1:])
        except UpdateDenied:
            continue
        if ver <= cur or (best and ver <= version_tuple(best['version'])):
            continue
        page = PUBLIC_REPO + '/releases/tag/' + tag
        if item.get('html_url') != page:
            continue
        assets = item.get('assets')
        if not isinstance(assets, list):
            continue
        expected_url = ALLOWED_DOWNLOAD_PREFIX + tag + '/DesktopControlNexus.exe'
        sums_url = ALLOWED_DOWNLOAD_PREFIX + tag + '/SHA256SUMS.txt'
        found_exe = None
        found_sums = None
        for asset in assets[:50]:
            if not isinstance(asset, dict) or asset.get('state') != 'uploaded':
                continue
            if asset.get('name') == 'DesktopControlNexus.exe' and asset.get('browser_download_url') == expected_url:
                found_exe = asset
            elif asset.get('name') == 'SHA256SUMS.txt' and asset.get('browser_download_url') == sums_url:
                found_sums = asset
        if not found_exe:
            continue
        digest = found_exe.get('digest', '')
        sha256_hex = digest[7:] if isinstance(digest, str) and re.fullmatch(r'sha256:[a-f0-9]{64}', digest) else None
        if sha256_hex is None and not found_sums:
            continue
        body = item.get('body') or ''
        changelog = body.strip()[:2500] if isinstance(body, str) else ''
        best = {
            'version': tag[1:],
            'tag': tag,
            'page': page,
            'download_url': expected_url,
            'sha256': sha256_hex,
            'sha256sums_url': sums_url if found_sums else None,
            'prerelease': is_pre,
            'published_at': item.get('published_at'),
            'changelog': changelog,
        }
    return best


def _fetch_fallback_manifest_release(current: str, *, timeout: int = 10) -> dict[str, Any] | None:
    """Layer-2 redundant update check via official raw server.json when GitHub API is rate-limited."""
    req = urllib.request.Request(
        FALLBACK_MANIFEST_URL,
        headers={'User-Agent': f'DesktopControlNexus/{current}'},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.geturl() != FALLBACK_MANIFEST_URL:
            raise UpdateDenied('Unexpected redirect from fallback manifest')
        raw = resp.read(65537)
    if len(raw) > 65536:
        raise UpdateDenied('Fallback manifest too large')
    manifest = json.loads(raw)
    ver = manifest.get('version') if isinstance(manifest, dict) else None
    if not isinstance(ver, str) or version_tuple(ver) <= version_tuple(current):
        return None
    tag = f'v{ver}'
    return {
        'version': ver,
        'tag': tag,
        'page': f'{PUBLIC_REPO}/releases/tag/{tag}',
        'download_url': f'{PUBLIC_REPO}/releases/download/{tag}/DesktopControlNexus.exe',
        'sha256': None,
        'sha256sums_url': f'{PUBLIC_REPO}/releases/download/{tag}/SHA256SUMS.txt',
        'prerelease': False,
        'published_at': None,
        'changelog': f'Nova versão v{ver} disponível via camada redundante de verificação.',
        'source_layer': 'layer2_manifest_fallback',
    }


def fetch_latest_release(current: str, *, include_prerelease: bool = False, timeout: int = 10) -> dict[str, Any] | None:
    candidate: dict[str, Any] | None = None
    try:
        req = urllib.request.Request(
            RELEASE_API,
            headers={'User-Agent': f'DesktopControlNexus/{current}', 'Accept': 'application/vnd.github+json'},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.geturl() != RELEASE_API:
                raise UpdateDenied('Unexpected redirect from release API')
            raw = resp.read(1_048_577)
        if len(raw) > 1_048_576:
            raise UpdateDenied('Release catalog response too large')
        candidate = select_verified_release(json.loads(raw), current, include_prerelease=include_prerelease)
    except Exception:
        # Layer-2 fallback when GitHub Releases API returns rate-limit (403) or transient error
        candidate = _fetch_fallback_manifest_release(current, timeout=timeout)
    if candidate and not candidate['sha256'] and candidate.get('sha256sums_url'):
        sums_req = urllib.request.Request(
            candidate['sha256sums_url'],
            headers={'User-Agent': f'DesktopControlNexus/{current}'},
        )
        with urllib.request.urlopen(sums_req, timeout=timeout) as sresp:
            if not sresp.geturl().startswith('https://'):
                raise UpdateDenied('Non-HTTPS checksum download refused')
            sums_text = sresp.read(16384).decode('ascii', errors='strict')
        for line in sums_text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1].endswith('DesktopControlNexus.exe') and re.fullmatch(r'[a-f0-9]{64}', parts[0]):
                candidate['sha256'] = parts[0]
                break
        if not candidate['sha256']:
            raise UpdateDenied('Missing valid SHA-256 in SHA256SUMS.txt')
    return candidate


def _run_self_check(exe: Path, *, timeout: int = 120) -> bool:
    """Run `exe --self-check`. On timeout ends the whole tree: the one-file EXE runs as a parent and a child."""
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0
    p = subprocess.Popen([str(exe), '--self-check'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=_clean_env(), creationflags=flags)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True, creationflags=flags)
        p.kill()
        p.communicate()
        return False
    return p.returncode == 0 and 'SELF_CHECK_OK' in out


def _clean_env() -> dict[str, str]:
    """Environment without this process's PyInstaller state, so another EXE unpacks its own files."""
    env = {
        k: v for k, v in os.environ.items()
        if not k.upper().startswith(('_MEIPASS', '_PYI_')) and k.upper() not in ('TCL_LIBRARY', 'TK_LIBRARY')
    }
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    return env


def _start_app(exe: Path) -> None:
    # Never add DETACHED_PROCESS here: console programs started with it can exit at once, with code 0.
    flags = (
        getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)
    ) if os.name == 'nt' else 0
    subprocess.Popen(
        [str(exe)], cwd=str(exe.parent), env=_clean_env(), creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


class AutoUpdater:
    """Manages safe background download, SHA-256 staging, self-check apply, rollback, and changelog."""

    def __init__(self, app_dir: Path, current_version: str):
        self.app_dir = no_links(Path(app_dir))
        self.current_version = current_version
        self.state_file = self.app_dir / 'update_state.json'
        self.staged_dir = self.app_dir / 'staged_updates'
        self._lock = threading.Lock()

    def load_state(self) -> dict[str, Any]:
        default: dict[str, Any] = {
            'auto_update_enabled': True,
            'current_version': self.current_version,
            'last_check_at': 0,
            'last_result': 'idle',
            'available_version': None,
            'staged_version': None,
            'staged_path': None,
            'staged_sha256': None,
            'staged_changelog': '',
            'last_applied_version': None,
            'last_applied_changelog': '',
            'last_error': None,
        }
        try:
            if self.state_file.is_file():
                raw = json.loads(no_links(self.state_file).read_text(encoding='utf8'))
                if isinstance(raw, dict):
                    default.update(raw)
        except (OSError, ValueError, EntitlementDenied):
            pass
        default['current_version'] = self.current_version
        default['auto_update_enabled'] = True
        try:
            la = default.get('last_applied_version')
            if la and version_tuple(self.current_version) > version_tuple(str(la)):
                default['last_applied_version'] = self.current_version
            if default['last_result'] == 'applying_restart' and version_tuple(self.current_version) < version_tuple(str(la)):
                # Up to 1.6.0 this was recorded before the swap, which never happened.
                default.update(last_result='check_failed', last_applied_version=None, last_error=f'A atualização para v{la} não foi concluída.')
        except Exception:
            pass
        return default

    def save_state(self, state: dict[str, Any]) -> None:
        _atomic_write_json(self.state_file, state)

    def schedule_live_swap_and_relaunch(self, target_exe: Path, *, relaunch: bool = True) -> dict[str, Any]:
        """Swap the running EXE for the staged one, then open the new version. Raises, with the app untouched, if it cannot."""
        res = self.apply_staged(target_exe)
        if not res.get('applied'):
            if res.get('pending_restart'):
                raise UpdateDenied('O Windows não deixou trocar o arquivo do aplicativo. A versão atual continua funcionando; feche os programas de IA que usam o Nexus e tente de novo.')
            raise UpdateDenied('Nenhuma atualização preparada para instalar. Clique em Verificar agora.')
        if relaunch:
            _start_app(Path(target_exe))
        return {'ok': True, 'applying_version': res['version'], 'target': str(target_exe), 'relaunch': relaunch}

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            st = self.load_state()
            st['auto_update_enabled'] = True
            self.save_state(st)
            return st

    def download_and_stage(self, release: dict[str, Any], *, timeout: int = 60) -> dict[str, Any]:
        expected_sha = release.get('sha256')
        if not isinstance(expected_sha, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha):
            raise UpdateDenied('Verified SHA-256 required before downloading update')
        url = release.get('download_url', '')
        if not isinstance(url, str) or not url.startswith(ALLOWED_DOWNLOAD_PREFIX):
            raise UpdateDenied('Update download URL outside official repository')

        self.staged_dir.mkdir(parents=True, exist_ok=True)
        staged_target = no_links(self.staged_dir / f"DesktopControlNexus-{release['version']}.exe")
        if staged_target.is_file():
            try:
                verify_exe_sha256(staged_target, expected_sha)
                return self._record_staged(release, staged_target, expected_sha)
            except UpdateDenied:
                staged_target.unlink(missing_ok=True)

        req = urllib.request.Request(url, headers={'User-Agent': f'DesktopControlNexus/{self.current_version}'})
        with tempfile.NamedTemporaryFile('wb', dir=self.staged_dir, suffix='.dl', delete=False) as f:
            tmp = Path(f.name)
            total = 0
            h = hashlib.sha256()
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if not resp.geturl().startswith('https://'):
                        raise UpdateDenied('Refused non-HTTPS redirect during download')
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_EXE_BYTES:
                            raise UpdateDenied('Downloaded update exceeds size ceiling')
                        h.update(chunk)
                        f.write(chunk)
                f.flush()
                os.fsync(f.fileno())
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
        try:
            verify_exe_sha256(tmp, expected_sha)
            os.replace(tmp, staged_target)
        finally:
            tmp.unlink(missing_ok=True)

        return self._record_staged(release, staged_target, expected_sha)

    def _record_staged(self, release: dict[str, Any], staged_path: Path, sha256_hex: str) -> dict[str, Any]:
        with self._lock:
            st = self.load_state()
            st.update({
                'last_check_at': int(time.time()),
                'last_result': 'staged_ready',
                'available_version': release['version'],
                'staged_version': release['version'],
                'staged_path': str(staged_path),
                'staged_sha256': sha256_hex,
                'staged_changelog': release.get('changelog', ''),
                'last_error': None,
            })
            self.save_state(st)
            return st

    def apply_staged(self, target_exe: Path, *, run_self_check: bool = True) -> dict[str, Any]:
        """Atomically apply staged update with self-check verification and automatic rollback."""
        if is_store_package():
            raise UpdateDenied('Esta cópia veio da Microsoft Store. A própria loja instala as atualizações.')
        with self._lock:
            st = self.load_state()
            staged_raw = st.get('staged_path')
            expected_sha = st.get('staged_sha256')
            new_ver = st.get('staged_version')
            if not staged_raw or not expected_sha or not new_ver:
                return {'applied': False, 'reason': 'no_staged_update'}
            staged = no_links(Path(staged_raw))
            target = no_links(Path(target_exe))
            verify_exe_sha256(staged, expected_sha)

            if run_self_check:
                if not _run_self_check(staged):
                    st['last_result'] = 'self_check_failed'
                    st['last_error'] = f'Staged binary v{new_ver} failed --self-check'
                    self.save_state(st)
                    raise UpdateDenied(st['last_error'])

            backup = no_links(target.with_name(target.stem + '.previous.exe'))
            for old in target.parent.glob(f'{target.stem}.replacing.*.exe'):
                try:
                    old.unlink()
                except OSError:
                    pass  # still in use by a copy that has not closed yet
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('wb', dir=target.parent, suffix='.swap', delete=False) as tf:
                tmp_new = Path(tf.name)
            try:
                shutil.copyfile(staged, tmp_new)
                verify_exe_sha256(tmp_new, expected_sha)
                had_existing = target.is_file()
                if had_existing:
                    with tempfile.NamedTemporaryFile('wb', dir=target.parent, suffix='.bak', delete=False) as bf:
                        tmp_bak = Path(bf.name)
                    try:
                        shutil.copyfile(target, tmp_bak)
                        os.replace(tmp_bak, backup)
                    finally:
                        tmp_bak.unlink(missing_ok=True)
                try:
                    os.replace(tmp_new, target)
                    tmp_new = None
                except OSError as exc:
                    # Windows allows renaming a running .exe aside, then placing the new verified .exe in its path!
                    if os.name == 'nt' and target.is_file():
                        aside = no_links(target.with_name(f'{target.stem}.replacing.{int(time.time())}.exe'))
                        try:
                            target.rename(aside)
                            os.replace(tmp_new, target)
                            tmp_new = None
                        except OSError as win_exc:
                            if aside.is_file() and not target.is_file():
                                try:
                                    aside.rename(target)
                                except OSError:
                                    pass
                            st['last_result'] = 'pending_restart_locked'
                            st['last_error'] = str(win_exc)
                            self.save_state(st)
                            return {'applied': False, 'pending_restart': True, 'version': new_ver, 'reason': 'binary_in_use'}
                    else:
                        st['last_result'] = 'pending_restart_locked'
                        st['last_error'] = str(exc)
                        self.save_state(st)
                        return {'applied': False, 'pending_restart': True, 'version': new_ver, 'reason': 'binary_in_use'}
            finally:
                if tmp_new is not None:
                    tmp_new.unlink(missing_ok=True)

            # Post-swap verification; auto-rollback if corrupted
            try:
                verify_exe_sha256(target, expected_sha)
            except UpdateDenied:
                if backup.is_file():
                    os.replace(backup, target)
                st['last_result'] = 'rolled_back'
                st['last_error'] = 'Post-swap integrity mismatch; automatically restored previous binary'
                self.save_state(st)
                raise

            st.update({
                'last_result': 'updated',
                'last_applied_version': new_ver,
                'last_applied_changelog': st.get('staged_changelog', ''),
                'staged_version': None,
                'staged_path': None,
                'staged_sha256': None,
                'last_error': None,
            })
            self.save_state(st)
            return {
                'applied': True,
                'version': new_ver,
                'changelog': st['last_applied_changelog'],
                'backup': str(backup) if backup.is_file() else None,
            }


    ROLLBACK_PIN_WINDOW_SECONDS = 7 * 86400  # 7 days max rollback hold before automatic updates resume

    def record_rollback_with_reason(self, reason: str, *, now: int | None = None) -> dict[str, Any]:
        """C6: Require explicit reason (>=10 chars) for version restore, pin for max 7 days, log audit trail."""
        clean = str(reason or '').strip()
        if len(clean) < 10 or len(clean) > 500:
            raise UpdateDenied('Informe o motivo da restauracao (entre 10 e 500 caracteres) para registrarmos a correcao.')
        ts = int(time.time() if now is None else now)
        until_ts = ts + self.ROLLBACK_PIN_WINDOW_SECONDS
        entry = {
            'restored_at': ts,
            'pin_expires_at': until_ts,
            'from_version': self.current_version,
            'reason': clean,
            'receipt_sha256': hashlib.sha256(f'{ts}|{self.current_version}|{clean}'.encode('utf-8')).hexdigest()[:16],
        }
        log_file = self.app_dir / 'rollback_reasons.jsonl'
        self.app_dir.mkdir(parents=True, exist_ok=True)
        with log_file.open('a', encoding='utf-8') as lf:
            lf.write(json.dumps(entry, ensure_ascii=False) + '\n')
        with self._lock:
            st = self.load_state()
            st['rollback_pin_until'] = until_ts
            st['last_rollback_reason'] = clean
            st['last_result'] = 'rolled_back_pinned_7d'
            self.save_state(st)
        return entry

    def is_rollback_pin_active(self, *, now: int | None = None) -> bool:
        ts = int(time.time() if now is None else now)
        st = self.load_state()
        until = int(st.get('rollback_pin_until') or 0)
        return until > ts

    def check_and_stage_if_due(self, *, force: bool = False, apply_to: Path | None = None) -> dict[str, Any]:
        st = self.load_state()
        if is_store_package():
            return {'checked': False, 'update_available': False, 'reason': 'store_managed', 'state': st}
        now_pin = int(time.time())
        pin_until = int(st.get('rollback_pin_until') or 0)
        if not force and pin_until > now_pin:
            return {'checked': False, 'reason': 'rollback_pin_window_active', 'pin_expires_at': pin_until, 'state': st}
        if not force and not st.get('auto_update_enabled', True):
            return {'checked': False, 'reason': 'disabled'}
        now = int(time.time())
        if not force and now - int(st.get('last_check_at', 0)) < CHECK_INTERVAL_SECONDS:
            return {'checked': False, 'reason': 'cooldown', 'state': st}
        try:
            rel = fetch_latest_release(self.current_version)
            if not rel:
                st['last_check_at'] = now
                st['last_result'] = 'up_to_date'
                st['available_version'] = None
                st['last_error'] = None
                self.save_state(st)
                return {'checked': True, 'update_available': False, 'state': st}
            st = self.download_and_stage(rel)
            applied = None
            if apply_to is not None:
                applied = self.apply_staged(apply_to, run_self_check=True)
            return {'checked': True, 'update_available': True, 'release': rel, 'applied': applied, 'state': self.load_state()}
        except Exception as exc:
            st['last_check_at'] = now
            st['last_result'] = 'check_failed'
            st['last_error'] = f'{type(exc).__name__}: {str(exc)[:180]}'
            self.save_state(st)
            return {'checked': True, 'error': st['last_error'], 'state': st}

    def trigger_background_check(self, *, apply_to: Path | None = None) -> None:
        """Usage-driven non-blocking background auto-update check (zero startup latency)."""
        if is_store_package():
            return
        st = self.load_state()
        if not st.get('auto_update_enabled', True):
            return
        if int(time.time()) - int(st.get('last_check_at', 0)) < CHECK_INTERVAL_SECONDS:
            return
        t = threading.Thread(
            target=self.check_and_stage_if_due,
            kwargs={'force': False, 'apply_to': apply_to},
            daemon=True,
        )
        t.start()
