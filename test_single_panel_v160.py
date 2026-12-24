"""Opening the app 5 times on a slow PC: one server and one tab. No real browser is opened."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

CHILD = r'''
import os, sys, time
from pathlib import Path
import nexus_ui
port, folder = int(sys.argv[1]), Path(sys.argv[2])
nexus_ui.FIXED_UI_PORT = port
nexus_ui._is_fixed_ui_alive.__defaults__ = (port, 5.0)
def log(x):
    with open(folder / 'log.txt', 'a') as fh: fh.write(x + '\n')
os.startfile = lambda url: log('tab')
real = nexus_ui.make_ui_server
def slow(**k):
    s, u, t = real(**k)
    get = s.RequestHandlerClass.do_GET
    def do_GET(self):
        time.sleep(3); get(self)
    s.RequestHandlerClass.do_GET = do_GET
    log('server')
    return s, u, t
nexus_ui.make_ui_server = slow
nexus_ui.launch_dashboard(policy_getter=lambda: folder / 'access.json', owner_policy_getter=lambda: folder / 'owner_policy.json', grant_fn=None, revoke_fn=None,
                          register_fn=None, rollback_fn=None, assets_dir=Path('.'))
'''


@unittest.skipUnless(os.name == 'nt', 'Windows')
class SinglePanel(unittest.TestCase):
    def test_five_launches_one_server_one_tab_and_takeover(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        env = dict(os.environ, NEXUS_DISABLE_ACTIVATION_PING='1')
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            def run():
                return subprocess.Popen([sys.executable, '-B', '-c', CHILD, str(port), td], cwd=Path(__file__).parent, env=env, creationflags=0x08000000)
            procs = [run() for _ in range(5)]
            try:
                end = time.time() + 60
                while sum(p.poll() is None for p in procs) > 1 and time.time() < end:
                    time.sleep(0.3)
                alive = [p for p in procs if p.poll() is None]
                log = (Path(td) / 'log.txt').read_text().split()
                self.assertEqual((len(alive), log.count('server'), log.count('tab')), (1, 1, 1))
                # when the owner closes (for example, an update), the next copy takes over
                nxt = run()
                time.sleep(1)
                alive[0].kill()
                procs.append(nxt)
                end = time.time() + 30
                while (Path(td) / 'log.txt').read_text().split().count('server') < 2 and time.time() < end:
                    time.sleep(0.3)
                self.assertEqual((Path(td) / 'log.txt').read_text().split().count('server'), 2)
            finally:
                for p in procs:
                    if p.poll() is None:
                        p.kill()


if __name__ == '__main__':
    unittest.main()
