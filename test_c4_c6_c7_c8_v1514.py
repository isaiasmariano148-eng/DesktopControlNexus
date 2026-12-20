import json, tempfile, time, unittest
from pathlib import Path
from nexus_entitlement import (
    EntitlementDenied,
    cancel_commercial_license_at_period_end,
    get_plan_operational_limits,
    sign_commercial_license,
    validate_addon_selection_for_edition,
    verify_commercial_license,
)
from nexus_device_mesh import DeviceMeshError, DeviceMeshStore
from nexus_updater import AutoUpdater, UpdateDenied
import nexus_ui


class TestOwnerMasterListC4C6C7C8(unittest.TestCase):
    def test_c4_shutdown_button_removed_from_ui(self):
        src = Path(__file__).with_name('nexus_ui.py').read_text(encoding='utf-8')
        self.assertNotIn('id="btnShutdownApp"', src)
        self.assertNotIn("confirm('Encerrar o painel local agora?')", src)

    def test_c6_rollback_requires_reason_logs_and_pins_7_days_then_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            upd = AutoUpdater(Path(tmp), '1.5.13')
            with self.assertRaises(UpdateDenied):
                upd.record_rollback_with_reason('curto')
            t0 = 1_800_000_000
            rec = upd.record_rollback_with_reason('Falha ao abrir planilha grande na versao nova', now=t0)
            self.assertEqual(rec['pin_expires_at'], t0 + 7 * 86400)
            self.assertTrue(upd.is_rollback_pin_active(now=t0 + 3 * 86400))
            self.assertFalse(upd.is_rollback_pin_active(now=t0 + 7 * 86400 + 1))
            lines = (Path(tmp) / 'rollback_reasons.jsonl').read_text(encoding='utf-8').strip().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn('planilha grande', json.loads(lines[0])['reason'])

    def test_c7_plan_limits_and_antibypass_mesh_and_addons(self):
        # Free cannot buy Booster or chain PCs
        with self.assertRaises(EntitlementDenied):
            validate_addon_selection_for_edition('local_free', {'booster_turbo_forms': 1})
        with self.assertRaises(EntitlementDenied):
            validate_addon_selection_for_edition('pro', {'extra_pc': 2})  # Pro max = 1
        ok_pro = validate_addon_selection_for_edition('pro', {'booster_turbo_forms': 1, 'extra_actions': 1, 'extra_pc': 1})
        self.assertEqual(ok_pro['effective_monthly_ceiling'], 200_000)
        # Even business_black has a strict monthly ceiling
        lim_black = get_plan_operational_limits('business_black')
        self.assertEqual(lim_black['hard_monthly_ceiling'], 1_800_000)
        # Mesh store enforces plan max_devices
        with tempfile.TemporaryDirectory() as tmp:
            mesh = DeviceMeshStore(Path(tmp))
            inv = mesh.create_pairing_invite()
            with self.assertRaises(DeviceMeshError):
                mesh.pair_device_with_code(code=inv['code'], device_name='PC Secundario', max_devices=0)
            res = mesh.pair_device_with_code(code=inv['code'], device_name='PC Secundario', max_devices=1)
            self.assertTrue(res['ok'])
            inv2 = mesh.create_pairing_invite()
            with self.assertRaises(DeviceMeshError):
                mesh.pair_device_with_code(code=inv2['code'], device_name='PC Terceiro', max_devices=1)

    def test_c8_cancel_keeps_paid_access_until_period_end_then_free(self):
        secret = 's' * 32
        t0 = 1_800_000_000
        exp = t0 + 20 * 86400
        lic = sign_commercial_license({'account_id': 'u-1', 'edition': 'ultra', 'issued_at': t0, 'expires_at': exp, 'market': 'BR'}, secret)
        out = cancel_commercial_license_at_period_end(lic, secret, reason='pause', now=t0 + 86400)
        self.assertTrue(out['cancel_at_period_end'])
        self.assertFalse(out['auto_renew'])
        # Mid-period: still ULTRA!
        mid = verify_commercial_license(out['license_record'], secret, now=t0 + 10 * 86400)
        self.assertEqual(mid['edition'], 'ultra')
        self.assertTrue(mid['cancel_at_period_end'])
        self.assertFalse(mid['auto_renew'])
        # After period end: automatically downgrades to local_free with zero new charge!
        after = verify_commercial_license(out['license_record'], secret, now=exp + 1)
        self.assertEqual(after['edition'], 'local_free')
        self.assertEqual(after['downgraded_from'], 'ultra')


if __name__ == '__main__':
    unittest.main()
