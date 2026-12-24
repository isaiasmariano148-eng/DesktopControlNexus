"""The update started from the app screen must really swap the EXE, or fail and say so."""
from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import nexus_updater
from desktop_control import create_windows_shortcuts, ps_quote
from nexus_updater import AutoUpdater, UpdateDenied

OLD, NEW = b'MZold_version', b'MZnew_version'


class SwapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = pathlib.Path(tmp.name) / 'João $HOME'
        (self.app / 'staged_updates').mkdir(parents=True)
        self.target = self.app / 'DesktopControlNexus.exe'
        self.target.write_bytes(OLD)
        staged = self.app / 'staged_updates' / 'DesktopControlNexus-1.1.0.exe'
        staged.write_bytes(NEW)
        self.upd = AutoUpdater(self.app, '1.0.0')
        self.upd.save_state({'staged_version': '1.1.0', 'staged_path': str(staged), 'staged_sha256': hashlib.sha256(NEW).hexdigest()})

    def test_swaps_before_returning_and_opens_new_version(self):
        with patch('nexus_updater._run_self_check', return_value=True), patch('nexus_updater._start_app') as start:
            res = self.upd.schedule_live_swap_and_relaunch(self.target)
        self.assertEqual(self.target.read_bytes(), NEW)
        self.assertEqual((self.app / 'DesktopControlNexus.previous.exe').read_bytes(), OLD)
        self.assertEqual(res['applying_version'], '1.1.0')
        start.assert_called_once_with(self.target)

    def test_locked_file_raises_keeps_old_and_does_not_reopen(self):
        with patch('nexus_updater._run_self_check', return_value=True), patch('nexus_updater._start_app') as start, \
                patch('nexus_updater.os.replace', side_effect=self._deny_target(nexus_updater.os.replace)), \
                patch.object(pathlib.Path, 'rename', side_effect=PermissionError('locked')):
            with self.assertRaises(UpdateDenied):
                self.upd.schedule_live_swap_and_relaunch(self.target)
        self.assertEqual(self.target.read_bytes(), OLD)
        start.assert_not_called()
        st = self.upd.load_state()
        self.assertEqual((st['last_result'], st['last_applied_version']), ('pending_restart_locked', None))

    def _deny_target(self, real):
        def replace(src, dst):
            if pathlib.Path(dst).name == 'DesktopControlNexus.exe':
                raise PermissionError('locked')
            return real(src, dst)
        return replace

    def test_false_success_left_by_old_versions_is_shown_as_failure(self):
        self.upd.save_state({'last_result': 'applying_restart', 'last_applied_version': '1.1.0'})
        st = self.upd.load_state()
        self.assertIsNone(st['last_applied_version'])
        self.assertIn('1.1.0', st['last_error'])
        self.assertEqual(AutoUpdater(self.app, '1.1.0').load_state()['last_applied_version'], '1.1.0')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_real_process_really_starts(self):
        out = self.app / 'started.txt'
        real = subprocess.Popen
        cmd = ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', f'Set-Content -LiteralPath {ps_quote(out)} -Value ok']
        with patch('nexus_updater.subprocess.Popen', side_effect=lambda a, **k: self.__dict__.setdefault('p', real(cmd, **k))):
            nexus_updater._start_app(self.target)
        self.p.wait(60)
        self.assertTrue(out.is_file())

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_slow_self_check_ends_the_whole_tree(self):
        bat = self.app / 'slow.cmd'
        bat.write_text('@ping -n 41 127.0.0.1 >nul\n')
        self.assertFalse(nexus_updater._run_self_check(bat, timeout=2))
        left = subprocess.run(['powershell.exe', '-NoProfile', '-Command', "@(Get-CimInstance Win32_Process -Filter \"Name='PING.EXE'\" | ? CommandLine -match '-n 41').Count"], capture_output=True, text=True)
        self.assertEqual(left.stdout.strip(), '0')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_shortcut_with_accent_in_path(self):
        with patch.dict('os.environ', {'APPDATA': str(self.app)}):
            made = create_windows_shortcuts(self.target, start_menu=True, desktop=False)
        self.assertTrue(pathlib.Path(made['start_menu']).is_file())


if __name__ == '__main__':
    unittest.main()
