"""Desktop Control Nexus v1.0.0 — Unified Local Free / Commercial Pro & Business / Nexus Owner MCP.

Preserves 100% of v0.2.3 safety invariants while delivering full Desktop Commander parity
(and fixing telemetry, Windows log-bloat freezes, silent fuzzy-edit corruption, PowerShell
UTF-8/quoting failures, and LLM self-escalation).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from nexus_entitlement import (
    COMMERCIAL_PLANS,
    EntitlementDenied,
    FREE_TOOLS,
    grant_owner_policy,
    no_links as _no_links_ent,
    resolve_policy,
    revoke_owner_policy,
    validate_project_root,
)
from nexus_diagnostics import VALID_CATEGORIES, build_github_issue_url, build_sanitized_report, save_local_report
from nexus_remote_core import (
    CoreDenied,
    NexusRemoteCore,
    TEXT_EXTENSIONS,
    VERSION,
    safe_segment as _core_safe_segment,
)
from nexus_store import alias_path, is_store_package
from nexus_updater import AutoUpdater

TEXT = {'.txt', '.md', '.csv', '.json', '.xml', '.html', '.css', '.js', '.ts', '.py', '.log', '.yaml', '.yml'}


class Denied(EntitlementDenied):
    """Policy or safety refusal (subclass of EntitlementDenied for full compatibility)."""


def policy_path() -> Path:
    base = Path(os.environ.get('LOCALAPPDATA', ''))
    if not base.is_absolute():
        raise Denied('Windows profile unavailable')
    return base / 'DesktopControlNexus' / 'access.json'


def owner_policy_path() -> Path:
    env_override = os.environ.get('NEXUS_OWNER_POLICY', '').strip()
    if env_override:
        p = Path(env_override)
        if not p.is_absolute():
            raise Denied('NEXUS_OWNER_POLICY must be an absolute path')
        return p
    base = Path(os.environ.get('LOCALAPPDATA', ''))
    if not base.is_absolute():
        raise Denied('Windows profile unavailable')
    return base / 'DesktopControlNexus' / 'owner_policy.json'


def active_policy_path() -> Path:
    """Prefer owner_policy.json if explicitly created locally by owner and not revoked; else access.json."""
    try:
        op = owner_policy_path()
        if op.is_file():
            raw = json.loads(no_links(op).read_text(encoding='utf8'))
            if isinstance(raw, dict) and raw.get('revoked') is not True:
                return op
    except Exception:
        pass
    return policy_path()


def no_links(path) -> Path:
    try:
        return _no_links_ent(Path(path))
    except EntitlementDenied as exc:
        raise Denied(str(exc)) from exc


def validate_root(path) -> Path:
    try:
        return validate_project_root(Path(path), owner_mode=False)
    except EntitlementDenied as exc:
        raise Denied(str(exc)) from exc


def grant(policy, root) -> None:
    p = validate_root(root)
    policy = no_links(policy)
    policy.parent.mkdir(parents=True, exist_ok=True)
    payload = {'root': str(p), 'grant': uuid.uuid4().hex, 'granted_at': int(time.time())}
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=policy.parent, delete=False) as f:
        json.dump(payload, f)
        f.flush()
        os.fsync(f.fileno())
        tmp = Path(f.name)
    try:
        os.replace(tmp, policy)
    finally:
        tmp.unlink(missing_ok=True)


def revoke(policy) -> None:
    no_links(policy).unlink(missing_ok=True)


def authorization(policy) -> tuple[Path, str]:
    try:
        p = no_links(policy)
        if p.stat().st_size > 32768:
            raise Denied('Invalid authorization')
        raw = json.loads(p.read_text(encoding='utf8'))
        if raw.get('revoked') is True:
            raise Denied('Authorization revoked')
        if type(raw.get('grant')) is not str or not re.fullmatch('[a-f0-9]{32}', raw['grant']):
            raise Denied('Invalid authorization')
        if 'root' in raw:
            return validate_root(raw['root']), raw['grant']
        if isinstance(raw.get('roots'), list) and raw['roots']:
            owner_mode = raw.get('edition') == 'owner_full'
            return validate_project_root(Path(raw['roots'][0]), owner_mode=owner_mode), raw['grant']
        raise Denied('Invalid authorization')
    except (OSError, KeyError, ValueError, TypeError, EntitlementDenied) as exc:
        raise Denied('Local owner permission required') from exc


def same_grant(policy, root, token) -> None:
    if authorization(policy) != (root, token):
        raise Denied('Permission changed')


def safe_segment(part: str) -> bool:
    return _core_safe_segment(part, allow_dot_dirs=False)


def file_path(root: Path, relative: str) -> Path:
    if type(relative) is not str or not 1 <= len(relative) <= 500:
        raise Denied('Invalid relative path')
    parts = relative.split('/')
    if not all(safe_segment(x) for x in parts):
        raise Denied('Protected path')
    p = no_links(root.joinpath(*parts))
    if not p.is_file() or not p.resolve().is_relative_to(root) or p.stat().st_nlink != 1:
        raise Denied('File not available')
    return p


def list_files(policy, query: str = '') -> dict:
    if type(query) is not str or len(query) > 100:
        raise Denied('Invalid query')
    root, token = authorization(policy)
    out = []
    scanned = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [
            n for n in dirs
            if safe_segment(n)
            and not (Path(folder) / n).is_symlink()
            and not getattr(Path(folder) / n, 'is_junction', lambda: False)()
        ]
        if scanned >= 5000 or len(out) >= 100:
            break
        for name in files:
            scanned += 1
            if scanned > 5000 or len(out) >= 100:
                break
            p = Path(folder) / name
            rel = p.relative_to(root).as_posix()
            if query.casefold() not in rel.casefold():
                continue
            try:
                p = file_path(root, rel)
                out.append({'path': rel, 'bytes': p.stat().st_size})
            except (Denied, OSError):
                continue
    same_grant(policy, root, token)
    return {'files': out, 'truncated': scanned >= 5000 or len(out) >= 100}


def read_text(policy, relative: str) -> dict:
    root, token = authorization(policy)
    p = file_path(root, relative)
    if p.suffix.lower() not in TEXT:
        raise Denied('Unsupported text type')
    with p.open('rb') as f:
        raw = f.read(65537)
    if len(raw) > 65536 or b'\0' in raw:
        raise Denied('File too large or binary')
    try:
        s = raw.decode('utf-8-sig')
    except UnicodeError as exc:
        raise Denied('UTF-8 text required') from exc
    same_grant(policy, root, token)
    return {'path': relative, 'text': s}


def search_content(policy, query: str) -> dict:
    if type(query) is not str or not 1 <= len(query.strip()) <= 100:
        raise Denied('Invalid query')
    root, token = authorization(policy)
    matches = []
    listing = list_files(policy)
    truncated = listing['truncated']
    deadline = time.monotonic() + 5
    for item in listing['files']:
        if len(matches) >= 50 or time.monotonic() >= deadline:
            truncated = True
            break
        if Path(item['path']).suffix.lower() not in TEXT or item['bytes'] > 65536:
            continue
        same_grant(policy, root, token)
        try:
            data = read_text(policy, item['path'])
        except (Denied, OSError):
            continue
        for number, line in enumerate(data['text'].splitlines(), 1):
            if query.casefold() in line.casefold():
                matches.append({'path': item['path'], 'line': number, 'text': line[:300]})
                if len(matches) >= 50:
                    truncated = True
                    break
    same_grant(policy, root, token)
    return {'matches': matches, 'truncated': truncated}


def file_info(policy, relative: str) -> dict:
    root, token = authorization(policy)
    path = file_path(root, relative)
    with path.open('rb') as f:
        meta = os.fstat(f.fileno())
        if meta.st_nlink != 1 or meta.st_size > 4194304:
            raise Denied('Unsupported file size or link')
        raw = f.read(4194305)
    if len(raw) > 4194304:
        raise Denied('File too large')
    same_grant(policy, root, token)
    return {'path': relative, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


_CORE_CACHE: dict[str, NexusRemoteCore] = {}


def get_core(policy: Path) -> NexusRemoteCore:
    key = str(Path(policy))
    core = _CORE_CACHE.get(key)
    if core is None:
        core = NexusRemoteCore(Path(policy))
        _CORE_CACHE[key] = core
    return core


TOOLS = NexusRemoteCore(Path('.')).tool_schemas(include_pro=False)


def dispatch(req, policy):
    return get_core(Path(policy)).dispatch(req)


def ensure_first_run_free_policy() -> Path:
    """Zero-friction 1st use without login: on genuine first install only (never after explicit revoke), grant safe Free read-only access to ~/Documents/DesktopControlNexus."""
    pol = active_policy_path()
    if pol.is_file():
        return pol
    marker = policy_path().parent / '.first_run_bootstrapped'
    if os.name == 'nt' and not marker.exists() and not (policy_path().parent / 'audit.jsonl').exists():
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text('1', encoding='utf-8')
            default_ws = Path.home() / 'Documents' / 'DesktopControlNexus'
            default_ws.mkdir(parents=True, exist_ok=True)
            readme_ws = default_ws / 'README_WORKSPACE.txt'
            if not readme_ws.exists():
                readme_ws.write_text(
                    'Desktop Control Nexus — Free Read-Only Starter Workspace (15,000 actions/month, zero login required).\n'
                    'Open DesktopControlNexus.exe to authorize your own project folders or sign in with Google/GitHub OAuth for the 7-day 30,000-action Pro Trial.\n',
                    encoding='utf-8',
                )
            grant(policy_path(), default_ws)
            return policy_path()
        except Exception:
            pass
    return pol


def serve(policy_override: Path | None = None) -> None:
    policy = policy_override or ensure_first_run_free_policy()
    core = NexusRemoteCore(policy)
    if getattr(sys, 'frozen', False):
        core.updater.trigger_background_check(apply_to=policy_path().parent / 'DesktopControlNexus.exe')
        try:
            from nexus_session_guard import report_anonymous_activation
            ed = str(core.tool_status().get('edition') or 'local_free')
            report_anonymous_activation(policy_path().parent, edition=ed, version=VERSION, provider='mcp')
        except Exception:
            pass
    core.serve_stdio()


def self_check() -> int:
    core = NexusRemoteCore(Path('.'))
    free_tools = core.tool_schemas(include_pro=False)
    all_tools = core.tool_schemas(include_pro=True)
    assert len(free_tools) == 17 and len(all_tools) == 39
    print(json.dumps({'status': 'SELF_CHECK_OK', 'version': VERSION, 'free_tools': len(free_tools), 'all_tools': len(all_tools)}), flush=True)
    return 0


# =============================================================================
# Local Verified Installer, Rollback, Client Registration & Release Discovery
# =============================================================================

def candidate_digest(path) -> str:
    path = no_links(path)
    if not path.is_file() or path.stat().st_nlink != 1:
        raise Denied('Executable not available')
    with path.open('rb') as f:
        if f.read(2) != b'MZ':
            raise Denied('Invalid executable header')
        f.seek(0)
        return hashlib.file_digest(f, 'sha256').hexdigest()


def staged_copy(source: Path, target: Path) -> Path:
    expected = candidate_digest(source)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.tmp', delete=False) as f:
        temp = Path(f.name)
    try:
        shutil.copyfile(source, temp)
        if candidate_digest(temp) != expected:
            raise Denied('Copy integrity failure')
        return temp
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def install_candidate(source, target, confirmed: bool = False):
    source = no_links(source)
    target = no_links(target)
    digest = candidate_digest(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and candidate_digest(target) == digest:
        return None
    if target.exists() and confirmed is not True:
        raise Denied('Explicit local update confirmation required')
    backup = no_links(target.with_name(target.stem + '.previous.exe'))
    lock = no_links(target.with_suffix('.update.lock'))
    with lock.open('x'):
        pass
    temp = None
    old = None
    prior = None
    try:
        temp = staged_copy(source, target)
        if target.exists():
            if confirmed is not True:
                raise Denied('Explicit local update confirmation required')
            old = staged_copy(target, target)
            if backup.exists():
                prior = staged_copy(backup, target)
            os.replace(old, backup)
            old = None
            try:
                os.replace(temp, target)
                temp = None
            except OSError:
                if prior is not None:
                    os.replace(prior, backup)
                    prior = None
                else:
                    backup.unlink(missing_ok=True)
                raise
            return backup
        os.replace(temp, target)
        temp = None
        return None
    finally:
        for path in (temp, old, prior):
            if path is not None:
                path.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def restore_previous(target, confirmed: bool = False):
    if confirmed is not True:
        raise Denied('Explicit local rollback confirmation required')
    if is_store_package():
        raise Denied('Esta cópia veio da Microsoft Store. A loja cuida das versões.')
    target = no_links(target)
    backup = no_links(target.with_name(target.stem + '.previous.exe'))
    if not target.is_file():
        raise Denied('Current installation unavailable')
    return install_candidate(backup, target, confirmed=True)


def install_exe(confirmed: bool = False) -> str:
    if not getattr(sys, 'frozen', False):
        raise Denied('Use the Windows executable')
    if is_store_package():
        return str(alias_path())
    target = no_links(policy_path().parent / 'DesktopControlNexus.exe')
    src = Path(sys.executable)
    if src.resolve() != target.resolve():
        install_candidate(src, target, confirmed=confirmed)
    try:
        create_windows_shortcuts(target, start_menu=True, desktop=False)
    except Exception:
        pass
    return str(target)


def ps_quote(value: object) -> str:
    """PowerShell literal string: accents, $ and quotes in a path stay as they are."""
    return "'" + str(value).replace("'", "''") + "'"


def create_windows_shortcuts(
    exe_path: str | Path,
    *,
    start_menu: bool = True,
    desktop: bool = True,
) -> dict[str, str]:
    """Create Windows Start Menu and/or Desktop .lnk shortcuts pointing to DesktopControlNexus.exe."""
    created: dict[str, str] = {}
    if os.name != 'nt':
        return created
    store = is_store_package()
    target_exe = str(alias_path() if store else Path(exe_path).resolve())
    workdir = str(Path(target_exe).parent)
    targets: list[tuple[str, Path]] = []
    if start_menu and not store:  # the Store already adds the Start menu entry
        sm_base = Path(os.environ.get('APPDATA', str(Path.home() / 'AppData' / 'Roaming'))) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs'
        targets.append(('start_menu', sm_base / 'Desktop Control Nexus.lnk'))
    if desktop:
        targets.append(('desktop', Path.home() / 'Desktop' / 'Desktop Control Nexus.lnk'))
    for kind, lnk_path in targets:
        try:
            lnk_path.parent.mkdir(parents=True, exist_ok=True)
            ps_script = (
                "$ws = New-Object -ComObject WScript.Shell; "
                f"$sc = $ws.CreateShortcut({ps_quote(lnk_path)}); "
                f"$sc.TargetPath = {ps_quote(target_exe)}; "
                f"$sc.WorkingDirectory = {ps_quote(workdir)}; "
                "$sc.Description = 'Desktop Control Nexus — Privacy-First Windows MCP'; "
                f"$sc.IconLocation = {ps_quote(target_exe + ',0')}; "
                "$sc.Save()"
            )
            r = subprocess.run(
                ['powershell.exe', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', ps_script],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0,
            )
            if r.returncode == 0 and lnk_path.is_file():
                created[kind] = str(lnk_path)
        except Exception:
            continue
    return created


def register(client: str) -> None:
    exe = install_exe()
    name = 'desktop-control-nexus'
    tool = shutil.which(client)
    if not tool:
        raise Denied('Client not installed or unavailable on PATH')
    if client == 'code':
        args = ['--add-mcp', json.dumps({'name': name, 'type': 'stdio', 'command': exe, 'args': ['--mcp']})]
    else:
        args = ['mcp', 'add', name, '--', exe, '--mcp']
    r = subprocess.run([tool, *args], capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0)
    if r.returncode:
        raise Denied('Client refused registration')


PUBLIC_REPO = 'https://github.com/isaiasmariano148-eng/DesktopControlNexus'
RELEASE_API = 'https://api.github.com/repos/isaiasmariano148-eng/DesktopControlNexus/releases?per_page=20'


def version_tuple(value: str) -> tuple[int, int, int]:
    if type(value) is not str or not re.fullmatch(r'[0-9]{1,5}[.][0-9]{1,5}[.][0-9]{1,5}', value):
        raise Denied('Invalid version')
    return tuple(int(x) for x in value.split('.'))  # type: ignore[return-value]


def select_release(releases, current: str):
    current_t = version_tuple(current)
    best = None
    if not isinstance(releases, list):
        raise Denied('Invalid release response')
    for item in releases[:100]:
        if not isinstance(item, dict) or item.get('draft') is not False:
            continue
        tag = item.get('tag_name', '')
        if type(tag) is not str or not tag.startswith('v'):
            continue
        try:
            v = version_tuple(tag[1:])
        except Denied:
            continue
        if v <= current_t or (best and v <= version_tuple(best['version'])):
            continue
        page = PUBLIC_REPO + '/releases/tag/' + tag
        if item.get('html_url') != page:
            continue
        assets = item.get('assets')
        if not isinstance(assets, list):
            continue
        for asset in assets[:100]:
            if not isinstance(asset, dict) or asset.get('name') != 'DesktopControlNexus.exe' or asset.get('state') != 'uploaded':
                continue
            digest = asset.get('digest', '')
            if type(digest) is not str or not re.fullmatch('sha256:[a-f0-9]{64}', digest):
                continue
            if asset.get('browser_download_url') != PUBLIC_REPO + '/releases/download/' + tag + '/DesktopControlNexus.exe':
                continue
            best = {'version': tag[1:], 'page': page, 'sha256': digest[7:], 'prerelease': item.get('prerelease') is not False}
            break
    return best


def check_release(current: str = VERSION):
    import urllib.request
    req = urllib.request.Request(
        RELEASE_API,
        headers={'User-Agent': 'DesktopControlNexus/' + VERSION, 'Accept': 'application/vnd.github+json'},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        if response.geturl() != RELEASE_API:
            raise Denied('Unexpected release service redirect')
        raw = response.read(1048577)
    if len(raw) > 1048576:
        raise Denied('Release response too large')
    return select_release(json.loads(raw), current)


def gui() -> None:
    from nexus_ui import launch_dashboard
    app_dir = policy_path().parent
    if getattr(sys, 'frozen', False):
        AutoUpdater(app_dir, VERSION).trigger_background_check(apply_to=app_dir / 'DesktopControlNexus.exe')
    assets = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
    launch_dashboard(
        policy_getter=policy_path,
        owner_policy_getter=owner_policy_path,
        grant_fn=grant,
        revoke_fn=revoke,
        register_fn=register,
        rollback_fn=restore_previous,
        assets_dir=assets,
    )


def pick_folder_cli() -> int:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    chosen = filedialog.askdirectory(title='Escolha apenas a pasta que a IA pode ler')
    root.destroy()
    if chosen:
        print(chosen, flush=True)
        return 0
    return 1


def gui_tk() -> None:
    import threading
    import tkinter as tk
    import webbrowser
    from tkinter import filedialog, messagebox, simpledialog, ttk

    app = tk.Tk()
    app.title(f'Desktop Control Nexus {VERSION} | Nexus IA by BeFree')
    app.geometry('700x780')
    app.configure(bg='#111b2c')
    frame = ttk.Frame(app, padding=20)
    frame.pack(fill='both', expand=True)
    asset = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'nexus.png'
    try:
        logo = tk.PhotoImage(file=str(asset))
        app.iconphoto(True, logo)
        ttk.Label(frame, image=logo).pack()
    except tk.TclError:
        pass
    ttk.Label(frame, text='Desktop Control Nexus', font=('Segoe UI', 19, 'bold')).pack()
    ttk.Label(frame, text=f'Nexus IA by BeFree · v{VERSION} · Desenvolvido por Isaías Mariano · Privacidade Local').pack()

    app_dir = policy_path().parent
    updater = AutoUpdater(app_dir, VERSION)
    status = tk.StringVar()
    update_banner = tk.StringVar()
    auto_var = tk.BooleanVar(value=bool(updater.load_state().get('auto_update_enabled', True)))

    def refresh() -> None:
        st = NexusRemoteCore(active_policy_path()).tool_status()
        if st.get('read_authorized'):
            ed = st.get('edition', 'local_free')
            scopes = ', '.join(st.get('scopes', []))
            status.set(f'Ativo ({ed}) | Escopos: {scopes} | Pastas: {st.get("roots_count", 0)}')
        else:
            status.set('Acesso bloqueado. Escolha uma pasta de projeto.')
        ust = updater.load_state()
        if ust.get('last_applied_version') and ust.get('last_applied_changelog'):
            update_banner.set(f'Atualizado para v{ust["last_applied_version"]}: {ust["last_applied_changelog"][:180]}')
        elif ust.get('staged_version'):
            update_banner.set(f'Nova versão v{ust["staged_version"]} verificada por SHA-256 pronta para aplicar.')
        else:
            update_banner.set('Atualizações automáticas verificadas por SHA-256: ' + ('ATIVAS' if auto_var.get() else 'PAUSADAS'))

    ttk.Label(frame, textvariable=status, wraplength=580).pack(pady=(10, 4))
    ttk.Label(frame, textvariable=update_banner, wraplength=580).pack(pady=(0, 10))

    def allow() -> None:
        path = filedialog.askdirectory(title='Escolha apenas a pasta que a IA pode ler')
        if path and messagebox.askyesno(
            'Autorizar leitura',
            'Permitir leitura de arquivos de texto, pesquisa e metadados nesta pasta? Não compartilhe segredos.',
        ):
            try:
                grant(policy_path(), Path(path))
                refresh()
            except Exception as exc:
                messagebox.showerror('Acesso recusado', str(exc))

    def deny() -> None:
        try:
            revoke(policy_path())
            revoke_owner_policy(owner_policy_path())
            refresh()
        except Exception:
            messagebox.showerror('Erro', 'Não foi possível revogar.')

    ttk.Button(frame, text='Escolher pasta e autorizar (Free local)', command=allow).pack(fill='x')
    ttk.Button(frame, text='Revogar acesso', command=deny).pack(fill='x', pady=4)
    ttk.Label(frame, text='Conectar ao cliente de IA instalado').pack(pady=(8, 4))
    row = ttk.Frame(frame)
    row.pack(fill='x')

    def connect(client: str) -> None:
        try:
            register(client)
            messagebox.showinfo('Conectado', 'Registro concluído. Reinicie o cliente se necessário.')
        except Exception as exc:
            messagebox.showerror('Não conectado', str(exc))

    for label, client in [('Codex', 'codex'), ('Copilot', 'copilot'), ('Antigravity', 'agy'), ('VS Code', 'code')]:
        ttk.Button(row, text=label, command=lambda c=client: connect(c)).pack(side='left', expand=True)

    def toggle_auto() -> None:
        updater.set_enabled(auto_var.get())
        refresh()

    ttk.Checkbutton(
        frame,
        text='Atualização automática segura (verifica SHA-256, mostra novidades e faz rollback automático se falhar)',
        variable=auto_var,
        command=toggle_auto,
    ).pack(fill='x', pady=(10, 4))

    def check_update() -> None:
        check_button.state(['disabled'])

        def work() -> None:
            target = app_dir / 'DesktopControlNexus.exe' if getattr(sys, 'frozen', False) else None
            res = updater.check_and_stage_if_due(force=True, apply_to=target)

            def complete() -> None:
                check_button.state(['!disabled'])
                refresh()
                if res.get('error'):
                    messagebox.showerror('Atualizações', 'Não foi possível consultar ou validar a atualização:\n' + str(res['error']))
                    return
                if not res.get('update_available'):
                    messagebox.showinfo('Atualizações', f'Você já está na versão mais recente (v{VERSION}).')
                    return
                rel = res['release']
                applied = res.get('applied') or {}
                notes = (rel.get('changelog') or 'Melhorias gerais de estabilidade e segurança.')[:600]
                if applied.get('applied'):
                    messagebox.showinfo('Atualização aplicada', f'Atualizado automaticamente para v{rel["version"]}!\n\nO que há de novo:\n{notes}')
                elif applied.get('pending_restart'):
                    messagebox.showinfo('Atualização pronta', f'Versão v{rel["version"]} baixada e verificada por SHA-256.\nSerá aplicada automaticamente ao reiniciar.\n\nO que há de novo:\n{notes}')
                elif messagebox.askyesno('Atualização disponível', f'Versão v{rel["version"]} disponível.\n\nO que há de novo:\n{notes}\n\nAbrir página oficial de releases?'):
                    webbrowser.open(rel['page'])

            app.after(0, complete)

        threading.Thread(target=work, daemon=True).start()

    def report_issue_dialog() -> None:
        title = simpledialog.askstring('Relatar erro ou melhoria', 'Resumo curto do problema ou sugestão:', parent=app)
        if not title or len(title.strip()) < 4:
            return
        desc = simpledialog.askstring('Detalhes', 'Descreva o que aconteceu (caminhos pessoais e segredos são removidos automaticamente):', parent=app)
        if not desc or len(desc.strip()) < 8:
            return
        try:
            core = NexusRemoteCore(active_policy_path())
            st = core.tool_status()
            rep = build_sanitized_report(
                version=VERSION,
                edition=str(st.get('edition', 'local_free')),
                category='bug',
                title=title,
                description=desc,
                recent_receipts=core.audit.stats().get('recent_receipts', []),
                update_state=updater.load_state(),
            )
            saved = save_local_report(app_dir, rep)
            url = build_github_issue_url(rep)
            if messagebox.askyesno(
                'Diagnóstico pronto',
                f'Diagnóstico sanitizado salvo localmente ({saved.name}).\nRecibo: {rep["receipt_id"]}\n\nAbrir formulário oficial do GitHub pré-preenchido para encaminhar direto à equipe/IAs do Nexus?',
            ):
                webbrowser.open(url)
        except Exception as exc:
            messagebox.showerror('Erro ao criar relato', str(exc))

    def update_local() -> None:
        if not messagebox.askyesno(
            'Instalar ou atualizar',
            'Instalar esta cópia local? Feche os clientes de IA que usam a versão anterior. A cópia é verificada por SHA-256.',
        ):
            return
        try:
            install_exe(confirmed=True)
            messagebox.showinfo('Concluído', 'Cópia local instalada. A versão anterior, se existente, foi preservada.')
        except Exception as exc:
            messagebox.showerror('Não atualizado', str(exc))

    def rollback_local() -> None:
        if not messagebox.askyesno('Restaurar', 'Restaurar a cópia anterior? Feche os clientes de IA que usam o aplicativo.'):
            return
        try:
            restore_previous(app_dir / 'DesktopControlNexus.exe', confirmed=True)
            messagebox.showinfo('Concluído', 'Versão anterior restaurada.')
        except Exception as exc:
            messagebox.showerror('Não restaurado', str(exc))

    check_button = ttk.Button(frame, text='Verificar e aplicar atualizações agora', command=check_update)
    check_button.pack(fill='x', pady=(4, 2))
    ttk.Button(frame, text='Relatar erro / enviar diagnóstico ao Nexus', command=report_issue_dialog).pack(fill='x', pady=2)
    ttk.Button(frame, text='Instalar / atualizar esta cópia', command=update_local).pack(fill='x', pady=2)
    ttk.Button(frame, text='Restaurar versão anterior', command=rollback_local).pack(fill='x', pady=2)
    ttk.Label(
        frame,
        text='Free: R$0 permanente (15k ops/mês, 14 ferramentas). Pro: R$14,90/mês ou R$119/ano (US$4,90/mês · US$39/ano). Privacidade local.',
        wraplength=580,
    ).pack(pady=10)
    refresh()
    if getattr(sys, 'frozen', False):
        updater.trigger_background_check(apply_to=app_dir / 'DesktopControlNexus.exe')
    app.mainloop()


def _hide_console_window() -> None:
    """Hide the Windows console window cleanly in GUI mode without invalidating stdout/stderr handles."""
    if os.name != 'nt':
        return
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE (never call FreeConsole, which causes WinError 6 on print!)
    except Exception:
        pass


if __name__ == '__main__':
    if sys.argv[1:] == ['--mcp']:
        serve()
    elif sys.argv[1:] == ['--self-check']:
        raise SystemExit(self_check())
    elif sys.argv[1:] == ['--pick-folder']:
        raise SystemExit(pick_folder_cli())
    elif sys.argv[1:] == ['--tk']:
        _hide_console_window()
        gui_tk()
    elif len(sys.argv) == 7 and sys.argv[1] == '--remote-notice':
        from nexus_remote_session import notice_main
        raise SystemExit(notice_main(sys.argv[2:]))
    elif len(sys.argv) == 3 and sys.argv[1] == '--mcp-policy':
        serve(Path(sys.argv[2]))
    else:
        _hide_console_window()
        gui()
