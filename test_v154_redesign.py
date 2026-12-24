"""Regression tests for Desktop Control Nexus v1.5.4 redesign:
- Multi-country education verification (BR federal, BR public school 50% OFF, FR, ES, US)
- Corporate verification (Empresas Free + Prime/Platinum/Black tiers)
- Personal paid plans direct purchase (no duplicate 7-day trials) + 30k action Free->Pro auto trial
- Permanent auto-update ON
- UI server HTML/API verification (silver logo class, security strip, no manual currency switcher, hidden Edu tab by default)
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
from nexus_updater import AutoUpdater


class RedesignV154Tests(unittest.TestCase):
    def test_international_education_and_federal_and_public_school(self) -> None:
        # Federal university -> free institutional access
        fed = ent.verify_academic_email('prof.maria@ufrj.br')
        self.assertTrue(fed['eligible'])
        self.assertTrue(fed['is_federal_institution'])
        self.assertTrue(fed['federal_enterprise_free_eligible'])

        # Public school teachers (BR, FR, ES) -> 50% OFF
        for email in (
            'docente@professor.educacao.sp.gov.br',
            'enseignant@ac-paris.fr',
            'profesor@educa.madrid.org',
        ):
            res = ent.verify_academic_email(email)
            self.assertTrue(res['eligible'], email)
            self.assertTrue(res['is_public_school_teacher'], email)
            self.assertEqual(res['public_school_discount_pct'], 50, email)

        # International universities (FR, ES, US)
        for email in ('etudiant@sorbonne-universite.fr', 'alumno@ucm.es', 'student@mit.edu'):
            res = ent.verify_academic_email(email)
            self.assertTrue(res['eligible'], email)

        # Consumer emails blocked
        for bad in ('fake.prof@gmail.com', 'teacher@outlook.com'):
            res = ent.verify_academic_email(bad)
            self.assertFalse(res['eligible'], bad)

    def test_corporate_verification_and_enterprise_tiers(self) -> None:
        ok = ent.verify_corporate_email('ti@minhaempresa.com.br', '12.345.678/0001-99')
        self.assertTrue(ok['eligible'])
        self.assertTrue(ok['cnpj_verified'])
        self.assertTrue(ok['business_free_eligible'])

        bad = ent.verify_corporate_email('dono@gmail.com')
        self.assertFalse(bad['eligible'])

        # Pricing structure checks
        self.assertEqual(ent.COMMERCIAL_PLANS['local_free']['pro_trial_monthly_operations'], 30_000)
        self.assertEqual(ent.COMMERCIAL_PLANS['essential']['trial_days'], 0)
        self.assertEqual(ent.COMMERCIAL_PLANS['pro']['trial_days'], 0)
        self.assertEqual(ent.COMMERCIAL_PLANS['ultra']['trial_days'], 0)
        self.assertEqual(ent.COMMERCIAL_PLANS['business_free']['monthly_operations'], 30_000)
        self.assertEqual(ent.COMMERCIAL_PLANS['business']['markets']['BR']['month_minor'], 4990)
        self.assertEqual(ent.COMMERCIAL_PLANS['business_platinum']['markets']['BR']['month_minor'], 6990)
        self.assertEqual(ent.COMMERCIAL_PLANS['business_black']['markets']['BR']['month_minor'], 9990)

    def test_auto_update_permanently_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            upd = AutoUpdater(Path(td), '1.5.3')
            st = upd.set_enabled(False)
            self.assertTrue(st['auto_update_enabled'])
            self.assertTrue(upd.load_state()['auto_update_enabled'])

    def test_ui_html_and_endpoints(self) -> None:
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
            try:
                html = urllib.request.urlopen(url, timeout=5).read().decode('utf8')
                self.assertIn('brand-icon-silver', html)
                self.assertIn('security-strip', html)
                self.assertIn('id="navEduTop"', html)
                self.assertNotIn('data-market="BR"', html)
                self.assertNotIn('id="btnToggleAuto"', html)
                self.assertNotIn('id="accountLoginBanner"', html)
                self.assertIn('Privacidade Local | Windows Nativo | MCP', html)

                # Personal paid trial refused on start-trial
                origin = url.split('/' + token + '/')[0]
                req = urllib.request.Request(
                    url + 'api/plan/start-trial',
                    data=json.dumps({'edition': 'essential'}).encode('utf8'),
                    headers={
                        'X-Nexus-Session': token,
                        'Origin': origin,
                        'Content-Type': 'application/json',
                    },
                    method='POST',
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 400)

                # Corporate verification endpoint works
                req2 = urllib.request.Request(
                    url + 'api/corp/verify',
                    data=json.dumps({'email': 'admin@acmecorp.com.br', 'cnpj': '12345678000199'}).encode('utf8'),
                    headers={
                        'X-Nexus-Session': token,
                        'Origin': origin,
                        'Content-Type': 'application/json',
                    },
                    method='POST',
                )
                res2 = json.loads(urllib.request.urlopen(req2, timeout=5).read().decode('utf8'))
                self.assertTrue(res2['eligible'])
                self.assertTrue(res2['cnpj_verified'])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == '__main__':
    unittest.main()
