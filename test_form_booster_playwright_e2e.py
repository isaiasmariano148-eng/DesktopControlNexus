"""Live Playwright Chromium E2E proof for Desktop Control Nexus UI-Booster (remote_form_booster)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, r"D:\Nexus\staging\desktop_nexus_control_free_public_20261126")
import nexus_form_booster as fb

SAMPLE_FORM_HTML = """<!doctype html>
<html lang="pt-BR">
<head><meta charset="utf-8"><title>Cadastro Desenvolvedor — Prova E2E UI-Booster</title></head>
<body>
  <form id="devForm">
    <label for="developer_name">Nome do Desenvolvedor</label>
    <input id="developer_name" name="developer_name" type="text" />

    <label for="public_email">E-mail Público</label>
    <input id="public_email" name="public_email" type="email" />

    <label for="website_url">Site Oficial</label>
    <input id="website_url" name="website_url" type="url" />

    <label for="account_password">Senha da Conta</label>
    <input id="account_password" name="account_password" type="password" />

    <div class="g-recaptcha" data-captcha="true">CAPTCHA obrigatório</div>
    <button type="submit">Finalizar Cadastro</button>
  </form>
</body>
</html>
"""


class TestLivePlaywrightUIBoosterE2E(unittest.TestCase):
    def test_real_chromium_form_fill_masked_secret_and_captcha_handoff(self):
        from playwright.sync_api import sync_playwright

        secret_pw = "S3nhaSuperSecreta#2026!"
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="msedge", headless=True)
            except Exception:
                browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.set_content(SAMPLE_FORM_HTML)

            gates = fb.detect_page_human_gates(page)
            self.assertTrue(any(g.startswith("captcha:") for g in gates))

            filler = fb.build_playwright_dom_filler(page)
            result = fb.run_form_booster_session(
                profile_fields={
                    "developer_name": "Nexus IA by BeFree",
                    "public_email": "suporte@nexusia.app",
                    "website_url": "https://ultrabarber-oficial.vercel.app",
                    "account_password": secret_pw,
                    "recaptcha_gate": "required",
                },
                edition="pro",
                active_boosters=["remote_form_booster"],
                template_id="playstore_developer_profile",
                target_app="Playwright Chromium E2E",
                direct_user_order=True,
                dry_run=False,
                fill_callback=filler,
            )

            # 1. Verify DOM actually received all values accurately
            self.assertEqual(page.locator("#developer_name").input_value(), "Nexus IA by BeFree")
            self.assertEqual(page.locator("#public_email").input_value(), "suporte@nexusia.app")
            self.assertEqual(page.locator("#website_url").input_value(), "https://ultrabarber-oficial.vercel.app")
            self.assertEqual(page.locator("#account_password").input_value(), secret_pw)

            # 2. Verify ZERO plaintext secret leakage in receipt/result
            serialized = json.dumps(result, ensure_ascii=False)
            self.assertNotIn(secret_pw, serialized)
            self.assertTrue(result["ok"])
            self.assertTrue(result["paused_for_human"])
            self.assertEqual(len(result["receipt_sha256"]), 64)

            print(
                f"E2E_UI_BOOSTER_PASS | dom_fields=4/4 | captcha_gate={gates[0]} | "
                f"secret_redacted=True | receipt_sha256={result['receipt_sha256'][:16]}"
            )
            browser.close()


if __name__ == "__main__":
    unittest.main()
