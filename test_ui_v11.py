"""Playwright & HTTP verification for Desktop Control Nexus v1.1.0 Matte UI (4 themes x 4 layouts)."""
from __future__ import annotations

import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

import desktop_control as dc
import nexus_ui


class NexusUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.tmp.name)
        self.ws = self.base / 'workspace'
        self.ws.mkdir()
        (self.ws / 'demo.txt').write_text('ok', encoding='utf8')
        self.policy = self.base / 'profile' / 'access.json'
        self.owner_policy = self.base / 'profile' / 'owner_policy.json'
        dc.grant(self.policy, self.ws)
        self.server, self.url, self.token = nexus_ui.make_ui_server(
            policy_getter=lambda: self.policy,
            owner_policy_getter=lambda: self.owner_policy,
            grant_fn=dc.grant,
            revoke_fn=dc.revoke,
            register_fn=lambda c: None,
            rollback_fn=lambda t, confirmed=False: None,
            assets_dir=pathlib.Path(__file__).parent,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def test_csp_origin_and_auth_enforcement(self):
        with urllib.request.urlopen(self.url, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("frame-ancestors 'none'", resp.headers['Content-Security-Policy'])
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.url + 'api/status', timeout=5)
        self.assertEqual(e.exception.code, 404)

    def test_all_4_themes_and_4_layouts_render_cleanly(self):
        errors = []
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe')
            pg = b.new_page(viewport={'width': 1366, 'height': 900})
            pg.on('pageerror', lambda err: errors.append(str(err)))
            pg.goto(self.url, wait_until='networkidle')
            pg.wait_for_timeout(300)

            # Top header stays clean; open dedicated Settings view for theme/layout/dayNight/language/tour
            self.assertEqual(pg.locator('header #themeSel').count(), 0)
            self.assertEqual(pg.locator('header [data-set-layout]').count(), 0)
            self.assertNotEqual(pg.locator('#kUpdateSub').inner_text().strip().lower(), 'idle')

            pg.locator('.topbar-nav [data-view="settings"]').click()
            pg.wait_for_timeout(120)

            for theme in nexus_ui.VALID_THEMES:
                pg.select_option('#themeSel', theme)
                pg.wait_for_timeout(80)
                self.assertEqual(pg.evaluate('document.documentElement.dataset.theme'), theme)

            for layout in nexus_ui.VALID_LAYOUTS:
                pg.locator(f'[data-set-layout="{layout}"]').click()
                pg.wait_for_timeout(80)
                self.assertEqual(pg.evaluate('document.documentElement.dataset.layout'), layout)
                overflow = pg.evaluate('document.documentElement.scrollWidth > window.innerWidth')
                self.assertFalse(overflow, f'Horizontal overflow in layout {layout}')

            # Verify language switcher inside Settings
            pg.select_option('#langSel', 'en')
            pg.wait_for_timeout(80)
            self.assertEqual(pg.evaluate('document.documentElement.lang'), 'en')
            pg.select_option('#langSel', 'pt')
            pg.wait_for_timeout(80)

            # Verify day/night toggle switches cleanly between matte-dark and daylight
            pg.select_option('#themeSel', 'matte-dark')
            pg.locator('#dayNightBtn').click()
            self.assertEqual(pg.evaluate('document.documentElement.dataset.theme'), 'daylight')
            pg.locator('#dayNightBtn').click()
            self.assertEqual(pg.evaluate('document.documentElement.dataset.theme'), 'matte-dark')

            # Verify 33 tools rendered in catalog view
            pg.locator('.topbar-nav [data-view="tools"]').click()
            pg.wait_for_timeout(100)
            self.assertEqual(pg.locator('.tool-item').count(), 34)

            # Verify Education view (Student verified badge + Teacher classroom + Announcement)
            pg.locator('.topbar-nav [data-view="education"]').click()
            pg.wait_for_timeout(100)
            pg.select_option('#eduRole', 'student')
            pg.fill('#eduEmail', 'maria@ufrj.br')
            pg.locator('#btnEduVerify').click()
            pg.wait_for_timeout(200)
            self.assertIn('Estudante Verificado', pg.locator('#eduBadgeWrap').inner_text())

            pg.select_option('#eduRole', 'teacher')
            pg.fill('#eduEmail', 'prof.ada@usp.br')
            pg.locator('#btnEduVerify').click()
            pg.wait_for_timeout(200)
            self.assertIn('Professor Verificado', pg.locator('#eduBadgeWrap').inner_text())

            pg.fill('#clsId', 'turma_ui_2026')
            pg.fill('#clsName', 'Engenharia de Software')
            pg.fill('#clsFolder', str(self.ws))
            pg.locator('#btnClsSave').click()
            pg.wait_for_function("() => document.getElementById('clsNote').textContent.includes('Engenharia de Software')", timeout=5000)

            pg.fill('#clsAnnMsg', 'Aula prática amanhã às 10h.')
            pg.locator('#btnClsAnn').click()
            pg.wait_for_function("() => document.getElementById('clsAnnList').textContent.includes('Aula prática')", timeout=5000)

            # Verify Global Feedback Modal (5 stars + positives/negatives)
            pg.locator('#btnOpenFeedback').click()
            pg.wait_for_timeout(100)
            pg.fill('#fbPos', 'Interface leve e rápida')
            pg.fill('#fbNeg', 'Sem reclamações')
            pg.locator('#btnSaveFeedback').click()
            pg.wait_for_function("() => document.getElementById('fbNote').textContent.includes('Avaliação 5/5 salva')", timeout=5000)
            pg.locator('#btnCloseFeedback').click()

            # Verify Auto-Update ON/OFF Switch + Warning Banner + Guided Tour
            pg.locator('.topbar-nav [data-view="overview"]').click()
            pg.wait_for_timeout(100)
            pg.locator('#btnToggleAuto').click()
            pg.wait_for_function("() => !document.getElementById('autoWarnBanner').classList.contains('hidden')", timeout=5000)
            self.assertIn('Religue a atualização automática', pg.locator('#autoWarnText').inner_text())
            pg.locator('#btnToggleAuto').click()
            pg.wait_for_function("() => document.getElementById('autoWarnBanner').classList.contains('hidden')", timeout=5000)

            # Verify Top bar has Apoiar + Avaliar (no Settings button) & Settings view opens cleanly
            self.assertEqual(pg.locator('#btnOpenSettings').count(), 0)
            self.assertEqual(pg.locator('#btnTopDonate').count(), 1)
            pg.locator('.topbar-nav [data-view="settings"]').click()
            pg.wait_for_timeout(100)
            self.assertTrue(pg.locator('#view-settings').is_visible())
            pg.locator('#btnStartTour').click()
            pg.wait_for_timeout(100)
            self.assertIn('1/5', pg.locator('#tourTitle').inner_text())
            pg.locator('#btnTourNext').click()
            self.assertIn('2/5', pg.locator('#tourTitle').inner_text())
            pg.locator('#btnCloseTour').click()

            # Verify Help Center & Donate (single button at top right, zero duplicates in sidebar/topbar)
            self.assertEqual(pg.locator('.sidebar [data-view="donate"], .topbar-nav [data-view="donate"]').count(), 0)
            pg.locator('.topbar-nav [data-view="help"]').click()
            pg.wait_for_timeout(100)
            self.assertIn('Central de Ajuda', pg.locator('#view-help').inner_text())
            pg.locator('#btnTopDonate').click()
            pg.wait_for_timeout(100)
            self.assertIn('Apoiar o Projeto', pg.locator('#view-donate').inner_text())

            # Verify full i18n coverage (EN and FR translate KPIs, Settings titles, themes and top buttons)
            pg.locator('.topbar-nav [data-view="settings"]').click()
            pg.wait_for_timeout(100)
            pg.select_option('#langSel', 'en')
            pg.wait_for_timeout(150)
            kpi_en = pg.locator('.kpis').inner_text().lower()
            self.assertIn('active edition', kpi_en)
            self.assertIn('auto on', kpi_en)
            self.assertNotIn('automático', kpi_en)
            self.assertIn('Appearance & Theme', pg.locator('#view-settings').inner_text())
            pg.select_option('#langSel', 'fr')
            pg.wait_for_timeout(150)
            kpi_fr = pg.locator('.kpis').inner_text().lower()
            self.assertIn('édition active', kpi_fr)
            self.assertIn('auto activé', kpi_fr)
            self.assertIn('Apparence & Thème', pg.locator('#view-settings').inner_text())
            pg.select_option('#langSel', 'pt')
            pg.wait_for_timeout(120)
            pg.locator('#btnTopDonate').click()
            pg.wait_for_timeout(80)
            pg.locator('#btnDonContinue').click()
            pg.wait_for_function("() => document.querySelector('#donCheckoutBox')?.innerText?.includes('Pix Direto')", timeout=5000)
            self.assertIn('Pix Direto', pg.locator('#donCheckoutBox').inner_text())

            # Verify Plans are clickable & Checkout/Trial modal works end-to-end
            pg.locator('.topbar-nav [data-view="plans"]').click()
            pg.wait_for_timeout(100)
            pg.locator('[data-select-plan="pro"]').click()
            pg.wait_for_timeout(100)
            self.assertIn('Adquirir Plano Pro', pg.locator('#chkTitle').inner_text())
            pg.locator('#chkBillYear').click()
            pg.locator('#btnStartTrial').click()
            pg.wait_for_function("() => document.getElementById('chkResult').textContent.includes('Teste grátis de 7 dias ativado')", timeout=5000)
            pg.locator('#btnProceedCheckout').click()
            pg.wait_for_function("() => { const t=document.getElementById('chkResult').textContent; return t.includes('Checkout seguro pronto') || t.includes('Pedido #NX-'); }", timeout=5000)
            pg.locator('#btnCloseCheckout').click()

            b.close()
        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
