"""End to end: two separate panels (two app folders, two servers, two browsers) joined by a local meeting point.
Real WebRTC between the browsers. The screen is a drawn picture and the mouse/keyboard are recorded, never used for real.
Run: python test_remote_e2e_v160.py   (needs playwright and Chrome)"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ['NEXUS_DISABLE_ACTIVATION_PING'] = '1'
import desktop_control
import nexus_entitlement as ent
import nexus_remote_session as rs
import nexus_ui
from test_remote_session_v160 import Notice, Owner, Sink

ROOMS, SEEN = {}, []


class Meeting(BaseHTTPRequestHandler):
    """Same contract as the online meeting point."""
    def log_message(self, *a):
        pass

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        SEEN.append(d)
        box = ROOMS.setdefault(d['room'], [])
        if d['op'] == 'put':
            box.append({'n': len(box) + 1, 'side': d['side'], 'blob': d['blob']})
            out = {'ok': True}
        else:
            out = {'msgs': [{'n': m['n'], 'blob': m['blob']} for m in box if m['side'] == d['side'] and m['n'] > d['after']]}
        raw = json.dumps(out).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


FAKE_SCREEN = """
navigator.mediaDevices.getDisplayMedia = async () => {
  const c=document.createElement('canvas');c.width=1920;c.height=1080;const x=c.getContext('2d');let n=0;
  setInterval(()=>{x.fillStyle=n++%2?'#123456':'#654321';x.fillRect(0,0,1920,1080);x.fillStyle='#fff';x.font='120px sans-serif';x.fillText('TELA '+n,300,500);},33);
  const s=c.captureStream(30),t=s.getVideoTracks()[0],g=t.getSettings.bind(t);
  t.getSettings=()=>({...g(),width:1920,height:1080,displaySurface:window.__surface||'monitor'});return s;};
"""


class Side:
    def __init__(self, base, name, browser, fake=False, free=False):
        self.dir = base / name
        self.ws = self.dir / 'pasta'
        self.ws.mkdir(parents=True)
        (self.dir / 'app').mkdir()
        pol = self.dir / 'app' / 'owner_policy.json'
        if free:
            desktop_control.grant(self.dir / 'app' / 'access.json', self.ws)
        else:
            ent.grant_owner_policy(pol, [self.ws])
        self.sink = Sink()
        real = rs.RemoteSessionManager
        nexus_ui.RemoteSessionManager = lambda d, roots: setattr(self, 'mgr', real(d, roots=roots, sink=self.sink, notice=Notice, owner=Owner, reporter=rs.FakeReporter())) or self.mgr
        self.srv, self.url, _ = nexus_ui.make_ui_server(policy_getter=lambda: self.dir / 'app' / 'access.json', owner_policy_getter=lambda: pol, grant_fn=lambda *a: None,
                                                        revoke_fn=lambda p: None, register_fn=lambda c: None, rollback_fn=lambda *a, **k: None, assets_dir=Path(__file__).parent)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.errors = []
        self.page = browser.new_context(viewport={'width': 1400, 'height': 900}, accept_downloads=True).new_page()
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))
        if fake:
            self.page.add_init_script(FAKE_SCREEN)
        self.page.goto(self.url)
        self.page.wait_for_timeout(1500)
        self.page.evaluate("document.getElementById('meshPairPanel').classList.remove('hidden');document.querySelectorAll('.view').forEach(v=>v.classList.toggle('hidden',!v.contains(document.getElementById('meshPairPanel'))))")


def until(fn, limit=30, what=''):
    end = time.time() + limit
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError('tempo esgotado: ' + what)


def click(page, sel):
    page.evaluate('s=>document.querySelector(s).click()', sel)


def text(page, sel):
    return page.evaluate('s=>document.querySelector(s).textContent', sel)


def connect(h, g, level='full', name='Ana'):
    click(h.page, '#rsHostStart')
    code = until(lambda: text(h.page, '#rsCode'), what='codigo')
    g.page.fill('#rsGuestName', name)
    g.page.fill('#rsGuestCode', code)
    click(g.page, '#rsGuestGo')
    until(lambda: h.mgr.status()['state'] == 'pending', what='pedido')
    until(lambda: name in text(h.page, '#rsAskWho'), what='pergunta')
    h.page.wait_for_selector('#rsAsk:not(.hidden)')
    h.page.check(f'input[name=rsLevel][value={level}]')
    return code


def main():
    from playwright.sync_api import sync_playwright
    ok = []

    def passed(msg):
        ok.append(msg)
        print('OK', msg, flush=True)

    mt = ThreadingHTTPServer(('127.0.0.1', 0), Meeting)
    threading.Thread(target=mt.serve_forever, daemon=True).start()
    os.environ['NEXUS_MEETING_URL'] = f'http://127.0.0.1:{mt.server_port}/'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, sync_playwright() as p:
        b1, b2 = (p.chromium.launch(channel='chrome', headless=True, args=['--disable-features=WebRtcHideLocalIpsWithMdns']) for _ in range(2))
        h, g = Side(Path(td), 'controlado', b1, True), Side(Path(td), 'controlador', b2)
        (h.ws / 'relatorio.txt').write_text('conteudo de la', encoding='utf8')

        code = connect(h, g)
        assert h.mgr.status()['state'] == 'pending' and not h.sink.calls
        passed('codigo + pergunta com o nome; nada liberado antes do aceite')
        t0 = time.time()
        h.page.click('#rsAccept')
        g.page.wait_for_selector('#rsView:not(.hidden)', timeout=40000)
        passed(f'aceite e ligacao direta em {time.time() - t0:.1f} s')
        until(lambda: g.page.evaluate("document.getElementById('rsVideo').videoWidth") > 0, what='video')
        a = g.page.evaluate("document.getElementById('rsVideo').getVideoPlaybackQuality().totalVideoFrames")
        time.sleep(4)
        n = g.page.evaluate("document.getElementById('rsVideo').getVideoPlaybackQuality().totalVideoFrames") - a
        size = g.page.evaluate("[rsVideo.videoWidth,rsVideo.videoHeight]")
        assert n >= 20, n
        passed(f'video ao vivo {size[0]}x{size[1]}, {n / 4:.0f} quadros por segundo')

        box = g.page.evaluate("(()=>{const r=rsVideo.getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")
        lat = []
        for i in range(10):
            h.sink.calls.clear()
            t0 = time.perf_counter()
            g.page.mouse.move(box[0] + box[2] * (.3 + i * .04), box[1] + box[3] * .5)
            until(lambda: h.sink.calls, 5, 'mouse')
            lat.append((time.perf_counter() - t0) * 1000)
            time.sleep(0.05)
        g.page.mouse.click(box[0] + box[2] * .5, box[1] + box[3] * .25)
        until(lambda: ('button', 0, False) in h.sink.calls, what='clique')
        mv = [c for c in h.sink.calls if c[0] == 'move'][-1]
        assert abs(mv[1] - .5) < .01 and abs(mv[2] - .25) < .01, mv
        g.page.mouse.click(box[0] + box[2] * .5, box[1] + box[3] * .25, button='right')
        until(lambda: ('button', 2, False) in h.sink.calls, what='botao direito')
        g.page.mouse.wheel(0, 240)
        until(lambda: any(c[0] == 'wheel' and c[1] < 0 for c in h.sink.calls), what='rolagem')
        passed(f'mouse no ponto certo, 2 botoes e rolagem; atraso mediano {sorted(lat)[5]:.0f} ms')
        g.page.keyboard.type('Ol4 mundo')
        g.page.keyboard.insert_text('ação ç €')
        g.page.keyboard.press('Control+C')
        g.page.keyboard.press('Enter')
        until(lambda: ('key', 13, False) in h.sink.calls, what='enter')
        typed = ''.join(c[1] for c in h.sink.calls if c[0] == 'text')
        assert typed == 'Ol4 mundoação ç €', typed
        assert ('key', 17, True) in h.sink.calls and ('key', 67, True) in h.sink.calls and ('key', 17, False) in h.sink.calls
        passed('teclado com acentos, Ctrl+C e Enter')

        click(g.page, '#rsFilesBtn')
        until(lambda: g.page.evaluate("document.querySelectorAll('#rsList button').length"), what='lista')
        ls = g.page.evaluate("api('remote-session/status').then(()=>0)")
        g.page.evaluate("p=>{window.__p=p}", str(h.ws))
        h.mgr.perms = frozenset({'control', 'files'})  # partial: only the authorized folder is listed
        click(g.page, '#rsFilesBtn')
        click(g.page, '#rsFilesBtn')
        until(lambda: 'pasta' in text(g.page, '#rsList'), what='pasta liberada')
        g.page.click('#rsList button')
        until(lambda: 'relatorio.txt' in text(g.page, '#rsList'), what='arquivo')
        with g.page.expect_download() as dl:
            g.page.click('#rsList button:has-text("relatorio.txt")')
        assert Path(dl.value.path()).read_text(encoding='utf8') == 'conteudo de la'
        big = os.urandom(3_000_000)
        src = Path(td) / 'foto.bin'
        src.write_bytes(big)
        t0 = time.time()
        g.page.set_input_files('#rsPick', str(src))
        until(lambda: (h.ws / 'foto.bin').exists(), 60, 'envio')
        assert (h.ws / 'foto.bin').read_bytes() == big
        passed(f'baixar e enviar arquivo identicos (3 MB em {time.time() - t0:.1f} s)')

        r = h.page.evaluate("api('revoke',{}).then(()=>'aceito').catch(e=>e.message)")
        assert 'Bloqueado' in r, r
        passed('plano, pastas e permissoes do app travados durante o controle')

        h.sink.calls.clear()
        Owner.last.mouse(moved=60)
        g.page.mouse.move(box[0] + 200, box[1] + 200)
        until(lambda: 'dono' in text(g.page, '#rsViewInfo'), 5, 'aviso de prioridade do dono')
        assert not h.sink.calls
        time.sleep(2.2)
        g.page.mouse.move(box[0] + 260, box[1] + 220)
        until(lambda: h.sink.calls, 5, 'volta do controle')
        passed('dono mexe no mouse: visitante para na hora, e volta 2 s depois')

        Notice.last.up = False  # the person clicks the red notice
        t0 = time.time()
        until(lambda: h.mgr.status()['state'] == 'idle', 5, 'fim')
        cut = time.time() - t0
        g.page.wait_for_selector('#rsView', state='hidden', timeout=10000)
        h.sink.calls.clear()
        g.page.evaluate("document.getElementById('rsVideo').dispatchEvent(new PointerEvent('pointermove',{clientX:50,clientY:50}))")
        time.sleep(0.5)
        assert not h.sink.calls
        passed(f'encerrar no aviso corta o acesso em {cut:.1f} s e fecha a tela do outro lado')

        h.page.wait_for_selector('#rsReport:not(.hidden)', timeout=5000)
        until(lambda: 'Nenhuma mudança' in text(h.page, '#rsRepList'), 15, 'relatorio')
        click(h.page, '#rsRepClose')
        passed('relatorio aparece para o dono quando o acesso termina')
        g.page.fill('#rsGuestCode', code)
        click(g.page, '#rsGuestGo')
        time.sleep(5)
        assert h.mgr.status()['state'] == 'idle'
        click(g.page, '#rsLeave')
        time.sleep(0.5)
        passed('codigo usado nao serve de novo')

        connect(h, g, 'view', 'Bia')
        h.page.click('#rsRefuse')
        until(lambda: 'recusou' in text(g.page, '#rsGuestMsg'), 15, 'recusa')
        assert h.mgr.status()['state'] == 'idle'
        passed('recusar funciona e avisa o outro lado')

        connect(h, g, 'view', 'Bia')
        h.page.click('#rsAccept')
        g.page.wait_for_selector('#rsView:not(.hidden)', timeout=40000)
        h.sink.calls.clear()
        g.page.mouse.click(700, 400)
        g.page.keyboard.type('abc')
        g.page.evaluate("0")
        time.sleep(1)
        assert not h.sink.calls and g.page.evaluate("document.getElementById('rsCtrlBtn').disabled")
        click(g.page, '#rsLeave')
        until(lambda: h.mgr.status()['state'] == 'idle', 10, 'sair')
        passed('so ver: mouse e teclado nao passam; sair pelo outro lado encerra')

        h.page.evaluate("window.__surface='window'")
        connect(h, g, 'full', 'Caio')
        h.page.click('#rsAccept')
        until(lambda: h.mgr.status()['state'] == 'idle', 15, 'janela em vez de tela')
        passed('escolher so uma janela nao libera o mouse')

        blobs = [d['blob'] for d in SEEN if d['op'] == 'put']
        import base64
        assert all(b'sdp' not in base64.b64decode(b) and b'Ana' not in base64.b64decode(b) for b in blobs)
        assert code.replace('-', '') not in json.dumps(SEEN) and code not in json.dumps(SEEN)
        passed('o ponto de encontro so viu mensagens cifradas, nunca o codigo')
        assert not h.errors and not g.errors, (h.errors, g.errors)
        passed('nenhum erro de JavaScript nos dois paineis')
        fh, fg = Side(Path(td), 'host_free', b1, True, free=True), Side(Path(td), 'guest_free', b2, free=True)
        for host, guest, who in ((fh, g, 'quem controla'), (h, fg, 'quem libera')):
            host.page.evaluate("window.__surface='monitor'")
            connect(host, guest, 'view', 'Dani')
            host.page.click('#rsAccept')
            guest.page.wait_for_selector('#rsView:not(.hidden)', timeout=40000)
            click(guest.page, '#rsLeave')
            until(lambda: host.mgr.status()['state'] == 'idle', 10, 'sair')
            passed('basta um lado com plano: ' + who)
        click(fh.page, '#rsHostStart')
        c2 = until(lambda: text(fh.page, '#rsCode'), what='codigo')
        fg.page.fill('#rsGuestName', 'Eva')
        fg.page.fill('#rsGuestCode', c2)
        click(fg.page, '#rsGuestGo')
        until(lambda: 'Basta um' in text(fg.page, '#rsGuestMsg'), 20, 'aviso de plano')
        until(lambda: 'Basta um' in text(fh.page, '#rsHostMsg'), 20, 'aviso de plano no outro lado')
        assert fh.mgr.status()['state'] == 'idle' and fh.page.evaluate("document.getElementById('rsAsk').classList.contains('hidden')")
        passed('nenhum dos dois com plano: recusa clara nos dois lados, sem pedir aceite')
        assert not fh.errors and not fg.errors, (fh.errors, fg.errors)
        b1.close()
        b2.close()
    print(f'RESULTADO: {len(ok)} de 19 verificacoes aprovadas')
    return 0


if __name__ == '__main__':
    sys.exit(main())
