"""Unit tests for Desktop Control Nexus v1.5.6 — Remote Form-Fill Paid Booster + Direct-Order Secure Mode + Tier Eligibility."""
import json
import unittest
from pathlib import Path

import nexus_form_booster as fb
from nexus_entitlement import PolicyContext


ROOT = Path(__file__).resolve().parent


class TestRemoteFormBoosterV156(unittest.TestCase):
    def test_pricing_json_booster_rules_utf8_no_bom(self):
        raw_bytes = (ROOT / "pricing.json").read_bytes()
        self.assertFalse(raw_bytes.startswith(b"\xef\xbb\xbf"), "pricing.json must be UTF-8 without BOM")
        data = json.loads(raw_bytes.decode("utf-8"))
        booster = data["boosters"]["remote_form_booster"]
        self.assertEqual(booster["type"], "paid_addon_optional")
        self.assertTrue(booster["included_in_free_trial"])
        self.assertTrue(booster["free_trial_applies_to_all"])
        self.assertTrue(booster["removed_after_trial_for_all"])
        self.assertFalse(booster["education_exempt"])
        self.assertFalse(booster["discounts_allowed"])
        self.assertEqual(booster["edu_discount_pct"], 0)
        self.assertIn("essential", booster["excluded_basic_editions"])
        self.assertIn("local_free", booster["excluded_basic_editions"])
        self.assertNotIn("essential", booster["compatible_editions"])
        self.assertIn("pro", booster["compatible_editions"])

    def test_entitlement_trial_for_all_and_paid_no_discount_from_second_tier(self):
        # 1. Free trial unlocks booster for EVERYONE (free, essential, business_free, education)
        for ed in ("local_free", "essential", "business_free", "edu_student", "edu_teacher"):
            d = fb.evaluate_booster_access(edition=ed, trial_active=True, trial_days_remaining=5)
            self.assertTrue(d.allowed, f"Trial must unlock booster for {ed}")
            self.assertEqual(d.mode, "trial_preview")
            self.assertEqual(d.discount_pct, 0)

        # 2. After trial: Basic plans (Free, Essential, Business Free) CANNOT unlock add-on
        for basic_ed in ("local_free", "essential", "business_free"):
            d = fb.evaluate_booster_access(edition=basic_ed, active_boosters=("remote_form_booster",), trial_active=False)
            self.assertFalse(d.allowed, f"Basic tier {basic_ed} must not unlock booster after trial")
            self.assertEqual(d.mode, "plan_upgrade_required")

        # 3. After trial: Education (students/teachers/universities) MUST pay separately with 0% discount
        d_edu_unpaid = fb.evaluate_booster_access(edition="edu_teacher", active_boosters=(), trial_active=False)
        self.assertFalse(d_edu_unpaid.allowed)
        self.assertEqual(d_edu_unpaid.mode, "upgrade_required")
        self.assertEqual(d_edu_unpaid.discount_pct, 0)

        d_edu_paid = fb.evaluate_booster_access(edition="edu_teacher", active_boosters=("remote_form_booster",), trial_active=False)
        self.assertTrue(d_edu_paid.allowed)
        self.assertEqual(d_edu_paid.mode, "booster_active")
        self.assertEqual(d_edu_paid.discount_pct, 0)

        # 4. Pro / Business Prime WITH paid booster -> ALLOWED
        d_pro = fb.evaluate_booster_access(edition="pro", active_boosters=("remote_form_booster",), trial_active=False)
        self.assertTrue(d_pro.allowed)
        self.assertEqual(d_pro.mode, "booster_active")

        # 5. Owner -> ALWAYS ALLOWED
        d_owner = fb.evaluate_booster_access(edition="owner_full")
        self.assertTrue(d_owner.allowed)
        self.assertEqual(d_owner.mode, "owner_full")

    def test_policy_context_has_booster_helper(self):
        base = dict(
            account_id="u1",
            grant_token="a" * 32,
            roots=[ROOT],
            scopes=frozenset(("read",)),
            allow_process_exec=False,
            rolling_daily_hours=None,
            expires_at=None,
            policy_file=ROOT / "pricing.json",
        )
        self.assertTrue(PolicyContext(edition="local_free", trial_active=True, **base).has_booster("remote_form_booster"))
        self.assertFalse(PolicyContext(edition="essential", boosters=("remote_form_booster",), trial_active=False, **base).has_booster("remote_form_booster"))
        self.assertTrue(PolicyContext(edition="pro", boosters=("remote_form_booster",), trial_active=False, **base).has_booster("remote_form_booster"))

    def test_direct_user_order_masked_fill_and_mandatory_captcha_and_purchase_handoff(self):
        filled_seen = []
        def fake_fill(step):
            filled_seen.append((step.field_key, step.action, step.is_sensitive))
            return {"ok": True, "detail": "typed"}

        res = fb.run_form_booster_session(
            edition="pro",
            active_boosters=("remote_form_booster",),
            template_id="playstore_developer_profile",
            target_url="https://play.google.com/console/signup",
            direct_user_order=True,
            dry_run=False,
            fill_callback=fake_fill,
            profile_fields={
                "developer_name": "Isaias Mariano",
                "public_email": "contato@befree.app",
                "account_password": "SUPER_SECRET_PASSWORD_123",
                "passkey_pin": "847291",
                "id_number": "12345678900",
                "captcha_verify": "click_me",
                "confirm_payment_checkout": "pay_25_usd",
            },
        )
        self.assertTrue(res["ok"])
        self.assertIn("Conforme você ordenou", res["security_notice"])
        self.assertTrue(res["direct_order_record"]["direct_user_order"])
        self.assertFalse(res["direct_order_record"]["secrets_stored"])
        self.assertFalse(res["direct_order_record"]["auto_purchase_allowed"])
        self.assertFalse(res["direct_order_record"]["captcha_bypass_allowed"])

        # Safe fields = AUTO_FILL (2), Sensitive under direct order = SECURE_MASKED_FILL (3), CAPTCHA + Purchase = HUMAN_HANDOFF (2)
        self.assertEqual(res["plan"]["auto_fill_steps"], 2)
        self.assertEqual(res["plan"]["secure_masked_fill_steps"], 3)
        self.assertEqual(res["plan"]["human_handoff_steps"], 2)
        self.assertTrue(res["paused_for_human"])
        self.assertTrue(any("CAPTCHA" in msg for msg in res["human_instructions"]))

        # ZERO plaintext secrets leaked anywhere in output or receipt!
        dumped = json.dumps(res)
        self.assertNotIn("SUPER_SECRET_PASSWORD_123", dumped)
        self.assertNotIn("847291", dumped)
        self.assertNotIn("12345678900", dumped)

    def test_coterminous_billing_and_annual_proration(self):
        # Basic plan cannot quote booster
        q_basic = fb.calculate_prorated_booster_quote(parent_edition="essential", parent_cycle="month", market="BR")
        self.assertFalse(q_basic["eligible"])

        # Monthly Pro -> monthly only (1 month = R$ 9,90 = 990 minor)
        q_m = fb.calculate_prorated_booster_quote(parent_edition="pro", parent_cycle="month", remaining_months=6, market="BR")
        self.assertTrue(q_m["eligible"])
        self.assertEqual(q_m["billed_months"], 1)
        self.assertEqual(q_m["total_minor_units"], 990)
        self.assertTrue(q_m["coterminous_with_parent"])

        # Annual Pro with 3 months remaining -> prorated to 3 months (3/12 of 7900 = 1975 minor = R$ 19,75)
        q_y3 = fb.calculate_prorated_booster_quote(parent_edition="pro", parent_cycle="year", remaining_months=3, market="BR")
        self.assertTrue(q_y3["eligible"])
        self.assertEqual(q_y3["billed_months"], 3)
        self.assertEqual(q_y3["total_minor_units"], 1975)
        self.assertTrue(q_y3["auto_deactivates_on_parent_expiry"])

    def test_stripe_coterminous_child_item_payload(self):
        # Annual plan with 4 months remaining -> attaches as child Subscription Item with proration
        s1 = fb.build_stripe_coterminous_addon_payload(
            stripe_subscription_id="sub_12345",
            parent_edition="pro",
            parent_cycle="year",
            booster_price_id="price_booster_year_br",
            remaining_months=4,
        )
        self.assertTrue(s1["ok"])
        self.assertEqual(s1["mode"], "stripe_subscription_child_item")
        self.assertEqual(s1["stripe_endpoint"], "/v1/subscriptions/sub_12345")
        self.assertEqual(s1["payload"]["proration_behavior"], "create_prorations")
        self.assertEqual(s1["payload"]["billing_cycle_anchor"], "unchanged")

        # Annual plan with only 1 month remaining -> falls back to one-time 30d payment
        s2 = fb.build_stripe_coterminous_addon_payload(
            stripe_subscription_id="sub_12345",
            parent_edition="ultra",
            parent_cycle="year",
            booster_price_id="price_booster_once_br",
            remaining_months=1,
        )
        self.assertTrue(s2["ok"])
        self.assertEqual(s2["mode"], "one_time_30d_fallback")

        # Basic plan -> rejected
        s3 = fb.build_stripe_coterminous_addon_payload(
            stripe_subscription_id="sub_12345",
            parent_edition="essential",
            parent_cycle="month",
            booster_price_id="price_booster_month_br",
        )
        self.assertFalse(s3["ok"])


if __name__ == "__main__":
    unittest.main()
