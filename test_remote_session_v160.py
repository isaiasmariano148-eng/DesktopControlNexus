"""Attended remote control rules (no real mouse, keyboard or window is used here)."""
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path

from nexus_remote_core import CoreDenied, check_command_safety
import time
import nexus_remote_report as rep
from nexus_remote_session import CODE_TTL, EXTEND, LONGEST, MAGIC, SILENCE_LIMIT, FakeReporter, RemoteSessionDenied, RemoteSessionManager, meeting_call


class Sink:
    def __init__(self, monitors=((0, 0, 1920, 1080),)):
        self.calls, self._m, self.clip = [], list(monitors), 'lá'

    def monitors(self):
        return self._m

    def move(self, x, y, rect):
        self.calls.append(('move', x, y, rect))

    def button(self, n, d):
        self.calls.append(('button', n, d))

    def wheel(self, v, h=False):
        self.calls.append(('wheel', v, h))

    def key(self, v, d):
        self.calls.append(('key', v, d))

    def text(self, s):
        self.calls.append(('text', s))

    def clipboard(self, action, text=''):
        if action == 'set':
            self.clip = text
        return self.clip


class Notice:
    opens = True

    def __init__(self, *args):
        self.args, self.up = args, True
        Notice.last = self

    def wait_visible(self):
        return Notice.opens

    def alive(self):
        return self.up

    def close(self):
        self.up = False

    on_button, until = False, None

    def on_extend_button(self):
        return self.on_button

    def set_until(self, until):
        self.until = until


class Owner:
    works = True

    def __init__(self, on_event):
        self.fire, self.on = on_event, True
        Owner.last = self

    def start(self):
        return Owner.works

    def stop(self):
        self.on = False

    def mouse(self, moved=0, buttons=0, real=True, extra=0):
        self.fire({'kind': 'mouse', 'real': real, 'extra': extra, 'buttons': buttons, 'moved': moved})

    def key(self, vk, down=True, real=True, extra=0):
        self.fire({'kind': 'key', 'real': real, 'extra': extra, 'vk': vk, 'down': down})


class RemoteSessionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name).resolve()
        self.root = self.dir / 'liberada'
        self.root.mkdir()
        (self.root / 'a.txt').write_text('ola', encoding='utf8')
        (self.root / '.env').write_text('SEGREDO=1', encoding='utf8')
        (self.dir / 'fora.txt').write_text('x', encoding='utf8')
        self.now, self.sink = 1_000_000.0, Sink()
        Notice.opens = True
        self.m = RemoteSessionManager(self.dir / 'app', roots=lambda: [self.root], sink=self.sink, notice=Notice, clock=lambda: self.now, watch=False, owner=Owner, reporter=FakeReporter())
        Owner.works = True

    def start(self, perms=('control',), minutes=15, screen=True):
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        sid = self.m.host_accept(list(perms), minutes)['sid']
        if screen:
            self.m.set_screen(sid, 1920, 1080)
        return sid

    def one(self, sid, **ev):
        r = self.m.apply(sid, [ev])['replies']
        return r[0] if r else None

    def test_nothing_works_before_accept_or_with_wrong_session(self):
        for step in (lambda: self.m.host_request('x', 'y'), lambda: self.m.host_accept([], 15), lambda: self.m.apply('', [{'t': 'x', 's': 'a'}])):
            self.assertRaises(RemoteSessionDenied, step)
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        self.assertRaises(RemoteSessionDenied, self.m.apply, '', [{'t': 'x', 's': 'a'}])
        self.m.host_accept(['control'], 15)
        for sid in ('', 'errado', 'ç', None):
            self.assertRaises(RemoteSessionDenied, self.m.apply, sid, [{'t': 'x', 's': 'a'}])
        self.assertEqual(self.sink.calls, [])

    def test_code_is_single_use_random_and_expires(self):
        codes = {self.m.host_start()['code'] for _ in range(50)}
        self.assertEqual(len(codes), 50)
        self.assertRegex(codes.pop(), r'^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$')
        self.m.host_request('Ana', 'NOTE')
        self.assertRaises(RemoteSessionDenied, self.m.host_request, 'Intruso', 'PC')
        self.m.host_refuse()
        self.m.host_start()
        self.now += CODE_TTL
        self.assertRaises(RemoteSessionDenied, self.m.host_request, 'Ana', 'NOTE')
        self.assertEqual(self.m.status()['state'], 'idle')

    def test_refuse_blocks_accept(self):
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        self.m.host_refuse()
        self.assertRaises(RemoteSessionDenied, self.m.host_accept, ['control'], 15)

    def test_no_notice_no_access(self):
        Notice.opens = False
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        self.assertRaises(RemoteSessionDenied, self.m.host_accept, ['control'], 15)
        self.assertEqual(self.m.status()['state'], 'idle')

    def test_closing_notice_time_limit_and_silence_end_the_session(self):
        for reason, act in (('ended_here', lambda: setattr(Notice.last, 'up', False)),
                            ('time_limit', lambda: self.pass_time(15 * 60)),
                            ('connection_lost', lambda: self.pass_time(61 + SILENCE_LIMIT))):
            with self.subTest(reason):
                sid = self.start()
                act()
                self.assertRaises(RemoteSessionDenied, self.m.apply, sid, [{'t': 'x', 's': 'a'}])
                self.assertEqual(self.m.status(), {'state': 'idle', 'reason': reason})
                self.assertFalse(Notice.last.up)
        self.assertNotIn(('text', 'a'), self.sink.calls)

    def test_new_access_while_the_last_report_is_still_being_made(self):
        import threading
        gate, slow = threading.Event(), FakeReporter.after

        class Slow(FakeReporter):
            def after(self, before, app_dir, session):
                gate.wait(10)
                return slow(self, before, app_dir, session)
        self.m.reporter = Slow()
        self.start()
        self.m.end()
        sid = self.start()
        gate.set()
        time.sleep(0.5)
        self.assertEqual(self.m.report, {'state': 'none'})  # the old report does not show up as the new one
        self.assertTrue(self.m.base_file.is_file())  # and does not delete the new starting picture
        self.m.beat(sid)
        self.m.end()

    def test_no_starting_picture_no_access(self):
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        self.m.app_dir = self.dir / 'fora.txt'  # a file: nothing can be saved inside it
        self.assertRaises(RemoteSessionDenied, self.m.host_accept, ['control'], 15)
        self.assertEqual(self.m.state, 'idle')
        self.assertFalse(Notice.last.up)
        self.m.app_dir = self.dir / 'app'

    def pass_time(self, s):
        self.now += s

    def test_beat_keeps_alive_only_until_limit(self):
        sid = self.start(minutes=15)
        for _ in range(89):
            self.now += 10
            self.m.beat(sid)
        self.now += 10
        self.assertRaises(RemoteSessionDenied, self.m.beat, sid)

    def test_permissions_are_enforced_here(self):
        sid = self.start(perms=())
        for ev in ({'t': 'm', 'x': .5, 'y': .5}, {'t': 'b', 'n': 0, 'd': True}, {'t': 'w', 'v': 120}, {'t': 'k', 'v': 65, 'd': True}, {'t': 'x', 's': 'a'},
                   {'t': 'cb_get'}, {'t': 'cb_set', 'text': 'x'}, {'t': 'ls'}, {'t': 'get', 'path': str(self.root / 'a.txt')}, {'t': 'put', 'dir': str(self.root), 'name': 'b', 'size': 1}):
            self.assertIn('permiss', self.one(sid, **ev)['error'])
        self.assertEqual(self.sink.calls, [])
        self.m.end()
        self.m.host_start()
        self.m.host_request('Ana', 'NOTE')
        self.assertRaises(RemoteSessionDenied, self.m.host_accept, ['tudo'], 15)
        self.assertRaises(RemoteSessionDenied, self.m.host_accept, ['control'], 9999)

    def test_input_and_release_on_end(self):
        sid = self.start()
        self.m.apply(sid, [{'t': 'm', 'x': .25, 'y': .5}, {'t': 'b', 'n': 0, 'd': True, 'x': .3, 'y': .5}, {'t': 'k', 'v': 17, 'd': True}, {'t': 'x', 's': 'ação €'}])
        self.assertIn(('move', .25, .5, (0, 0, 1920, 1080)), self.sink.calls)
        self.assertIn(('text', 'ação €'), self.sink.calls)
        self.m.end()
        self.assertEqual(self.sink.calls[-2:], [('key', 17, False), ('button', 0, False)])

    def test_bad_input_is_refused(self):
        sid = self.start()
        for ev in ({'t': 'm', 'x': 2, 'y': 0}, {'t': 'm', 'x': float('nan'), 'y': 0}, {'t': 'b', 'n': 9, 'd': True}, {'t': 'k', 'v': 999, 'd': True}, {'t': 'k'}, {'t': 'exec', 'cmd': 'calc'}, {}):
            self.assertIn('error', self.one(sid, **ev))
        self.assertEqual(self.sink.calls, [])
        self.assertRaises(RemoteSessionDenied, self.m.apply, sid, [{}] * 201)

    def test_unknown_monitor_never_clicks(self):
        self.sink._m = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]
        sid = self.start()
        self.assertIn('monitor', self.one(sid, t='b', n=0, d=True, x=.5, y=.5)['error'])
        self.sink._m = [(0, 0, 1920, 1080), (1920, 0, 3286, 768)]
        self.assertTrue(self.m.set_screen(sid, 1366, 768)['control'])
        self.one(sid, t='m', x=0, y=0)
        self.assertEqual(self.sink.calls[-1][3], (1920, 0, 3286, 768))

    def test_files_partial_stays_in_folders_and_never_overwrites(self):
        sid = self.start(perms=('files',))
        self.assertEqual([i['path'] for i in self.one(sid, t='ls')['items']], [str(self.root)])
        self.assertEqual(base64.b64decode(self.one(sid, t='get', path=str(self.root / 'a.txt'))['data']), b'ola')
        for bad in (self.dir / 'fora.txt', self.root / '..' / 'fora.txt', self.root / '.env', '\\\\servidor\\x', 'a.txt', ''):
            self.assertIn('error', self.one(sid, t='get', path=str(bad)), bad)
        big = os.urandom(150_000)
        up = self.one(sid, t='put', dir=str(self.root), name='..\\..\\a.txt', size=len(big))
        self.assertEqual(up['name'], 'a (1).txt')
        for i in range(0, len(big), 65536):
            self.one(sid, t='data', up=up['up'], data=base64.b64encode(big[i:i + 65536]).decode())
        self.assertEqual(self.one(sid, t='done', up=up['up'])['name'], 'a (1).txt')
        self.assertEqual((self.root / 'a (1).txt').read_bytes(), big)
        self.assertEqual((self.root / 'a.txt').read_text(), 'ola')
        up = self.one(sid, t='put', dir=str(self.root), name='meio.bin', size=10)
        self.assertIn('error', self.one(sid, t='data', up=up['up'], data=base64.b64encode(b'x' * 11).decode()))
        self.one(sid, t='put', dir=str(self.root), name='meio.bin', size=10)
        self.m.end()
        self.assertEqual([p.name for p in self.root.iterdir() if 'meio' in p.name], [])

    def test_full_access_reaches_other_folders_but_not_secrets(self):
        sid = self.start(perms=('files_all',))
        self.assertNotIn('error', self.one(sid, t='get', path=str(self.dir / 'fora.txt')))
        self.assertIn('protegido', self.one(sid, t='get', path=str(self.root / '.env'))['error'])

    def test_record_has_facts_but_no_typed_text(self):
        sid = self.start(perms=('control', 'clipboard'))
        self.m.apply(sid, [{'t': 'x', 's': 'minha-senha'}, {'t': 'cb_set', 'text': 'colado-secreto'}])
        self.m.end()
        log = (self.dir / 'app' / 'remote_sessions.jsonl').read_text(encoding='utf8')
        self.assertNotIn('minha-senha', log)
        self.assertNotIn('colado-secreto', log)
        ev = [json.loads(x) for x in log.splitlines()]
        self.assertEqual([e['event'] for e in ev][:2], ['started', 'ended'])
        self.assertEqual((ev[0]['peer'], ev[1]['events']), ('Ana (NOTE)', 2))

    def test_names_cannot_fake_the_question(self):
        self.m.host_start()
        q = self.m.host_request('Banco\u202e\n\x00' + 'x' * 200, '')['request']
        self.assertNotRegex(q['name'], '[\x00-\x1f\u202e]')
        self.assertLessEqual(len(q['name']), 60)
        self.assertEqual(q['pc'], 'PC')

    def test_meeting_only_forwards_well_formed_notes(self):
        for bad in ({'op': 'put', 'room': '../x', 'side': 'host', 'blob': 'A' * 20}, {'op': 'del', 'room': 'a' * 32, 'side': 'host'},
                    {'op': 'put', 'room': 'a' * 32, 'side': 'host', 'blob': '<script>' * 4}, {'op': 'put', 'room': 'a' * 32, 'side': 'host', 'blob': 'A' * 24001}):
            self.assertRaises(RemoteSessionDenied, meeting_call, bad, 'http://127.0.0.1:9/')


    # --- the owner always wins ---
    def test_owner_input_pauses_visitor_and_releases_keys(self):
        sid = self.start()
        self.m.apply(sid, [{'t': 'k', 'v': 17, 'd': True}])
        Owner.last.mouse(moved=40)
        self.assertEqual(self.sink.calls[-1], ('key', 17, False))
        n = len(self.sink.calls)
        self.assertEqual(self.one(sid, t='m', x=.5, y=.5)['t'], 'owner')
        self.m.apply(sid, [{'t': 'b', 'n': 0, 'd': True}, {'t': 'x', 's': 'a'}])
        self.assertEqual(len(self.sink.calls), n)
        self.now += 2.1
        self.one(sid, t='m', x=.5, y=.5)
        self.assertEqual(len(self.sink.calls), n + 1)

    def test_own_events_and_desk_vibration_do_not_pause(self):
        sid = self.start()
        Owner.last.mouse(moved=500, buttons=1, extra=MAGIC, real=False)
        Owner.last.mouse(moved=3)
        self.assertIsNone(self.one(sid, t='x', s='a'))

    def test_program_moving_the_mouse_pauses_visitor_but_gets_no_power(self):
        sid = self.start()
        until = self.m.until
        Notice.last.on_button = True
        Owner.last.mouse(moved=50, buttons=2, real=False)
        for _ in range(4):
            Owner.last.key(0x1B, real=False)
        self.assertEqual((self.m.state, self.m.until), ('active', until))
        self.assertEqual(self.one(sid, t='x', s='a')['t'], 'owner')

    def test_escape_three_times_ends_even_if_visitor_is_acting(self):
        sid = self.start()
        for _ in range(3):
            Owner.last.key(0x1B)
            Owner.last.key(0x1B, down=False)
        self.assertEqual(self.m.status(), {'state': 'idle', 'reason': 'owner_key'})
        self.assertRaises(RemoteSessionDenied, self.m.apply, sid, [{'t': 'x', 's': 'a'}])
        self.assertFalse(Owner.last.on or Notice.last.up)

    def test_only_real_input_adds_time_and_never_past_the_limit(self):
        sid = self.start(minutes=15)
        base = self.m.until
        for ev in ({'t': 'extend'}, {'t': 'k', 'v': 0x78, 'd': True}, {'t': 'k', 'v': 17, 'd': True}, {'t': 'k', 'v': 16, 'd': True}, {'t': 'k', 'v': 0x78, 'd': True}):
            self.one(sid, **ev)
        Owner.last.mouse(buttons=2)
        self.assertEqual(self.m.until, base)
        Notice.last.on_button = True
        Owner.last.mouse(buttons=2)
        self.assertEqual((self.m.until, Notice.last.until), (base + EXTEND, base + EXTEND))
        for vk in (0x11, 0x10, 0x78):
            Owner.last.key(vk)
        self.assertEqual(self.m.until, base + 2 * EXTEND)
        for _ in range(30):
            Owner.last.key(0x78)
        self.assertEqual(self.m.until, self.now + LONGEST)

    def test_no_owner_protection_or_no_before_picture_means_no_access(self):
        Owner.works = False
        self.assertRaises(RemoteSessionDenied, self.start)
        self.assertFalse(Notice.last.up)
        Owner.works = True
        self.m.reporter.before = lambda d: 1 / 0
        self.assertRaises(RemoteSessionDenied, self.start)
        self.assertEqual(self.m.status()['state'], 'idle')

    def test_app_folder_is_out_of_reach(self):
        (self.dir / 'app').mkdir(exist_ok=True)
        (self.dir / 'app' / 'x.txt').write_text('x')
        sid = self.start(perms=('files_all',))
        self.assertIn('protegida', self.one(sid, t='get', path=str(self.dir / 'app' / 'x.txt'))['error'])
        self.assertIn('protegida', self.one(sid, t='put', dir=str(self.dir / 'app'), name='x', size=1)['error'])

    def wait_report(self, m):
        end = time.time() + 10
        while m.report['state'] in ('none', 'building') and time.time() < end:
            time.sleep(.02)
        return m.report

    def test_report_after_end_and_after_app_was_killed(self):
        sid = self.start(perms=('files',))
        self.one(sid, t='get', path=str(self.root / 'a.txt'))
        kept = self.m.base_file.read_text(encoding='utf-8')
        self.m.end()
        r = self.wait_report(self.m)
        self.assertEqual((r['state'], r['session']['peer'], len(r['session']['files'])), ('ready', 'Ana (NOTE)', 1))
        self.m.base_file.write_text(kept, encoding='utf-8')  # as if the app had been closed by force
        r = self.wait_report(RemoteSessionManager(self.dir / 'app', reporter=FakeReporter(), notice=Notice, owner=Owner))
        self.assertIn('fechado durante', r['session']['reason'])
        self.assertFalse(self.m.base_file.exists())


class ReportTests(unittest.TestCase):
    def test_levels(self):
        before = {'failed': [], 'programs': {'Antivirus|1': {'publisher': '', 'icon': '', 'folder': ''}}, 'autorun': {}, 'services': {}, 'tasks': {}, 'certs': ['A'], 'users': ['eu'], 'extensions': {},
                  'settings': {'hosts': '', 'proxy': ' ', 'rdp': '1', 'defender_off': '', 'uac': '1'}, 'app': {'owner_policy.json': 'x'}}
        prog = lambda icon: {'publisher': 'X', 'icon': icon, 'folder': ''}
        after = {**before, 'programs': {'Bom|1': prog('C:\\bom.exe'), 'Estranho|1': prog('C:\\e.exe'), 'AnyDesk|7': prog('C:\\bom.exe')}, 'certs': ['A', 'B'], 'users': ['eu', 'suporte'],
                 'autorun': {'HKCU\\Run\\up': 'powershell -enc AAAA', 'HKCU\\Run\\ok': '"C:\\bom.exe" /s'},
                 'settings': {'hosts': '1.2.3.4 banco.com', 'proxy': '9.9.9.9:80 ', 'rdp': '0', 'defender_off': 'DisableRealtimeMonitoring', 'uac': '1'}, 'app': {'owner_policy.json': 'y'}}
        files = ['C:\\Users\\a\\Downloads\\v.exe', 'C:\\Users\\a\\Downloads\\n.exe', 'C:\\Users\\a\\Downloads\\s.exe']
        sign = lambda paths: {p: ('Valid', 'Empresa') for p in paths if p.endswith(('bom.exe', 's.exe'))}
        got = rep.compare(before, after, files, {'C:\\Users\\a\\AppData\\Local\\Temp\\z.exe': True}, sign=sign, scan=lambda p: {files[0]: True, files[1]: False, files[2]: False})
        level = {i['name']: i['level'] for i in got}
        self.assertEqual([level[k] for k in ('Bom', 'Estranho', 'AnyDesk', 'Antivirus', 'up', 'ok')], ['ok', 'check', 'danger', 'check', 'danger', 'ok'])
        self.assertEqual([level[f] for f in files], ['danger', 'check', 'ok'])
        for name in ('1.2.3.4 banco.com', '9.9.9.9:80', '0', 'DisableRealtimeMonitoring', 'B', 'suporte', 'owner_policy.json', 'C:\\Users\\a\\AppData\\Local\\Temp\\z.exe'):
            self.assertEqual(level[name], 'danger', name)
        self.assertEqual(got[0]['level'], 'danger')
        self.assertTrue(all(i['do'] for i in got if i['level'] == 'danger'))
        self.assertEqual(rep.compare(before, before, [], {}, sign=sign, scan=lambda p: {}), [])

    def test_html_cannot_be_injected(self):
        page = rep.to_html({'session': {'peer': '<script>x</script>', 'start': 0, 'end': 1, 'perms': 'p', 'reason': 'r', 'files': []}, 'count': {'danger': 1, 'check': 0, 'ok': 0}, 'not_checked': [], 'made_at': 1,
                            'items': [{'level': 'danger', 'kind': 'k', 'name': '<img src=x>', 'detail': '"&', 'do': 'd'}]})
        self.assertNotIn('<script', page)
        self.assertNotIn('<img', page)

    @unittest.skipUnless(os.name == 'nt', 'Windows')
    def test_new_file_is_found(self):
        with tempfile.TemporaryDirectory() as td:
            t, old = time.time(), rep.PLACES
            rep.PLACES, rep.folder = (('x', 3),), lambda k: Path(td)
            self.addCleanup(setattr, rep, 'PLACES', old)
            Path(td, 'a', 'b').mkdir(parents=True)
            Path(td, 'a', 'b', 'novo.bat').write_text('rem')
            Path(td, 'foto.txt').write_text('x')
            found = [f for f in rep.new_files(t, 40)[0] if td.lower() in f.lower()]
        self.assertEqual([os.path.basename(f) for f in found], ['novo.bat'])


class CommandGuardTests(unittest.TestCase):
    def test_format_disk_refused_and_format_table_allowed(self):
        for ok in ('Get-Process | Format-Table Name', 'gps | Format-List', 'Get-Date -Format HH:mm', 'npm run format', 'black --format x', 'clang-format C:\\a.c'):
            check_command_safety(ok)
        for bad in ('format C:', 'format /q D:', 'FORMAT.COM e: /fs:ntfs', 'cmd /c "format d: /q"', 'format.exe "E:"', 'Format-Volume -DriveLetter D', 'Clear-Disk -Number 1', 'diskpart', 'bcdedit /set x', 'vssadmin delete shadows'):
            with self.assertRaises(CoreDenied, msg=bad):
                check_command_safety(bad)


if __name__ == '__main__':
    unittest.main()
