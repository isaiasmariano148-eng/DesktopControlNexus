"""What changed on the controlled PC during a remote session, written for the person who owns it.

snapshot() runs before access is given; build() runs after access is gone and compares. Read only.
Levels: 'ok' looks safe, 'check' doubtful, 'danger' may harm or give access later.
A clean report is not a guarantee: a program running as administrator can hide from any comparison.
"""
from __future__ import annotations

import ctypes
import hashlib
import html
import json
import os
import re
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Any

if os.name == 'nt':
    import winreg

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
RISKY_EXT = {'.exe', '.msi', '.msix', '.appx', '.bat', '.cmd', '.ps1', '.vbs', '.vbe', '.js', '.jse', '.wsf', '.hta', '.scr', '.com', '.pif', '.jar', '.lnk', '.reg', '.dll', '.sys', '.iso', '.img'}
REMOTE_TOOLS = re.compile(r'anydesk|teamviewer|rustdesk|supremo|ultraviewer|screenconnect|connectwise|logmein|gotoassist|splashtop|ammyy|remote ?utilities|vnc|dwagent|atera|netsupport|quasar|remcos|ngrok|tailscale|zerotier|chrome remote desktop', re.I)
SHELLS = re.compile(r'powershell|pwsh|wscript|cscript|mshta|rundll32|regsvr32|certutil|bitsadmin|cmd(\.exe)?["\s]+/c', re.I)
USER_PLACES = re.compile(r'\\(temp|appdata|downloads|public|programdata)\\', re.I)
LABEL = {'ok': 'Parece seguro', 'check': 'Duvidoso: confira', 'danger': 'Pode ser perigoso: verifique já'}


def _guard(fn: Any, empty: Any) -> Any:
    try:
        return fn()
    except (OSError, ValueError, subprocess.SubprocessError):
        return empty


def _subkeys(root: Any, path: str, flag: int = 0) -> list[str]:
    out: list[str] = []
    with winreg.OpenKey(root, path, 0, winreg.KEY_READ | flag) as k:
        for i in range(winreg.QueryInfoKey(k)[0]):
            out.append(winreg.EnumKey(k, i))
    return out


def _values(root: Any, path: str, flag: int = 0) -> dict[str, str]:
    out: dict[str, str] = {}
    with winreg.OpenKey(root, path, 0, winreg.KEY_READ | flag) as k:
        for i in range(winreg.QueryInfoKey(k)[1]):
            name, value, _ = winreg.EnumValue(k, i)
            out[name] = str(value)
    return out


def _views() -> list[tuple[str, Any, int]]:
    return [('HKCU', winreg.HKEY_CURRENT_USER, 0), ('HKLM64', winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), ('HKLM32', winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)]


def _programs() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    base = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
    for tag, root, flag in _views():
        for key in _guard(lambda: _subkeys(root, base, flag), []):
            v = _guard(lambda: _values(root, base + '\\' + key, flag), {})
            if v.get('DisplayName'):
                out[f"{v['DisplayName']}|{v.get('DisplayVersion', '')}"] = {
                    'publisher': v.get('Publisher', ''), 'icon': v.get('DisplayIcon', '').split(',')[0].strip('"'), 'folder': v.get('InstallLocation', '')}
    return out


def _startup_dirs() -> list[Path]:
    tail = r'Microsoft\Windows\Start Menu\Programs\Startup'
    return [Path(os.environ[v]) / tail for v in ('APPDATA', 'PROGRAMDATA') if os.environ.get(v)]


def _autorun() -> dict[str, str]:
    out: dict[str, str] = {}
    for tag, root, flag in _views():
        for name in ('Run', 'RunOnce'):
            for k, v in _guard(lambda: _values(root, r'SOFTWARE\Microsoft\Windows\CurrentVersion' + '\\' + name, flag), {}).items():
                out[f'{tag}\\{name}\\{k}'] = v
    for tag, root, flag in _views()[1:2]:
        for k, v in _guard(lambda: _values(root, r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon', flag), {}).items():
            if k in ('Shell', 'Userinit'):
                out[f'Winlogon\\{k}'] = v
    for d in _startup_dirs():
        for f in _guard(lambda: list(d.iterdir()), []):
            if f.name.lower() != 'desktop.ini':
                out[f'Inicializar\\{f.name}'] = f'{f} {_guard(lambda: f.stat().st_mtime_ns, 0)}'
    return out


def _services() -> dict[str, str]:
    base = r'SYSTEM\CurrentControlSet\Services'
    out: dict[str, str] = {}
    for name in _guard(lambda: _subkeys(winreg.HKEY_LOCAL_MACHINE, base), []):
        v = _guard(lambda: _values(winreg.HKEY_LOCAL_MACHINE, base + '\\' + name), {})
        if v.get('ImagePath') and not re.search(r'_[0-9a-f]{4,}$', name):  # per-login copies get a random suffix
            out[name] = v['ImagePath']
    return out


def _tasks() -> dict[str, str]:
    r = subprocess.run(['schtasks', '/query', '/fo', 'csv', '/nh'], capture_output=True, timeout=90, creationflags=NO_WINDOW)
    names = re.findall(r'^"(\\[^"]+)"', r.stdout.decode('oem' if os.name == 'nt' else 'utf-8', 'replace'), re.M)
    if not names:
        raise OSError('no task list')
    return {n: '' for n in names}


def _task_command(path: str) -> str:
    r = subprocess.run(['schtasks', '/query', '/tn', path, '/xml'], capture_output=True, timeout=20, creationflags=NO_WINDOW)
    raw = r.stdout.decode('utf-16' if r.stdout[:2] in (b'\xff\xfe', b'\xfe\xff') else 'mbcs', 'replace')
    return html.unescape(' '.join(re.findall(r'<(?:Command|Arguments)>(.*?)</', raw, re.S)))


def _settings() -> dict[str, str]:
    out: dict[str, str] = {}
    lm, cu, w64 = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER, winreg.KEY_WOW64_64KEY
    hosts = Path(os.environ.get('SystemRoot', r'C:\Windows')) / r'System32\drivers\etc\hosts'
    out['hosts'] = _guard(lambda: '\n'.join(x.strip() for x in hosts.read_text('utf-8', 'replace').splitlines() if x.strip() and not x.lstrip().startswith('#')), '?')
    net = _guard(lambda: _values(cu, r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'), {})
    out['proxy'] = (f"{net.get('ProxyServer', '')}" if net.get('ProxyEnable') == '1' else '') + ' ' + net.get('AutoConfigURL', '')
    out['rdp'] = _guard(lambda: _values(lm, r'SYSTEM\CurrentControlSet\Control\Terminal Server', w64), {}).get('fDenyTSConnections', '?')
    d = r'SOFTWARE\Microsoft\Windows Defender'
    off = {}
    for base in (d, r'SOFTWARE\Policies\Microsoft\Windows Defender'):
        off.update({k: v for k, v in _guard(lambda: _values(lm, base, w64), {}).items() if k.startswith('Disable') and v != '0'})
        off.update({k: v for k, v in _guard(lambda: _values(lm, base + r'\Real-Time Protection', w64), {}).items() if k.startswith('Disable') and v != '0'})
    out['defender_off'] = ', '.join(sorted(off))
    out['defender_exclusions'] = ', '.join(sorted(k for s in ('Paths', 'Processes', 'Extensions') for k in _guard(lambda: _values(lm, d + '\\Exclusions\\' + s, w64), {})))
    out['uac'] = _guard(lambda: _values(lm, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System', w64), {}).get('EnableLUA', '?')
    for prof in ('StandardProfile', 'PublicProfile'):
        out['firewall_' + prof] = _guard(lambda: _values(lm, r'SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy' + '\\' + prof, w64), {}).get('EnableFirewall', '?')
    return out


def _certs() -> list[str]:
    p = r'SOFTWARE\Microsoft\SystemCertificates\Root\Certificates'
    return sorted(set(_guard(lambda: _subkeys(winreg.HKEY_CURRENT_USER, p), []) + _guard(lambda: _subkeys(winreg.HKEY_LOCAL_MACHINE, p), [])))


def _users() -> list[str]:
    n = ctypes.WinDLL('netapi32')
    buf, read, total = ctypes.c_void_p(), ctypes.c_ulong(), ctypes.c_ulong()
    if n.NetUserEnum(None, 0, 0, ctypes.byref(buf), 0xFFFFFFFF, ctypes.byref(read), ctypes.byref(total), None):
        return []
    names = list((ctypes.c_wchar_p * read.value).from_address(buf.value)) if buf.value else []
    n.NetApiBufferFree(buf)
    return sorted(names)


def _extensions() -> dict[str, str]:
    out: dict[str, str] = {}
    local, roam = Path(os.environ.get('LOCALAPPDATA', '')), Path(os.environ.get('APPDATA', ''))
    for browser, base in (('Chrome', local / r'Google\Chrome\User Data'), ('Edge', local / r'Microsoft\Edge\User Data'), ('Brave', local / r'BraveSoftware\Brave-Browser\User Data'), ('Opera', roam / r'Opera Software')):
        for d in _guard(lambda: list(base.glob('*/Extensions/*')), []):
            if re.fullmatch('[a-p]{32}', d.name):
                out[f'{browser}|{d.parent.parent.name}|{d.name}'] = str(d)
    return out


def _extension_name(folder: str) -> str:
    for m in sorted(Path(folder).glob('*/manifest.json'), reverse=True):
        name = _guard(lambda: json.loads(m.read_text('utf-8-sig')).get('name', ''), '')
        if name and not name.startswith('__MSG'):
            return name
    return ''


def processes() -> dict[int, tuple[str, int]]:
    """pid -> (path, creation time in Windows ticks)."""
    k = ctypes.WinDLL('kernel32')
    k.OpenProcess.restype = ctypes.c_void_p
    for f in (k.CloseHandle, k.QueryFullProcessImageNameW, k.GetProcessTimes):
        f.argtypes = None
    ids, used = (ctypes.c_ulong * 8192)(), ctypes.c_ulong()
    ctypes.WinDLL('psapi').EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used))
    out: dict[int, tuple[str, int]] = {}
    for pid in ids[:used.value // 4]:
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            continue
        h = ctypes.c_void_p(h)
        name, size, t = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024), [ctypes.c_ulonglong() for _ in range(4)]
        if k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size)) and k.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
            out[pid] = (name.value, t[0].value)
        k.CloseHandle(h)
    return out


def online() -> set[int]:
    """Programs with an open connection to another computer."""
    r = subprocess.run(['netstat', '-ano', '-p', 'TCP'], capture_output=True, timeout=30, creationflags=NO_WINDOW)
    found = re.findall(r'^\s*TCP\s+\S+\s+(\S+):\d+\s+\S+\s+(\d+)\s*$', r.stdout.decode('ascii', 'replace'), re.M)
    return {int(pid) for addr, pid in found if not re.match(r'127\.|0\.0\.0\.0|\[::1?\]|\*', addr)}


def _app_files(app_dir: Path) -> dict[str, str]:
    out = {}
    for name in ('DesktopControlNexus.exe', 'owner_policy.json', 'license.json', 'account_license.json'):
        f = Path(app_dir) / name
        if f.is_file():
            out[name] = _guard(lambda: hashlib.sha256(f.read_bytes()).hexdigest(), '?')
    return out


def _policies() -> dict[str, str]:
    """Windows policies: rules that can weaken protection or keep someone's access."""
    out: dict[str, str] = {}

    def walk(tag: str, root: Any, path: str, depth: int) -> None:
        for k, v in _guard(lambda: _values(root, path, winreg.KEY_WOW64_64KEY), {}).items():
            out[f'{tag}\\{path}\\{k}'] = v[:200]
        if depth:
            for s in _guard(lambda: _subkeys(root, path, winreg.KEY_WOW64_64KEY), []):
                walk(tag, root, path + '\\' + s, depth - 1)
    for tag, root in (('HKCU', winreg.HKEY_CURRENT_USER), ('HKLM', winreg.HKEY_LOCAL_MACHINE)):
        for path in (r'SOFTWARE\Policies', r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies'):
            walk(tag, root, path, 5)
    return out


PARTS = {'policies': _policies, 'programs': _programs, 'autorun': _autorun, 'services': _services, 'tasks': _tasks, 'settings': _settings, 'certs': _certs, 'users': _users, 'extensions': _extensions}


def snapshot(app_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {'at': time.time(), 'failed': []}
    for name, fn in PARTS.items():
        try:
            out[name] = fn()
        except Exception:
            out[name] = None
            out['failed'].append(name)
    out['app'] = _app_files(app_dir)
    out['pids'] = {str(k): v[1] for k, v in _guard(processes, {}).items()}
    return out


# Windows' own ids: right even when the folders were moved (OneDrive, another drive)
PLACES = (('374DE290-123F-4565-9164-39C4925E467B', 4), ('B4BFCC3A-DB2C-424C-B029-7FE99A87C641', 4), ('FDD39AD0-238F-46AF-ADB4-6C85480369C7', 3), ('DFDF76A2-C82A-4D63-906A-5644AC457385', 4),
          ('3EB685DB-65F9-4CF6-A03A-E3EF65729F3D', 4), ('F1B32785-6FBA-4FCF-9D55-7B8E7F157091', 3), ('62AB5D82-FDC1-4DC3-A9DD-070D1D495D97', 2))


def folder(guid: str) -> Path:
    import uuid
    buf = ctypes.c_wchar_p()
    if ctypes.WinDLL('shell32').SHGetKnownFolderPath((ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le), 0x4000, None, ctypes.byref(buf)):
        return Path('')
    path = Path(buf.value or '')
    ctypes.WinDLL('ole32').CoTaskMemFree(buf)
    return path


def new_files(since: float, limit_s: float = 60.0, cap: int = 300) -> tuple[list[str], bool]:
    """Programs and scripts created or changed since the start, in the places anyone can write to."""
    out: list[str] = []
    complete = _look([(folder(k), depth) for k, depth in PLACES], since, limit_s, cap, out)
    # the temporary folder can be huge: it gets its own time, so it never hides the places above
    complete = _look([(Path(os.environ.get('TEMP', '')), 3)], since, limit_s / 3, cap, out) and complete
    return sorted(set(out)), complete


def _look(roots: list[tuple[Path, int]], since: float, limit_s: float, cap: int, out: list[str]) -> bool:
    end, seen = time.time() + limit_s, set()
    stack = deque((r, d) for r, d in roots if str(r) not in ('', '.'))  # top folders of every place first, then deeper
    while stack:
        here, depth = stack.popleft()
        if str(here).lower() in seen:
            continue
        seen.add(str(here).lower())
        try:
            with os.scandir(here) as it:
                for e in it:
                    if time.time() > end or len(out) >= cap:
                        return False
                    if e.is_dir(follow_symlinks=False):
                        if depth > 1:
                            stack.append((Path(e.path), depth - 1))
                    elif os.path.splitext(e.name)[1].lower() in RISKY_EXT:
                        st = e.stat(follow_symlinks=False)
                        if max(st.st_mtime, getattr(st, 'st_birthtime', st.st_ctime)) >= since - 2:
                            out.append(e.path)
        except OSError:
            continue
    return True


def signatures(paths: list[str]) -> dict[str, tuple[str, str]]:
    """path -> (status, who signed). Uses Windows' own check."""
    paths = [p for p in dict.fromkeys(paths) if os.path.isfile(p)][:120]
    if not paths:
        return {}
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Console]::InputEncoding=[Text.Encoding]::UTF8; $l=[Console]::In.ReadToEnd()|ConvertFrom-Json; @($l|%{$s=Get-AuthenticodeSignature -LiteralPath $_; @{p=$_;s=[string]$s.Status;w=[string]$s.SignerCertificate.Subject}})|ConvertTo-Json -Compress"
    r = _guard(lambda: subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script], input=json.dumps(paths).encode(), capture_output=True, timeout=90, creationflags=NO_WINDOW), None)
    data = _guard(lambda: json.loads(r.stdout.decode('utf-8-sig')), []) if r else []
    out = {}
    for x in data if isinstance(data, list) else [data]:
        who = re.search(r'(?:^|, )O="?([^",]+)', x.get('w') or '') or re.search(r'CN="?([^",]+)', x.get('w') or '')
        out[x['p']] = (x.get('s') or '', who.group(1) if who else '')
    return out


def defender(paths: list[str], limit_s: float = 90.0) -> dict[str, bool]:
    """path -> True when Microsoft Defender found a threat, False when it found none. Missing: not scanned."""
    exe = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / r'Windows Defender\MpCmdRun.exe'
    out: dict[str, bool] = {}
    end = time.time() + limit_s
    if not exe.is_file():
        return out
    for p in paths[:25]:
        left = end - time.time()
        if left < 5:
            break
        r = _guard(lambda: subprocess.run([str(exe), '-Scan', '-ScanType', '3', '-File', p, '-DisableRemediation'], capture_output=True, timeout=left, creationflags=NO_WINDOW), None)
        if r and r.returncode in (0, 2):
            out[p] = r.returncode == 2
    return out


def _exe_in(command: str) -> str:
    cmd = os.path.expandvars(command.strip())
    m = re.match(r'"([^"]+)"', cmd) or re.match(r'(.+?\.(?:exe|com|bat|cmd|vbs|js|ps1|scr|sys|dll))(?:\s|$)', cmd, re.I)
    p = m.group(1) if m else cmd
    return re.sub(r'^\\\?\?\\|^\\?SystemRoot(?=\\)', lambda k: os.environ.get('SystemRoot', '') if 'Root' in k.group() else '', p, flags=re.I)


def compare(before: dict[str, Any], after: dict[str, Any], files: list[str], running: dict[str, bool], sign: Any = signatures, scan: Any = defender) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []

    def add(level: str, kind: str, name: str, detail: str = '', do: str = '') -> None:
        items.append({'level': level, 'kind': kind, 'name': name[:300], 'detail': detail[:500], 'do': do})

    def fresh(part: str) -> dict[str, Any]:
        a, b = before.get(part), after.get(part)
        return {} if a is None or b is None else {k: v for k, v in b.items() if a.get(k) != v}
    progs, auto, serv, tasks = fresh('programs'), fresh('autorun'), fresh('services'), fresh('tasks')
    commands = {k: _guard(lambda: _task_command(k), '') for k in list(tasks)[:20]}
    look = files + list(running) + [v['icon'] for v in progs.values()] + [_exe_in(v) for v in [*auto.values(), *serv.values(), *commands.values()]]
    sig = sign(look)
    bad = scan([f for f in files if f.lower().endswith(tuple(RISKY_EXT - {'.lnk'}))])

    def signed(p: str) -> str:
        s = sig.get(p, ('', ''))
        return s[1] if s[0] == 'Valid' else ''

    for name, v in progs.items():
        title, who = name.split('|')[0], signed(v['icon'])
        if REMOTE_TOOLS.search(title + ' ' + v['folder']):
            add('danger', 'Programa instalado', title, 'Este tipo de programa permite entrar no seu computador depois, sem você ver.', 'Se não foi você que pediu, desinstale em Configurações > Aplicativos.')
        elif who:
            add('ok', 'Programa instalado', title, f'Assinado por {who}.')
        else:
            add('check', 'Programa instalado', title, f"Autor informado: {v['publisher'] or 'nenhum'}. Não foi possível confirmar.", 'Pergunte o que é. Se não souber, desinstale.')
    for name in (before.get('programs') or {}):
        if after.get('programs') is not None and name not in after['programs'] and not any(k.split('|')[0] == name.split('|')[0] for k in after['programs']):
            add('check', 'Programa removido', name.split('|')[0], 'Estava instalado antes do acesso.', 'Confira se era para remover, principalmente antivírus.')

    def starts(kind: str, name: str, cmd: str, do: str) -> None:
        exe, who = _exe_in(cmd), ''
        who = signed(exe)
        odd = SHELLS.search(cmd) or REMOTE_TOOLS.search(cmd) or (USER_PLACES.search(cmd) and not who)
        add('danger' if odd else ('ok' if who else 'check'), kind, name, cmd + (f' (assinado por {who})' if who else ' (sem assinatura confirmada)'), '' if who and not odd else do)
    for name, cmd in auto.items():
        starts('Abre sozinho com o Windows', name.split('\\')[-1], cmd, 'Desative em Gerenciador de Tarefas > Inicializar.')
    for name, cmd in serv.items():
        starts('Serviço do Windows novo ou alterado', name, cmd, 'Peça a um técnico para conferir este serviço.')
    for name in tasks:
        starts('Tarefa agendada nova ou alterada', name.strip('\\'), commands.get(name) or '?', 'Confira no Agendador de Tarefas.')

    a, b = before.get('settings') or {}, after.get('settings') or {}
    say = {'hosts': ('Endereços da internet alterados (arquivo hosts)', 'Pode levar você a um site falso, como o de um banco.', 'Peça para restaurar o arquivo hosts.'),
           'proxy': ('Sua internet passa por outro lugar (proxy)', 'Alguém pode ver ou desviar o que você acessa.', 'Desligue em Configurações > Rede > Proxy.'),
           'rdp': ('Área de Trabalho Remota do Windows alterada', 'Permite entrar no computador depois.', 'Desligue em Configurações > Sistema > Área de Trabalho Remota.'),
           'defender_off': ('Antivírus do Windows com proteção desligada', 'O computador ficou menos protegido.', 'Ligue em Segurança do Windows.'),
           'defender_exclusions': ('Antivírus mandado ignorar pastas ou programas', 'É um truque comum para esconder vírus.', 'Remova em Segurança do Windows > Exclusões.'),
           'uac': ('Pedido de permissão do Windows (UAC) alterado', 'Programas podem mudar o sistema sem perguntar.', 'Ligue de novo o Controle de Conta de Usuário.')}
    for k in b:
        if k in a and a[k] != b[k] and '?' not in (a[k], b[k]):
            better = (k == 'rdp' and b[k] == '1') or (k in ('defender_off', 'defender_exclusions', 'proxy', 'hosts') and not b[k].strip()) or (k.startswith('firewall') and b[k] == '1') or (k == 'uac' and b[k] == '1')
            title, why, do = say.get(k, ('Firewall do Windows alterado', 'O computador pode aceitar conexões de fora.', 'Ligue em Segurança do Windows > Firewall.'))
            add('ok' if better else 'danger', title, b[k].strip() or 'desativado', 'Ficou mais protegido do que antes.' if better else why, '' if better else do)
    for name, value in fresh('policies').items():
        add('danger' if re.search(r'defender|firewall|Disable(TaskMgr|RegistryTools|CMD)|EnableLUA|ConsentPrompt', name, re.I) else 'check', 'Regra do Windows nova ou alterada', name.split('\\', 1)[1], value or '(vazio)', 'Peça a um técnico para conferir esta regra.')
    if before.get('certs') is not None and after.get('certs') is not None:
        for c in sorted(set(after['certs']) - set(before['certs'])):
            add('danger', 'Certificado raiz novo', c, 'Pode permitir que um site falso pareça verdadeiro.', 'Peça a um técnico para conferir.')
    if before.get('users') and after.get('users'):
        for u in sorted(set(after['users']) - set(before['users'])):
            add('danger', 'Usuário novo no Windows', u, 'Dá para entrar no computador com ele depois.', 'Remova em Configurações > Contas.')
    for k, folder in fresh('extensions').items():
        browser, _, eid = k.split('|')
        add('check', f'Extensão nova no {browser}', _guard(lambda: _extension_name(folder), '') or eid, 'Extensões podem ler o que você digita nos sites.', f'Remova no {browser} se você não conhece.')
    for name, h in after.get('app', {}).items():
        if before.get('app', {}).get(name) != h:
            add('danger', 'Desktop Control Nexus alterado', name, 'O programa ou as permissões mudaram durante o acesso.', 'Reinstale pelo site oficial e confira as pastas autorizadas.')
    for f in files:
        who = signed(f)
        if bad.get(f):
            add('danger', 'Arquivo com vírus segundo o Defender', f, 'O antivírus do Windows encontrou ameaça.', 'Não abra. Apague e faça uma verificação completa.')
        else:
            seen = 'O Defender não encontrou ameaça.' if f in bad else 'Não verificado pelo Defender.'
            add('ok' if who and f in bad else 'check', 'Programa ou atalho novo no computador', f, (f'Assinado por {who}. ' if who else 'Sem assinatura confirmada. ') + seen, '' if who and f in bad else 'Não abra se não souber o que é.')
    for p, net in running.items():
        if not signed(p) or REMOTE_TOOLS.search(p):
            add('danger' if USER_PLACES.search(p) or REMOTE_TOOLS.search(p) else 'check', 'Programa novo ainda aberto', p, 'Foi aberto durante o acesso e continua rodando' + (', conectado à internet.' if net else '.') + ('' if signed(p) else ' Sem assinatura confirmada.'), 'Feche no Gerenciador de Tarefas ou reinicie o computador.')
    order = {'danger': 0, 'check': 1, 'ok': 2}
    return sorted(items, key=lambda i: order[i['level']])


def build(before: dict[str, Any], app_dir: Path, session: dict[str, Any]) -> dict[str, Any]:
    after = snapshot(app_dir)
    files, complete = new_files(before['at'])
    app = str(Path(app_dir)).lower()
    files = [f for f in files if not f.lower().startswith(app)]
    old = before.get('pids') or {}
    net, running = _guard(online, set()), {}
    for pid, (p, t) in sorted(_guard(processes, {}).items()):
        if old.get(str(pid)) != t:
            running[p] = running.get(p, False) or pid in net
    items = compare(before, after, files, running)
    missing = sorted(set(before['failed']) | set(after['failed'])) + ([] if complete else ['arquivos (parcial)'])
    count = {k: sum(i['level'] == k for i in items) for k in LABEL}
    return {'session': session, 'items': items, 'count': count, 'not_checked': missing, 'made_at': int(time.time())}


def to_html(rep: dict[str, Any]) -> str:
    e, s = html.escape, rep['session']
    color = {'danger': '#b91c1c', 'check': '#a16207', 'ok': '#15803d'}
    rows = ''.join(f'<div class="i" style="border-left:6px solid {color[i["level"]]}"><b style="color:{color[i["level"]]}">{LABEL[i["level"]]}</b><h3>{e(i["kind"])}: {e(i["name"])}</h3><p>{e(i["detail"])}</p>{"<p><b>O que fazer:</b> " + e(i["do"]) + "</p>" if i["do"] else ""}</div>' for i in rep['items'])
    day = lambda t: time.strftime('%d/%m/%Y %H:%M', time.localtime(t))
    files = ''.join(f'<li>{"Enviado para fora" if f["event"] == "file_sent" else "Recebido aqui"}: {e(f["path"])}</li>' for f in s.get('files', []))
    miss = f'<p><b>Não foi possível conferir:</b> {e(", ".join(rep["not_checked"]))}.</p>' if rep['not_checked'] else ''
    return f'''<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>Relatório do acesso remoto</title><style>body{{font:16px/1.5 Segoe UI,Arial,sans-serif;max-width:820px;margin:24px auto;padding:0 16px;color:#111}}h1{{font-size:24px}}h3{{margin:4px 0;font-size:16px;overflow-wrap:anywhere}}.i{{background:#f8fafc;padding:10px 14px;margin:10px 0}}p{{margin:4px 0;overflow-wrap:anywhere}}</style>
<h1>Relatório do acesso remoto</h1><p><b>Quem acessou:</b> {e(s["peer"])}<br><b>Quando:</b> {day(s["start"])} até {day(s["end"])}<br><b>Permissões:</b> {e(s["perms"])}<br><b>Como terminou:</b> {e(s["reason"])}</p>
<p><b>{rep["count"]["danger"]}</b> para verificar já, <b>{rep["count"]["check"]}</b> duvidosos, <b>{rep["count"]["ok"]}</b> parecem seguros.</p>{rows or "<p>Nenhuma mudança encontrada.</p>"}{"<h2>Arquivos transferidos</h2><ul>" + files + "</ul>" if files else ""}{miss}
<p style="font-size:13px;color:#475569">Este relatório compara o computador antes e depois do acesso. Ele ajuda, mas não garante que não haja ameaça. Programas que você mesmo abriu ou atualizações automáticas também podem aparecer aqui. Na dúvida, faça uma verificação completa no antivírus e troque suas senhas por outro aparelho.</p></html>'''


def save(rep: dict[str, Any], app_dir: Path) -> Path:
    folder = Path(app_dir) / 'remote_reports'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime('relatorio_%Y%m%d_%H%M%S.html', time.localtime(rep['made_at']))
    path.write_text(to_html(rep), encoding='utf-8')
    return path
