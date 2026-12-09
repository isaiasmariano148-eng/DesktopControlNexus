"""Regression tests for Desktop Control Nexus v1.5.4:
- Real OAuth 2.0 (RFC 8252 Loopback PKCE S256 + GitHub Device Flow / GH API verification)
- Zero fake login enforcement (api/session/login refuses github/google fake calls)
- Zero-Friction Multi-Device Pairing & Chaining (NX-XXXX-XXXX, single-use replay defense, HMAC tamper fail-closed, 1-click .bat)
- Friendly reconnect error (replaces raw Failed to fetch) and 35-tool count consistency
"""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import nexus_entitlement as ent
import nexus_ui
from nexus_device_mesh import DeviceMeshError, DeviceMeshStore
from nexus_oauth import RealOAuthManager, generate_pkce_pair


class OAuthAndDeviceMeshV154Tests(unittest.TestCase):
    def test_pkce_s256_and_state_csrf_protection(self) -> None:
        v, c = generate_pkce_pair()
        self.assertGreaterEqual(len(v), 43)
        self.assertGreaterEqual(len(c), 43)
        self.assertNotEqual(v, c)
        with tempfile.TemporaryDirectory() as td:
            mgr = RealOAuthManager(Path(td))
            with self.assertRaises(ValueError):
                mgr.complete_loopback_callback('fake_code', 'forged_state')

    def test_device_mesh_1click_pair_replay_revoke_and_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mesh = DeviceMeshStore(Path(td))
            inv = mesh.create_pairing_invite(role='chained_node', scopes=['read', 'exec'])
            self.assertTrue(inv['ok'])
            self.assertTrue(inv['code'].startswith('NX-'))
            self.assertIn('--pair-code', inv['one_click_bat'])

            # Pair 2nd PC using valid code
            paired = mesh.pair_device_with_code(
                code=inv['code'],
                device_name='Notebook Escritório',
                transport='lan_direct',
            )
            self.assertTrue(paired['ok'])
            dev_id = paired['device']['device_id']
            self.assertEqual(mesh.overview()['total_chained'], 1)

            # Replay with same code MUST fail (single-use)
            with self.assertRaises(DeviceMeshError):
                mesh.pair_device_with_code(code=inv['code'], device_name='PC Intruso')

            # Tamper test -> fail closed
            raw = json.loads(mesh.state_path.read_text(encoding='utf-8'))
            raw['devices'][0]['name'] = 'HACKED'
            mesh.state_path.write_text(json.dumps(raw), encoding='utf-8')
            self.assertTrue(mesh.overview()['tamper_detected'])
            self.assertEqual(mesh.overview()['total_chained'], 0)

            # Fresh invite + revoke
            inv2 = mesh.create_pairing_invite()
            p2 = mesh.pair_device_with_code(code=inv2['code'], device_name='PC Lab')
            mesh.revoke_device(p2['device']['device_id'])
            self.assertEqual(mesh.overview()['total_chained'], 0)

    def test_ui_server_real_oauth_and_mesh_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pol = base / 'access.json'
            opol = base / 'owner_policy.json'
            ws = base / 'ws'
            ws.mkdir()
            ent.grant_owner_policy(opol, [ws])

            srv, url, token = nexus_ui.make_ui_server(
                policy_getter=lambda: pol,
                owner_policy_getter=lambda: opol,
                grant_fn=lambda p, r: None,
                revoke_fn=lambda p: None,
                register_fn=lambda c: None,
                rollback_fn=lambda t, confirmed=False: None,
                assets_dir=Path(__file__).parent,
            )
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            origin = url.split('/' + token + '/')[0]

            def post(ep: str, payload: dict) -> dict:
                req = urllib.request.Request(
                    url + 'api/' + ep,
                    data=json.dumps(payload).encode('utf8'),
                    headers={
                        'X-Nexus-Session': token,
                        'Origin': origin,
                        'Content-Type': 'application/json',
                    },
                    method='POST',
                )
                return json.loads(urllib.request.urlopen(req, timeout=5).read().decode('utf8'))

            try:
                html = urllib.request.urlopen(url, timeout=5).read().decode('utf8')
                self.assertIn('Catálogo Completo de Ferramentas MCP (35)', html)
                self.assertNotIn('Catálogo Completo de Ferramentas MCP (24)', html)
                self.assertIn('id="btnOpenPairWizard"', html)
                self.assertIn('Entrar com GitHub (Real)', html)
                self.assertIn('startAutoReconnect()', html)
                self.assertIn('id="btnTabEdu"', html)
                self.assertIn('id="planCompareBox"', html)
                self.assertIn('Ferramentas &amp; Recursos', html)

                # Health endpoint works for seamless auto-reconnect
                hlth = json.loads(urllib.request.urlopen(url + 'api/health', timeout=5).read().decode('utf8'))
                self.assertTrue(hlth['ok'])
                self.assertEqual(hlth['version'], '1.5.10')

                # 1) Fake GitHub login via session/login MUST be refused (HTTP 400)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    post('session/login', {'provider': 'github', 'account_handle': 'fake@gmail.com'})
                self.assertEqual(ctx.exception.code, 400)

                # 2) Configure Google OAuth Client ID -> start returns real accounts.google.com PKCE URL
                cfg = post('oauth/config', {'google_client_id': '123456-test.apps.googleusercontent.com'})
                self.assertTrue(cfg['configured']['google'])
                g_start = post('oauth/start', {'provider': 'google'})
                self.assertTrue(g_start['ok'])
                self.assertEqual(g_start['mode'], 'loopback_pkce')
                self.assertIn('https://accounts.google.com/o/oauth2/v2/auth?', g_start['authorize_url'])
                self.assertIn('code_challenge_method=S256', g_start['authorize_url'])

                # 3) Mesh create-invite -> pair -> revoke end-to-end via HTTP API
                inv = post('mesh/create-invite', {'role': 'chained_node', 'scopes': ['read', 'exec']})
                self.assertTrue(inv['code'].startswith('NX-'))
                paired = post('mesh/pair', {'code': inv['code'], 'device_name': 'PC Secundario', 'transport': 'lan_direct'})
                self.assertEqual(paired['mesh']['total_chained'], 1)
                rev = post('mesh/revoke', {'device_id': paired['device']['device_id']})
                self.assertEqual(rev['mesh']['total_chained'], 0)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == '__main__':
    unittest.main()
