"""Paid plan on this PC: device authorization, automatic renewal and real cancellation.

The license server signs a receipt for each authorized PC. A copied license file does nothing on a PC
without its own receipt. The receipt lasts 14 days, so the plan keeps working offline for that long.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import platform
import threading
import time
from pathlib import Path
from typing import Any

from nexus_license_ed import verify_ed25519_record

PLAN_API = 'https://dcn-licencas.vercel.app/api/'
REFRESH_SECONDS = 12 * 3600
RETRY_SECONDS = 300
LOOKING_SECONDS = 60  # the person is on My plan or has just paid
_busy = threading.Lock()
_writing = threading.Lock()


@functools.lru_cache(maxsize=1)
def _machine_id() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography', 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            return str(winreg.QueryValueEx(k, 'MachineGuid')[0])
    except Exception:
        return platform.node() or 'unknown'


def device_hash() -> str:
    return hashlib.sha256(((os.environ.get('NEXUS_TEST_MACHINE_ID') or _machine_id()) + '|dcn-devices-v1').encode('utf8')).hexdigest()


@functools.lru_cache(maxsize=32)
def _signed(text: str) -> bool:
    return verify_ed25519_record(json.loads(text))


def signed(record: dict[str, Any]) -> bool:
    """Same check as verify_ed25519_record, remembered: it runs on every tool call."""
    return _signed(json.dumps(record, sort_keys=True))


def pack(record: dict[str, Any]) -> str:
    raw = json.dumps(record, ensure_ascii=False, separators=(',', ':')).encode('utf8')
    return 'NXL1.' + base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def unpack(code: str) -> dict[str, Any]:
    code = code.strip().removeprefix('NXL1.')
    record = json.loads(base64.urlsafe_b64decode(code + '=' * (-len(code) % 4)).decode('utf8'))
    if not isinstance(record, dict) or not isinstance(record.get('license'), dict):
        raise ValueError('not a license')
    return record


def _patient(work: Any) -> Any:
    """Windows refuses to open or replace a file for the instant another thread or process has it: try again for up to 2 s."""
    end = time.monotonic() + 2
    while True:
        try:
            return work()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.005)


def read_file(path: Path) -> str:
    return _patient(lambda: path.read_text(encoding='utf8'))


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(read_file(path))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
    with _writing:
        _patient(lambda: os.replace(tmp, path))


def call(route: str, body: dict[str, Any], timeout: int = 15) -> tuple[int, dict[str, Any]]:
    """(0, {}) when the server cannot be reached."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(PLAN_API + route, data=json.dumps(body).encode('utf8'),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf8') or '{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf8') or '{}')
        except Exception:
            return e.code, {}
    except Exception:
        return 0, {}


def devices(record: dict[str, Any], action: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    return call('computadores', {'license': pack(record), 'action': action, 'device_hash': device_hash(), 'name': (platform.node() or 'PC')[:40], **extra})


def receipt_ok(app_dir: Path, account_id: str, now: int | None = None) -> bool:
    rec = _read(app_dir / 'license_device.json')
    body = rec.get('license') or {}
    return (body.get('kind') == 'dcn_device' and body.get('account_id') == account_id and body.get('device_hash') == device_hash()
            and int(body.get('expires_at') or 0) > (time.time() if now is None else now) and signed(rec))


def save(app_dir: Path, record: dict[str, Any], receipt: dict[str, Any] | None = None) -> None:
    if receipt:
        _write(app_dir / 'license_device.json', receipt)
    _write(app_dir / 'license.json', record)


def forget(app_dir: Path) -> None:
    for name in ('license.json', 'license_device.json', 'license_state.json', 'license_cancel.json'):
        (app_dir / name).unlink(missing_ok=True)


def state(app_dir: Path) -> dict[str, Any]:
    return _read(app_dir / 'license_state.json')


def _take(app_dir: Path, record: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """Keep the newest license of the same account that the server sent."""
    try:
        new = unpack(str(answer.get('code') or ''))
    except Exception:
        return record
    if new['license'].get('account_id') != record['license'].get('account_id') or not signed(new):
        return record
    if new != record and int(new['license'].get('expires_at') or 0) > 1:
        save(app_dir, new)
        return new
    return record


def subscription(app_dir: Path, action: str, addon: str = '') -> tuple[int, dict[str, Any]]:
    """status | cancel | resume on the payment company, through the license server. With addon, only that add-on."""
    record = _read(app_dir / 'license.json')
    status, answer = call('assinatura', {'license': pack(record), 'action': action, **({'addon': addon} if addon else {})})
    if status == 200:
        _take(app_dir, record, answer)
        _write(app_dir / 'license_state.json', {'recurring': True, 'cancel_at_period_end': bool(answer.get('cancel_at_period_end')), 'paid_until': answer.get('paid_until'),
                                                  'addons': answer.get('addons') if isinstance(answer.get('addons'), list) else []})
    elif status == 404 and not addon:
        _write(app_dir / 'license_state.json', {'recurring': False, 'cancel_at_period_end': False})
    return status, answer


def stop_previous(app_dir: Path, previous: dict[str, Any] | None = None) -> str:
    """After another plan was activated: the previous one stops renewing, so nobody pays for two.
    '' nothing to stop | stopped | other (not the same account or not a card subscription) | waiting (tried again at each refresh)."""
    f, new = app_dir / 'license_previous.json', _read(app_dir / 'license.json')
    if previous and previous.get('signature_ed25519') and isinstance(previous.get('license'), dict):
        if previous['license'].get('edition') != (new.get('license') or {}).get('edition'):
            _write(f, previous)
    old = _read(f)
    if not old:
        return ''
    status, _ = call('assinatura', {'license': pack(old), 'action': 'replace', 'by': pack(new)})
    if status not in (200, 404, 409):
        return 'waiting'
    f.unlink(missing_ok=True)
    return 'stopped' if status == 200 else 'other'


def refresh(app_dir: Path) -> str:
    """Renew the license after each payment and keep this PC authorized. Returns what happened to this PC."""
    record = _read(app_dir / 'license.json')
    if not record.get('signature_ed25519') or not isinstance(record.get('license'), dict):
        return 'none'
    stop_previous(app_dir)
    subscription(app_dir, 'status')
    record = _read(app_dir / 'license.json') or record
    status, answer = devices(record, 'register')
    if status == 200 and isinstance(answer.get('receipt'), dict):
        _write(app_dir / 'license_device.json', answer['receipt'])
        return 'ok'
    if status == 403:  # this PC was removed from the plan
        (app_dir / 'license_device.json').unlink(missing_ok=True)
        return str(answer.get('error') or 'refused')
    return 'offline'


def refresh_if_due(app_dir: Path, wait: bool = False) -> None:
    """At most every 12 h; every 5 min while this PC has no valid receipt or the license is over; every minute with wait (My plan open)."""
    record = _read(app_dir / 'license.json')
    if not record.get('signature_ed25519') or not isinstance(record.get('license'), dict):
        return
    if wait and _busy.acquire(timeout=20):  # a check already running: use its result
        _busy.release()
        record = _read(app_dir / 'license.json')
    healthy = int(record['license'].get('expires_at') or 0) > time.time() and receipt_ok(app_dir, str(record['license'].get('account_id')))
    stamp = app_dir / 'license_checked.txt'
    try:
        age = time.time() - stamp.stat().st_mtime
    except OSError:
        age = REFRESH_SECONDS
    if 0 <= age < (LOOKING_SECONDS if wait else REFRESH_SECONDS if healthy else RETRY_SECONDS) or not _busy.acquire(blocking=False):
        return

    def work() -> None:
        try:
            stamp.write_text(refresh(app_dir), encoding='utf8')
        except Exception:
            pass
        finally:
            _busy.release()
    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True).start()
