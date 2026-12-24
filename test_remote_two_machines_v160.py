"""Two real computers, two networks, real meeting point, real screen, real mouse and keyboard, real report.
Run one side on each computer:  python test_remote_two_machines_v160.py host|guest SOME-SHARED-WORD
Needs playwright and Chrome. Made for throwaway cloud computers (see .github/workflows/remote-two-machines.yml).
The shared word only carries the test code between the two computers; a real person says the code out loud."""
import base64
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ['NEXUS_DISABLE_ACTIVATION_PING'] = '1'
import nexus_entitlement as ent
import nexus_remote_session as rs
import nexus_ui

OUT = Path('two_machines_out')
SAY = 'Ol\u00e1, a\u00e7\u00e3o n\u00ba 1 '
TARGET = r'''
import sys, tkinter as tk
from pathlib import Path
import ctypes; ctypes.windll.user32.SetProcessDPIAware()
r = tk.Tk(); r.geometry('500x160+30+30'); r.attributes('-topmost', True); r.title('ALVO DO TESTE')
t = tk.Text(r, font=('Segoe UI', 16)); t.pack(fill='both', expand=True)
def save():
    Path(sys.argv[1]).write_text(t.get('1.0', 'end-1c'), encoding='utf8'); r.attributes('-topmost', True); r.after(200, save)
save(); r.mainloop()
'''


class Relay:
    """Passes the test code and results between the two computers."""
    def __init__(self, word, side):
        self.room, self.side, self.after = hashlib.sha256(word.encode()).hexdigest()[:32], side, 0

    def put(self, obj):
        rs.meeting_call({'op': 'put', 'room': self.room, 'side': self.side, 'blob': base64.b64encode(json.dumps(obj).encode().ljust(24)).decode()})

    def get(self, kind, limit):
        end = time.time() + limit
        while time.time() < end:
            try:
                for m in rs.meeting_call({'op': 'get', 'room': self.room, 'side': 'guest' if self.side == 'host' else 'host', 'after': self.after})['msgs']:
                    self.after = max(self.after, m['n'])
                    o = json.loads(base64.b64decode(m['blob']))
                    if o['k'] == kind:
                        return o
            except (ValueError, OSError, KeyError) as e:
                print('espera:', e, flush=True)
            time.sleep(1.5)
        raise AssertionError('o outro computador nao respondeu: ' + kind)


def until(fn, limit=30, what=''):
    end = time.time() + limit
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError('tempo esgotado: ' + what)


def text(page, sel):
    return page.evaluate('s=>document.querySelector(s).textContent', sel)


def passed(msg):
    print('OK', msg, flush=True)
    with (OUT / 'resultado.txt').open('a', encoding='utf8') as f:
        f.write('OK ' + msg + '\n')


def panel(p, base, folder, headless, args):
    app = base / 'app'
    app.mkdir(parents=True)
    pol, keep, real = app / 'owner_policy.json', {}, rs.RemoteSessionManager
    ent.grant_owner_policy(pol, [folder])
    nexus_ui.RemoteSessionManager = lambda d, roots: keep.setdefault('m', real(d, roots=roots))
    srv, url, _ = nexus_ui.make_ui_server(policy_getter=lambda: app / 'access.json', owner_policy_getter=lambda: pol, grant_fn=lambda *a: None, revoke_fn=lambda p: None,
                                          register_fn=lambda c: None, rollback_fn=lambda *a, **k: None, assets_dir=Path(__file__).parent)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b = p.chromium.launch(channel='chrome', headless=headless, args=args)
    pg = b.new_context(viewport={'width': 1000, 'height': 620}, accept_downloads=True).new_page()
    pg.on('pageerror', lambda e: print('ERRO JS', e, flush=True))
    pg.add_init_script("{const R=window.RTCPeerConnection;window.RTCPeerConnection=function(c){return window.__pc=new R(c);};window.RTCPeerConnection.prototype=R.prototype;}")
    pg.goto(url)
    pg.wait_for_timeout(1500)
    pg.evaluate("document.getElementById('meshPairPanel').classList.remove('hidden');document.querySelectorAll('.view').forEach(v=>v.classList.toggle('hidden',!v.contains(document.getElementById('meshPairPanel'))))")
    return pg, keep['m']


STATS = """async()=>{const s=[...(await window.__pc.getStats()).values()];const c=s.find(x=>x.type==='candidate-pair'&&x.nominated&&x.state==='succeeded')||{};
const f=i=>{const k=s.find(x=>x.id===i)||{};return [k.candidateType,k.protocol].join(' ')};return {local:f(c.localCandidateId),remoto:f(c.remoteCandidateId),ida_e_volta_ms:Math.round((c.currentRoundTripTime||0)*1000)}}"""


def host(p, base, relay):
    folder = Path.home() / 'Downloads' / 'pasta-do-teste'
    folder.mkdir(parents=True, exist_ok=True)
    typed = base / 'digitado.txt'
    target = subprocess.Popen([sys.executable, '-c', TARGET, str(typed)])
    pg, mgr = panel(p, base, folder, False, ['--use-fake-ui-for-media-stream', '--window-position=0,0'])
    try:
        pg.click('#rsHostStart')
        code = until(lambda: text(pg, '#rsCode'), what='codigo')
        relay.put({'k': 'code', 'code': code})
        pg.wait_for_selector('#rsAsk:not(.hidden)', timeout=280000)
        assert mgr.status()['state'] == 'pending' and 'Visitante' in text(pg, '#rsAskWho')
        passed('pedido chegou pelo ponto de encontro real, com o nome')
        pg.check('#rsPart input[value=files]')
        t0 = time.time()
        pg.click('#rsAccept')
        until(lambda: mgr.status()['state'] == 'active' or text(pg, '#rsHostMsg'), 200, 'aceite')
        until(lambda: mgr.status()['state'] == 'active', 200, 'aceite: ' + text(pg, '#rsHostMsg'))
        print('aviso visivel e acesso liberado em', round(time.time() - t0, 1), 's', flush=True)
        until(lambda: (pg.evaluate("window.__pc?.connectionState") == 'connected') or mgr.status()['state'] == 'idle', 100, 'ligacao direta')
        assert mgr.status()['state'] == 'active', 'a ligacao direta falhou: ' + text(pg, '#rsHostMsg')
        print('ligacao', pg.evaluate(STATS), 'tela', mgr.rect, flush=True)
        l, t, r, b = mgr.rect
        relay.put({'k': 'target', 'x': (200 - l) / (r - l), 'y': (120 - t) / (b - t), 'folder': folder.name})
        try:
            from PIL import ImageGrab
            time.sleep(4)
            ImageGrab.grab().save(OUT / 'tela_controlada.png')
        except Exception as e:
            print('sem foto:', e, flush=True)
        until(lambda: typed.exists() and SAY in typed.read_text(encoding='utf8'), 90, 'texto digitado de la: ' + (typed.read_text(encoding='utf8') if typed.exists() else 'nada'))
        passed('mouse e teclado de verdade: clique na janela certa e texto com acentos escrito nela')
        until(lambda: (folder / 'novo.bat').exists(), 90, 'arquivo enviado')
        passed('arquivo enviado chegou ao computador controlado')
        relay.get('ready', 90)
        mgr.notice.ready.unlink()  # what the red button does
        t0 = time.time()
        until(lambda: mgr.status()['state'] != 'active', 10, 'corte')
        passed(f'botao do aviso corta o acesso em {time.time() - t0:.1f} s')
        rep = until(lambda: mgr.report if mgr.report.get('state') not in ('none', 'building', None) else None, 400, 'relatorio')
        (OUT / 'relatorio.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding='utf8')
        pg.screenshot(path=str(OUT / 'relatorio.png'))
        hit = [i for i in rep['items'] if 'novo.bat' in json.dumps(i, ensure_ascii=False)]
        assert hit and hit[0]['level'] != 'ok', rep.get('count')
        passed(f"relatorio aponta o arquivo novo como '{hit[0]['level']}'; total {rep['count']}")
    finally:
        pg.screenshot(path=str(OUT / 'painel_dono.png'))
        target.kill()
    return 5


def guest(p, base, relay):
    folder = base / 'pasta'
    folder.mkdir()
    code = relay.get('code', 400)['code']
    pg, _ = panel(p, base, folder, True, [])
    try:
        pg.fill('#rsGuestName', 'Visitante')
        pg.fill('#rsGuestCode', code)
        t0 = time.time()
        pg.click('#rsGuestGo')
        until(lambda: pg.evaluate("!rsView.classList.contains('hidden')") or not pg.evaluate("rsGuestGo.disabled"), 420, 'ligacao')
        assert pg.evaluate("!rsView.classList.contains('hidden')"), 'nao ligou: ' + text(pg, '#rsGuestMsg')
        print('ligacao', pg.evaluate(STATS), 'pedido ate ver a tela', round(time.time() - t0, 1), 's', flush=True)
        until(lambda: pg.evaluate('rsVideo.videoWidth') > 0, 30, 'video')
        passed('ligacao direta entre dois computadores em redes diferentes; tela de verdade %sx%s' % tuple(pg.evaluate('[rsVideo.videoWidth,rsVideo.videoHeight]')))
        goal = relay.get('target', 60)
        time.sleep(2)
        pg.screenshot(path=str(OUT / 'visto_pelo_visitante.png'))
        x, y, w, h = pg.evaluate("(()=>{const r=rsVideo.getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")
        pg.mouse.move(x + w * .5, y + h * .5)
        pg.mouse.click(x + w * goal['x'], y + h * goal['y'])
        time.sleep(1)
        pg.keyboard.insert_text(SAY)
        time.sleep(3)
        pg.screenshot(path=str(OUT / 'visto_depois_de_digitar.png'))
        pg.click('#rsFilesBtn')
        until(lambda: goal['folder'] in text(pg, '#rsList'), 30, 'pasta')
        pg.click('#rsList button')
        time.sleep(2)
        bat = base / 'novo.bat'
        bat.write_text('@echo teste', encoding='ascii')
        pg.set_input_files('#rsPick', str(bat))
        until(lambda: 'novo.bat' in text(pg, '#rsList'), 40, 'envio: ' + text(pg, '#rsFileMsg'))
        passed('visitante abriu a pasta autorizada e enviou um arquivo')
        relay.put({'k': 'ready'})
        pg.wait_for_selector('#rsView', state='hidden', timeout=60000)
        passed('a tela some do visitante quando o dono encerra')
    finally:
        pg.screenshot(path=str(OUT / 'painel_visitante.png'))
    return 3


def main():
    from playwright.sync_api import sync_playwright
    side, word = sys.argv[1:3]
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, sync_playwright() as p:
        n = (host if side == 'host' else guest)(p, Path(td), Relay(word, side))
    print(f'RESULTADO {side}: {n} de {n} verificacoes aprovadas', flush=True)
    return 0


if __name__ == '__main__':
    ctypes.windll.user32.SetProcessDPIAware()
    sys.exit(main())
