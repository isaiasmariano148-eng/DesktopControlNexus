"""Comprehensive v1.4.0 tests: Persistent Owner Connection, 48h Client Window, Real GUI Remote Control & Security."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from nexus_entitlement import EntitlementDenied, grant_owner_policy, resolve_policy, revoke_owner_policy
from nexus_remote_core import NexusRemoteCore, VERSION


class TestDesktopControlV14(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'workspace'
        self.root.mkdir(parents=True, exist_ok=True)
        self.policy = Path(self.tmp.name) / 'owner_policy.json'

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_version_and_tool_counts(self) -> None:
        self.assertEqual(VERSION, '1.5.10')
        grant_owner_policy(self.policy, [self.root], rolling_daily_hours=0)
        core = NexusRemoteCore(self.policy)
        self.assertEqual(len(core.tool_schemas(include_pro=False)), 14)
        self.assertEqual(len(core.tool_schemas(include_pro=True)), 35)
        resp = core.dispatch({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
        self.assertEqual(len(resp['result']['tools']), 35)

    def test_owner_persistent_connection_never_expires_but_respects_revoke(self) -> None:
        now = int(time.time())
        grant_owner_policy(self.policy, [self.root], rolling_daily_hours=0, now=now)
        # 60 days later: still authorized!
        ctx = resolve_policy(self.policy, now=now + 60 * 86400)
        self.assertTrue(ctx.is_owner)
        self.assertTrue(ctx.screen_allowed)
        self.assertIsNone(ctx.expires_at)
        # Immediately blocked on revoke
        revoke_owner_policy(self.policy)
        with self.assertRaises(EntitlementDenied):
            resolve_policy(self.policy, now=now + 60 * 86400)

    def test_commercial_48h_sliding_window(self) -> None:
        now = int(time.time())
        payload = {
            'schema': 2,
            'edition': 'pro',
            'grant': 'a' * 32,
            'revoked': False,
            'roots': [str(self.root)],
            'scopes': ['read', 'write', 'exec', 'screen'],
            'allow_process_exec': True,
            'rolling_daily_hours': 48,
            'granted_at': now,
            'last_used_at': now,
            'expires_at': now + 48 * 3600,
        }
        self.policy.write_text(json.dumps(payload), encoding='utf8')
        # Used at +36h -> succeeds and extends window by +48h (to +84h)
        ctx = resolve_policy(self.policy, touch_rolling=True, now=now + 36 * 3600)
        self.assertEqual(ctx.edition, 'pro')
        self.assertEqual(ctx.expires_at, now + 84 * 3600)
        # Idle for >48h after last use -> expires and demands re-authorization
        with self.assertRaises(EntitlementDenied):
            resolve_policy(self.policy, touch_rolling=True, now=now + 85 * 3600)

    def test_free_edition_blocks_gui_tools(self) -> None:
        access = Path(self.tmp.name) / 'access.json'
        access.write_text(json.dumps({'root': str(self.root), 'grant': 'b' * 32, 'granted_at': int(time.time())}), encoding='utf8')
        core = NexusRemoteCore(access)
        res, failed = core.call_tool('nexus_list_windows', {})
        self.assertTrue(failed)
        self.assertIn('screen', res['error'].lower())

    def test_url_security_blocks_non_http_schemes(self) -> None:
        grant_owner_policy(self.policy, [self.root], rolling_daily_hours=0)
        core = NexusRemoteCore(self.policy)
        for bad in ('file:///C:/Windows/win.ini', 'javascript:alert(1)', 'cmd://calc'):
            res, failed = core.call_tool('nexus_open_url', {'url': bad})
            self.assertTrue(failed, f'Should block {bad}')

    @unittest.skipUnless(os.name == 'nt', 'Windows GUI test')
    def test_real_windows_screen_capture_windows_list_and_mouse_move(self) -> None:
        from nexus_gui_control import encode_rgba_to_png
        png_sample = encode_rgba_to_png(4, 4, bytes([10, 20, 30, 255] * 16))
        self.assertTrue(png_sample.startswith(b'\x89PNG\r\n\x1a\n'))

        grant_owner_policy(self.policy, [self.root], rolling_daily_hours=0)
        core = NexusRemoteCore(self.policy)

        # 1. Real screen capture to PNG inside workspace (or clean locked-desktop error when headless/locked)
        cap, failed = core.call_tool('nexus_screen_capture', {'save_path': 'test_shot.png', 'region': {'x': 0, 'y': 0, 'width': 64, 'height': 64}})
        if failed:
            self.assertIn('WinError 6', cap['error'])
        else:
            self.assertEqual(cap['width'], 64)
            self.assertEqual(cap['height'], 64)
            shot_file = self.root / 'test_shot.png'
            self.assertTrue(shot_file.is_file())
            self.assertTrue(shot_file.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'))

        # 2. Real visible windows enumeration (list may be empty if session desktop is locked)
        wins, failed = core.call_tool('nexus_list_windows', {'limit': 10})
        self.assertFalse(failed, wins)
        self.assertTrue(wins['ok'])
        self.assertIsInstance(wins['windows'], list)

        # 3. Safe mouse move (on locked desktop Windows returns SetCursorPos failed)
        mv, failed = core.call_tool('nexus_mouse_move', {'x': 50, 'y': 50})
        if failed:
            self.assertIn('SetCursorPos', mv['error'])
        else:
            self.assertEqual((mv['x'], mv['y']), (50, 50))


if __name__ == '__main__':
    unittest.main()
