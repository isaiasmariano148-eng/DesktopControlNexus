"""Tests for v1.4.1 SessionGuard (official account login, idle auto-offline, human challenge),
nexus_manage_apps guardrails, and official MCP Tool Annotations across all 34 tools."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from nexus_entitlement import grant_owner_policy
from nexus_remote_core import NexusRemoteCore
from nexus_session_guard import SessionGuard, SessionGuardDenied


class SessionGuardAndAppsV141Tests(unittest.TestCase):
    def test_session_login_idle_auto_offline_and_human_challenge_unlock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app_dir = Path(td)
            sg = SessionGuard(app_dir)
            st0 = sg.status()
            self.assertFalse(st0['authenticated'])

            # Official account login (e.g. GitHub) with 15 min idle timeout
            sg.login_account('github', 'isaiasmariano148-eng', 'isaias@example.com', idle_timeout_minutes=15)
            t0 = int(time.time())
            st1 = sg.status(now=t0 + 60)
            self.assertTrue(st1['authenticated'])
            self.assertTrue(st1['online'])
            self.assertFalse(st1['locked_idle'])

            # After 20 min idle (> 15 min), session auto-locks OFFLINE
            st_idle = sg.status(now=t0 + 20 * 60)
            self.assertTrue(st_idle['locked_idle'])
            self.assertFalse(st_idle['online'])
            with self.assertRaises(SessionGuardDenied):
                sg.touch_activity(now=t0 + 20 * 60)

            # Human verification 6-digit challenge unlocks session (within 5-min TTL)
            ch = sg.create_human_challenge('unlock_session')
            self.assertEqual(len(ch['challenge_code']), 6)
            with self.assertRaises(SessionGuardDenied):
                sg.verify_human_challenge('000000')
            st_unlocked = sg.verify_human_challenge(ch['challenge_code'])
            self.assertTrue(st_unlocked['online'])
            self.assertFalse(st_unlocked['locked_idle'])

            # Tampering with session_guard.json fails closed
            raw = json.loads((app_dir / 'session_guard.json').read_text(encoding='utf-8'))
            raw['account_handle'] = 'attacker'
            (app_dir / 'session_guard.json').write_text(json.dumps(raw), encoding='utf-8')
            st_tampered = sg.status()
            self.assertFalse(st_tampered['authenticated'])
            self.assertTrue(st_tampered['tamper_detected'])

    def test_all_34_tools_have_official_mcp_annotations_and_app_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'ws'
            root.mkdir()
            policy = Path(td) / 'owner_policy.json'
            grant_owner_policy(policy, [root], scopes=['read', 'write', 'exec', 'screen'])
            core = NexusRemoteCore(policy)

            schemas = core.tool_schemas(include_pro=True)
            self.assertEqual(len(schemas), 39)
            names = {s['name'] for s in schemas}
            self.assertIn('nexus_manage_apps', names)
            self.assertIn('nexus_ui_turbo', names)
            for s in schemas:
                ann = s.get('annotations')
                self.assertIsInstance(ann, dict, f"Missing annotations on {s['name']}")
                for k in ('readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint'):
                    self.assertIn(k, ann, f"Missing {k} on {s['name']}")

            # Anything that can change or trigger something must say so, in the code and in the published manifest
            harmless = {'nexus_create_directory', 'nexus_mouse_move', 'nexus_mouse_scroll', 'nexus_focus_window',
                        'nexus_open_url', 'nexus_read_screen_text', 'nexus_report_issue'}
            for s in schemas:
                ann = s['annotations']
                self.assertEqual(ann['destructiveHint'], not ann['readOnlyHint'] and s['name'] not in harmless, s['name'])
            manifest = json.loads((Path(__file__).resolve().parent / 'mcpb-manifest.json').read_text(encoding='utf8'))
            self.assertEqual({t['name']: t['annotations'] for t in manifest['tools']},
                             {s['name']: s['annotations'] for s in schemas})

            # Install without confirm_app_id MUST be refused
            res, is_err = core.call_tool('nexus_manage_apps', {'action': 'install', 'app_id': '7zip.7zip'})
            self.assertTrue(is_err)
            self.assertIn('confirm_app_id', str(res))

            # Malicious shell injection in app_id MUST be refused
            res2, is_err2 = core.call_tool('nexus_manage_apps', {'action': 'install', 'app_id': 'foo & calc.exe', 'confirm_app_id': 'foo & calc.exe'})
            self.assertTrue(is_err2)

            # Idle-locked session blocks elevated tool calls
            sg = SessionGuard(policy.parent)
            sg.login_account('google', 'user@example.com', idle_timeout_minutes=5)
            # Force last_activity_at 1 hour in the past
            st = sg.load()
            st['last_activity_at'] = int(time.time()) - 3600
            sg._save(st)
            res3, is_err3 = core.call_tool('nexus_write_file', {'path': 'a.txt', 'content': 'hi'})
            self.assertTrue(is_err3)
            self.assertIn('OFFLINE', str(res3))


if __name__ == '__main__':
    unittest.main()
