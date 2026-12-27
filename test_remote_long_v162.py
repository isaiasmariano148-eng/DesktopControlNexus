"""A whole remote session, from the accept to the time limit, between two real computers on two networks.
Run one side on each computer:  python test_remote_long_v162.py host|guest SOME-SHARED-WORD 15|30|60|120|240
Every minute: the picture must be moving and the mouse of the visitor must reach the controlled PC."""
import ctypes
import ctypes.wintypes
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from test_remote_two_machines_v160 import OUT, STATS, Relay, panel, passed, text, until

CLOCK = "import tkinter as tk,time\nr=tk.Tk();r.geometry('420x120+30+30');r.attributes('-topmost',True)\nl=tk.Label(r,font=('Segoe UI',40));l.pack()\ndef t():\n l.config(text=time.strftime('%H:%M:%S'));r.after(500,t)\nt();r.mainloop()"
WATCH = "window.__states=[];window.__pc.addEventListener('connectionstatechange',()=>window.__states.push([Math.round(performance.now()/1000),window.__pc.connectionState]))"


def host(p, base, relay, minutes):
    clock = subprocess.Popen([sys.executable, '-c', CLOCK])
    pg, mgr = panel(p, base, base, False, ['--use-fake-ui-for-media-stream', '--window-position=0,300'])
    try:
        pg.click('#rsHostStart')
        relay.put({'k': 'code', 'code': until(lambda: text(pg, '#rsCode'), what='codigo')})
        pg.wait_for_selector('#rsAsk:not(.hidden)', timeout=280000)
        pg.check('input[name=rsLevel][value=full]')
        pg.select_option('#rsMinutes', str(minutes))
        pg.click('#rsAccept')
        until(lambda: mgr.status()['state'] == 'active', 200, 'aceite: ' + text(pg, '#rsHostMsg'))
        start, moved, seen, last = time.time(), 0, 0, None
        until(lambda: pg.evaluate('window.__pc?.connectionState') == 'connected', 100, 'ligacao direta')
        print('ligacao', pg.evaluate(STATS), flush=True)
        while mgr.status()['state'] == 'active':
            assert time.time() - start < minutes * 60 + 90, 'passou do limite e continuou aberta'
            time.sleep(1)
            if time.time() - start < (seen + 1) * 60:
                continue
            pt = ctypes.wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
            seen, moved, last = seen + 1, moved + ((pt.x, pt.y) != last), (pt.x, pt.y)
            if seen % 15 == 0:
                print(f'minuto {seen}: mouse chegou em {moved} de {seen}', pg.evaluate(STATS), flush=True)
        took = (time.time() - start) / 60
        assert abs(took - minutes) < 1.5, f'durou {took:.1f} min em vez de {minutes}'
        passed(f'a sessao durou {took:.1f} min e encerrou sozinha no limite')
        assert moved >= seen * .95, (moved, seen)
        passed(f'mouse do visitante chegou em {moved} de {seen} minutos')
    finally:
        clock.kill()


def guest(p, base, relay, minutes):
    code = relay.get('code', 400)['code']
    pg, _ = panel(p, base, base, True, [])
    pg.fill('#rsGuestName', 'Visitante')
    pg.fill('#rsGuestCode', code)
    pg.click('#rsGuestGo')
    until(lambda: pg.evaluate("!rsView.classList.contains('hidden')"), 420, 'ligacao: ' + text(pg, '#rsGuestMsg'))
    until(lambda: pg.evaluate('rsVideo.videoWidth') > 0, 60, 'video')
    pg.evaluate(WATCH)
    start = moving = time.time()
    frames, worst, n = 0, 0, 0
    while pg.evaluate("!rsView.classList.contains('hidden')"):
        assert time.time() - start < minutes * 60 + 120, 'a tela continuou aberta depois do limite'
        now = pg.evaluate('rsVideo.getVideoPlaybackQuality().totalVideoFrames')
        if now > frames:
            frames, moving = now, time.time()
        elif pg.evaluate("window.__pc.connectionState") == 'connected':
            worst = max(worst, time.time() - moving)
        if n % 10 == 0:
            x, y, w, h = pg.evaluate("(()=>{const r=rsVideo.getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")
            if w:
                pg.mouse.move(x + w * (.3 + n // 10 % 7 * .06), y + h * (.4 + n // 10 % 5 * .05))
        if n % 300 == 0:
            print(f'{(time.time() - start) / 60:.0f} min: {frames} quadros, maior parada {worst:.0f} s', pg.evaluate(STATS), flush=True)
        n += 1
        time.sleep(3)
    took = (time.time() - start) / 60
    states = [s for s in pg.evaluate('window.__states') if s[1] not in ('closed',)]
    print('mudancas da ligacao:', states, flush=True)
    assert abs(took - minutes) < 2, f'durou {took:.1f} min em vez de {minutes}'
    passed(f'a tela ficou aberta {took:.1f} min e fechou no limite')
    assert worst < 20, f'imagem parada por {worst:.0f} s'
    passed(f'imagem sempre viva: {frames} quadros, maior parada {worst:.0f} s')
    drops = [s for s in states if s[1] in ('disconnected', 'failed') and s[0] < states[-1][0]]
    assert not drops, drops
    passed('nenhuma queda da ligacao durante a sessao')


def main():
    from playwright.sync_api import sync_playwright
    side, word, minutes = sys.argv[1], sys.argv[2], int(sys.argv[3])
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, sync_playwright() as p:
        (host if side == 'host' else guest)(p, Path(td), Relay(word, side), minutes)
    print(f'RESULTADO {side}: sessao de {minutes} minutos aprovada', flush=True)


if __name__ == '__main__':
    ctypes.windll.user32.SetProcessDPIAware()
    main()
