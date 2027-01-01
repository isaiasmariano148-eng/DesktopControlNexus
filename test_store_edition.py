"""Store edition: no self-update, no own copy, and a manifest that Windows can read."""
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent / 'store'))
import build_msix
import desktop_control as d
import nexus_updater as u
from nexus_store import alias_path, is_store_package

RELEASE = {'version': '99.0.0', 'changelog': ''}


class StoreEdition(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve()

    def test_normal_copy_is_not_a_store_package(self):
        self.assertFalse(is_store_package())

    def test_store_copy_never_looks_for_or_applies_updates(self):
        upd = u.AutoUpdater(self.dir, '1.0.0')
        with mock.patch.object(u, 'is_store_package', return_value=True), \
                mock.patch.object(u, 'fetch_latest_release', return_value=RELEASE) as fetch, \
                mock.patch.object(upd, 'download_and_stage') as stage, \
                mock.patch.object(u.threading, 'Thread') as thread:
            upd.trigger_background_check(apply_to=self.dir / 'x.exe')
            self.assertEqual(upd.check_and_stage_if_due(force=True)['reason'], 'store_managed')
            for call in (upd.apply_staged, upd.schedule_live_swap_and_relaunch):
                with self.assertRaisesRegex(u.UpdateDenied, 'Microsoft Store'):
                    call(self.dir / 'x.exe')
        fetch.assert_not_called()
        stage.assert_not_called()
        thread.assert_not_called()

    def test_store_copy_registers_the_alias_and_keeps_no_copy(self):
        with mock.patch.object(d, 'is_store_package', return_value=True), \
                mock.patch.object(d.sys, 'frozen', True, create=True), \
                mock.patch.object(d, 'install_candidate') as install:
            self.assertEqual(d.install_exe(), str(alias_path()))
            with self.assertRaisesRegex(d.Denied, 'Microsoft Store'):
                d.restore_previous(self.dir / 'x.exe', confirmed=True)
        install.assert_not_called()

    def test_manifest_takes_the_partner_center_values(self):
        root = ET.fromstring(build_msix.manifest({'STORE_NAME': '123Nexus.App', 'STORE_PUBLISHER': 'CN=A&B'}))
        ident = root.find('{*}Identity')
        self.assertEqual((ident.get('Name'), ident.get('Publisher'), ident.get('Version')), ('123Nexus.App', 'CN=A&B', d.VERSION + '.0'))
        for image in ('StoreLogo', 'Square44x44Logo', 'Square150x150Logo', 'Wide310x150Logo'):
            self.assertTrue((Path(build_msix.ROOT) / 'store' / 'Assets' / f'{image}.png').is_file())


if __name__ == '__main__':
    unittest.main()
