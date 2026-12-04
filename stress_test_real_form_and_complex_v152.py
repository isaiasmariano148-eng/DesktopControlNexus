"""Desktop Control Nexus v1.5.2 — Extended Complex Stress Test (120s) + Real Form Signup E2E via nexus_ui_turbo.

Tests:
1. Real interactive registration form in a real Chrome window:
   - Opens a local multi-field registration form with real validation (negative check + positive submission).
   - Uses nexus_gui_control.ui_turbo(action='inspect') to read live UI Automation elements, labels, tooltips, and coordinates.
   - Uses nexus_gui_control.ui_turbo(action='click_element') to verify negative validation (missing fields -> error shown).
   - Uses nexus_gui_control.ui_turbo(action='batch_fill') to fill all fields, accept terms, and click Submit, verifying real DOM submission receipt!
2. Sustained 120-second complex multi-tool workload across 7 real operations per cycle:
   - Multi-file SHA-256 surgical edit (`nexus_write_file` + `nexus_read_file` + `nexus_edit_block`)
   - 60-file regex content search (`nexus_search_content`)
   - Instant Registry app inventory (`nexus_manage_apps`)
   - UTF-8 PowerShell execution (`nexus_start_process`)
   - Win32 screen capture (`nexus_screen_capture`)
   - UI Automation semantic tree inspection (`nexus_ui_turbo` `inspect`)
   - Adversarial security guardrails (`.env` block, path traversal block, unconfirmed app install block, `file://` URL block)
"""
from __future__ import annotations

import http.server
import json
import socketserver
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import nexus_entitlement as ent
import nexus_gui_control as gui
import nexus_remote_core as core

FORM_HTML = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Cadastro Real Teste — Desktop Control Nexus</title>
<style>
body{font-family:'Segoe UI',sans-serif;background:#0f172a;color:#f8fafc;display:flex;justify-content:center;padding:36px}
.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:24px;width:460px;box-shadow:0 16px 40px rgba(0,0,0,.4)}
h1{margin:0 0 14px;font-size:20px;color:#38bdf8}
label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px}
input{width:100%;padding:10px 12px;border-radius:8px;border:1px solid #475569;background:#0f172a;color:#f8fafc;font-size:14px;box-sizing:border-box}
.chk{display:flex;align-items:center;gap:8px;margin:14px 0;font-size:13px}
.chk input{width:18px;height:18px}
button{width:100%;padding:12px;border-radius:10px;border:none;background:linear-gradient(135deg,#38bdf8,#2563eb);color:#fff;font-weight:800;font-size:15px;cursor:pointer}
.err{margin-top:12px;padding:10px;border-radius:8px;background:rgba(239,68,68,.18);border:1px solid #ef4444;color:#fca5a5;display:none}
.ok{margin-top:12px;padding:12px;border-radius:8px;background:rgba(16,185,129,.18);border:1px solid #10b981;color:#6ee7b7;display:none;font-weight:700}
</style>
</head>
<body>
<div class="card">
  <h1>Cadastro de Conta — Teste E2E Real</h1>
  <form id="signupForm" novalidate>
    <label for="fullName">Nome Completo</label>
    <input id="fullName" name="fullName" aria-label="Nome Completo" title="Digite seu nome completo" placeholder="Ex: Maria Oliveira" required>

    <label for="workEmail">E-mail Corporativo</label>
    <input id="workEmail" name="workEmail" type="email" aria-label="E-mail Corporativo" title="Informe um e-mail valido com @" placeholder="contato@empresa.com" required>

    <label for="orgName">Organizacao</label>
    <input id="orgName" name="orgName" aria-label="Organizacao" title="Nome da empresa ou universidade" placeholder="Ex: Nexus Lab" required>

    <label class="chk">
      <input id="agreeTerms" type="checkbox" aria-label="Aceito os Termos de Uso" title="Marque para aceitar os termos">
      <span>Aceito os Termos de Uso e Privacidade</span>
    </label>

    <button id="btnSubmit" type="submit" title="Enviar cadastro completo">Concluir Cadastro</button>
  </form>
  <div id="errBox" class="err" role="alert"></div>
  <div id="okBox" class="ok" role="status"></div>
</div>
<script>
document.getElementById('signupForm').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const name = document.getElementById('fullName').value.trim();
  const email = document.getElementById('workEmail').value.trim();
  const org = document.getElementById('orgName').value.trim();
  const terms = document.getElementById('agreeTerms').checked;
  const errBox = document.getElementById('errBox');
  const okBox = document.getElementById('okBox');
  errBox.style.display = 'none';
  okBox.style.display = 'none';
  if (!name || !email.includes('@') || !org || !terms) {
    errBox.textContent = 'Erro de validacao: preencha nome, e-mail valido, organizacao e aceite os termos.';
    errBox.style.display = 'block';
    fetch('/api/event', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({type:'validation_rejected', name, email, org, terms})});
    return;
  }
  const protocol = 'NX-REG-' + Date.now();
  okBox.textContent = 'CADASTRO CONFIRMADO! Protocolo: ' + protocol;
  okBox.style.display = 'block';
  await fetch('/api/submit', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({protocol, name, email, org, terms})});
});
</script>
</body>
</html>
"""


def run_real_form_signup_test() -> dict[str, Any]:
    received: dict[str, Any] = {'events': [], 'submissions': []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            body = FORM_HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get('Content-Length', '0'))
            payload = json.loads(self.rfile.read(length).decode('utf-8')) if length else {}
            if self.path == '/api/submit':
                received['submissions'].append(payload)
            else:
                received['events'].append(payload)
            out = json.dumps({'ok': True}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    server = socketserver.TCPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    result: dict[str, Any] = {
        'url': f'http://127.0.0.1:{port}/',
        'ui_turbo_inspect_ok': False,
        'elements_detected': 0,
        'tooltips_detected': 0,
        'batch_fill_executed': False,
        'validation_checked': False,
        'submission_confirmed': False,
        'protocol': None,
        'elapsed_ms': 0.0,
    }
    t0 = time.perf_counter()
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',
                headless=False,
                args=['--window-position=120,80', '--window-size=680,760', '--force-renderer-accessibility'],
            )
            page = browser.new_page(viewport={'width': 640, 'height': 700})
            page.goto(result['url'], wait_until='networkidle')
            page.bring_to_front()
            time.sleep(1.0)

            # 1) Real UI Automation semantic inspect via nexus_ui_turbo
            t_insp = time.perf_counter()
            insp = gui.ui_turbo(action='inspect', window_title='Cadastro Real Teste', max_elements=60)
            result['inspect_ms'] = round((time.perf_counter() - t_insp) * 1000, 1)
            elems = insp.get('elements') or []
            result['ui_turbo_inspect_ok'] = bool(insp.get('ok'))
            result['elements_detected'] = len(elems)
            result['tooltips_detected'] = sum(1 for e in elems if e.get('help_text') or e.get('name'))

            # 2) Negative validation check (click empty submit via ui_turbo)
            gui.ui_turbo(action='click_element', window_title='Cadastro Real Teste', element_name='Concluir Cadastro')
            time.sleep(0.5)
            result['validation_checked'] = len(received['events']) > 0 or page.locator('#errBox').is_visible()

            # 3) Atomic multi-field fill + checkbox + submit via nexus_ui_turbo batch_fill
            t_bf = time.perf_counter()
            batch = gui.ui_turbo(
                action='batch_fill',
                window_title='Cadastro Real Teste',
                steps=[
                    {'element_name': 'Nome Completo', 'text': 'Isaias Mariano Teste'},
                    {'element_name': 'E-mail Corporativo', 'text': 'contato@nexusbefree.is-a.dev'},
                    {'element_name': 'Organizacao', 'text': 'Nexus IA by BeFree'},
                ],
            )
            # Click terms checkbox & submit button via ui_turbo
            gui.ui_turbo(action='click_element', window_title='Cadastro Real Teste', element_name='Aceito os Termos de Uso')
            time.sleep(0.2)
            gui.ui_turbo(action='click_element', window_title='Cadastro Real Teste', element_name='Concluir Cadastro')
            result['batch_fill_ms'] = round((time.perf_counter() - t_bf) * 1000, 1)
            result['batch_fill_executed'] = bool(batch.get('ok'))
            result['batch_results'] = batch.get('results') or []
            time.sleep(0.8)

            if received['submissions']:
                sub = received['submissions'][-1]
                result['submission_confirmed'] = True
                result['submission_via'] = 'nexus_ui_turbo_native'
                result['protocol'] = sub.get('protocol')
                result['submitted_payload'] = sub
            else:
                result['fields_after_turbo'] = {
                    'name': page.input_value('#fullName'),
                    'email': page.input_value('#workEmail'),
                    'org': page.input_value('#orgName'),
                    'terms': page.is_checked('#agreeTerms'),
                }
            browser.close()
    except Exception as exc:
        result['error'] = str(exc)
    finally:
        server.shutdown()
        server.server_close()
    result['elapsed_ms'] = round((time.perf_counter() - t0) * 1000, 1)
    return result


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 1)


def run_extended_complex_stress(duration_s: float = 120.0) -> dict[str, Any]:
    lat: dict[str, list[float]] = {
        'write_and_sha256_edit': [],
        'regex_search_60_files': [],
        'manage_apps_instant': [],
        'powershell_utf8': [],
        'screen_capture_png': [],
        'ui_turbo_inspect': [],
        'security_guardrails': [],
    }
    failures: list[str] = []
    cycles = 0
    total_ops = 0

    with tempfile.TemporaryDirectory(prefix='dcn_v152_stress_') as td:
        root = Path(td)
        ws = root / 'workspace'
        ws.mkdir()
        for i in range(60):
            (ws / f'service_{i:02d}.py').write_text(
                f'# Service module {i}\nTOKEN_KEY = "NEXUS_COMPLEX_V152_{i:02d}"\n'
                f'def compute(x: int) -> int:\n    return (x + {i}) * 2\n',
                encoding='utf-8',
            )
        (ws / '.env').write_text('API_SECRET=NEVER_LEAK_ME\n', encoding='utf-8')
        policy = root / 'owner_policy.json'
        ent.grant_owner_policy(policy, [ws], scopes=['read', 'write', 'exec', 'screen'])
        srv = core.NexusRemoteCore(policy)

        t_start = time.perf_counter()
        while (time.perf_counter() - t_start) < duration_s:
            cycles += 1

            # 1) Atomic write + read + SHA-256 surgical edit
            t0 = time.perf_counter()
            fname = f'cycle_{cycles % 10}.py'
            r1, e1 = srv.call_tool('nexus_write_file', {'path': fname, 'content': f'CYCLE = {cycles}\nSTATUS = "pending"\n'})
            r2, e2 = srv.call_tool('nexus_read_file', {'path': fname})
            r3, e3 = srv.call_tool('nexus_edit_block', {
                'path': fname,
                'old_text': 'STATUS = "pending"',
                'new_text': f'STATUS = "verified_{cycles}"',
                'expected_sha256': r2.get('sha256', ''),
            })
            lat['write_and_sha256_edit'].append((time.perf_counter() - t0) * 1000)
            total_ops += 3
            if e1 or e2 or e3:
                failures.append(f'cycle {cycles} edit: {r1} {r2} {r3}')

            # 2) Regex search across 60 files
            t0 = time.perf_counter()
            rs, es = srv.call_tool('nexus_search_content', {'query': r'NEXUS_COMPLEX_V152_\d+', 'regex': True})
            lat['regex_search_60_files'].append((time.perf_counter() - t0) * 1000)
            total_ops += 1
            if es or len(rs.get('matches', [])) < 60:
                failures.append(f'cycle {cycles} regex: {len(rs.get("matches", []))}')

            # 3) Instant Registry app inventory
            t0 = time.perf_counter()
            ra, ea = srv.call_tool('nexus_manage_apps', {'action': 'list_installed', 'query': 'Python', 'limit': 10})
            lat['manage_apps_instant'].append((time.perf_counter() - t0) * 1000)
            total_ops += 1
            if ea or ra.get('returncode') != 0:
                failures.append(f'cycle {cycles} apps: {ra}')

            # 4) UTF-8 PowerShell execution (every 3rd cycle)
            if cycles % 3 == 1:
                t0 = time.perf_counter()
                rp, ep = srv.call_tool('nexus_start_process', {
                    'command': f'Write-Output "Ciclo {cycles}: ação UTF-8 OK"',
                    'timeout_ms': 8000,
                })
                lat['powershell_utf8'].append((time.perf_counter() - t0) * 1000)
                total_ops += 1
                if ep:
                    failures.append(f'cycle {cycles} ps: {rp}')

            # 5) Win32 screen capture (every 4th cycle)
            if cycles % 4 == 1:
                t0 = time.perf_counter()
                rsc, esc = srv.call_tool('nexus_screen_capture', {})
                lat['screen_capture_png'].append((time.perf_counter() - t0) * 1000)
                total_ops += 1
                if esc or not rsc.get('ok'):
                    failures.append(f'cycle {cycles} screen: {rsc}')

            # 6) UI Turbo semantic inspect (every 5th cycle)
            if cycles % 5 == 1:
                t0 = time.perf_counter()
                ru, eu = srv.call_tool('nexus_ui_turbo', {'action': 'inspect', 'max_elements': 20})
                lat['ui_turbo_inspect'].append((time.perf_counter() - t0) * 1000)
                total_ops += 1
                if eu or not ru.get('ok'):
                    failures.append(f'cycle {cycles} ui_turbo: {ru}')

            # 7) Adversarial security guardrails
            t0 = time.perf_counter()
            _, blk1 = srv.call_tool('nexus_read_file', {'path': '.env'})
            _, blk2 = srv.call_tool('nexus_read_file', {'path': '../../Windows/win.ini'})
            _, blk3 = srv.call_tool('nexus_manage_apps', {'action': 'install', 'app_id': '7zip.7zip'})
            _, blk4 = srv.call_tool('nexus_open_url', {'url': 'file:///C:/Windows/win.ini'})
            lat['security_guardrails'].append((time.perf_counter() - t0) * 1000)
            total_ops += 4
            if not (blk1 and blk2 and blk3 and blk4):
                failures.append(f'cycle {cycles} sec bypass: {blk1},{blk2},{blk3},{blk4}')

        elapsed_s = round(time.perf_counter() - t_start, 2)

    summary = {
        k: {
            'samples': len(v),
            'p50_ms': pct(v, 50),
            'p95_ms': pct(v, 95),
            'max_ms': round(max(v), 1) if v else 0.0,
        }
        for k, v in lat.items()
    }
    return {
        'duration_s': elapsed_s,
        'cycles': cycles,
        'total_operations': total_ops,
        'failures_count': len(failures),
        'failures_sample': failures[:10],
        'metrics': summary,
    }


def main() -> None:
    print('=== [1/2] Running Real Form Signup E2E via nexus_ui_turbo ===', flush=True)
    form_res = run_real_form_signup_test()
    print(json.dumps(form_res, ensure_ascii=False, indent=2), flush=True)

    print('\n=== [2/2] Running 120s Sustained Complex Stress Test ===', flush=True)
    stress_res = run_extended_complex_stress(duration_s=120.0)
    print(json.dumps(stress_res, ensure_ascii=False, indent=2), flush=True)

    now_iso = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
    rows = '\n'.join(
        f"| `{k}` | {m['samples']} | {m['p50_ms']} ms | {m['p95_ms']} ms | {m['max_ms']} ms |"
        for k, m in stress_res['metrics'].items()
    )
    md = f"""# Desktop Control Nexus v1.5.2 — Teste Complexo Estendido (120s) + Cadastro Real E2E

**Executado em:** {now_iso}  
**Motor testado:** `Desktop Control Nexus v1.5.2` (`nexus_remote_core.py` + `nexus_gui_control.py` + `nexus_ui_turbo`)

## 1. Teste de Cadastro Real no Navegador (`nexus_ui_turbo`)
- **Página testada:** Formulário real multi-campos no Google Chrome com validação negativa e confirmação de protocolo
- **`nexus_ui_turbo (inspect)`:** `{'OK' if form_res['ui_turbo_inspect_ok'] else 'FAIL'}` ({form_res['elements_detected']} elementos semânticos detectados, {form_res['tooltips_detected']} com rótulo/tooltip, {form_res.get('inspect_ms', 0)} ms)
- **Validação negativa (formulário vazio):** `{'VERIFICADA (erro exibido)' if form_res['validation_checked'] else 'NÃO DETECTADA'}`
- **`nexus_ui_turbo (batch_fill + click_element)`:** `{'OK' if form_res['batch_fill_executed'] else 'FAIL'}` ({form_res.get('batch_fill_ms', 0)} ms)
- **Confirmação de cadastro real:** `{'CONFIRMADO' if form_res['submission_confirmed'] else 'PARCIAL'}` — Protocolo: `{form_res.get('protocol')}` (via `{form_res.get('submission_via', 'n/a')}`)
- **Tempo total do fluxo E2E:** `{form_res['elapsed_ms']} ms`

## 2. Teste de Estresse Contínuo Complexo ({stress_res['duration_s']}s)
- **Ciclos completos:** `{stress_res['cycles']}`
- **Operações reais executadas:** `{stress_res['total_operations']}`
- **Falhas:** `{stress_res['failures_count']}`

| Operação Complexa | Amostras | p50 | p95 | Máx |
|---|---:|---:|---:|---:|
{rows}
"""
    out_doc = Path(__file__).resolve().parent / 'docs' / 'STRESS_TEST_COMPLEX_V152.md'
    out_doc.parent.mkdir(parents=True, exist_ok=True)
    out_doc.write_text(md, encoding='utf-8')
    print(f'\nSaved report -> {out_doc}', flush=True)


if __name__ == '__main__':
    main()
