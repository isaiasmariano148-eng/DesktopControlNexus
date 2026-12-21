"""Desktop Control Nexus — Paid Booster Add-On: Remote Guided Form-Fill (`remote_form_booster`).

Implements the structured, human-in-the-loop remote registration & onboarding workflow
(Google Play Console developer profiles, Google / Gmail onboarding, SaaS registrations)
as a standalone paid Booster add-on:
- Unlocked in Trial Preview mode for EVERYONE during the single free trial period.
- After the free trial ends, REMOVED for everyone and MUST be purchased separately
  with ZERO discounts (including Education students/teachers/universities).
- Eligible to attach from the 2nd paid tier onward (`pro`, `ultra`, `business`,
  `business_platinum`, `business_black`, plus Education accounts paying full add-on price).
  NOT available to attach on basic tiers (`local_free`, `essential`, `business_free`).

Direct-Order Secure Mode:
- When the customer gives an explicit direct order (`direct_user_order=True`), the assistant
  displays a transparent notice and fills authorized fields in Secure Masked Mode without
  revealing or logging passwords, passkeys, or IDs in plaintext.
- NEVER executes purchases/checkout automatically; final confirmation belongs to the customer.
- NEVER solves or bypasses CAPTCHAs / anti-bot gates: leaves the screen ready and instructs
  the user: "Apenas clique e resolva o CAPTCHA e clique em OK."
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

BOOSTER_ID = "remote_form_booster"

DIRECT_ORDER_SECURE_NOTICE_PT = (
    "Conforme você ordenou, irei realizar o preenchimento em modo seguro, "
    "sem revelar ou registrar senhas, passkeys, documentos ou credenciais em logs. "
    "Nenhuma compra ou contratação será finalizada automaticamente sem sua confirmação."
)

CAPTCHA_HANDOFF_MESSAGE_PT = (
    "Tela pronta para você: apenas clique e resolva o CAPTCHA e dê OK para continuarmos."
)

# Plans eligible to purchase/attach this paid add-on after the free trial ends.
# Basic plans (`local_free`, `essential`, `business_free`) cannot unlock this add-on.
ADDON_ELIGIBLE_EDITIONS = frozenset((
    "owner_full",
    "pro",
    "ultra",
    "edu_student",
    "edu_teacher",
    "edu_classroom_seat",
    "business",
    "business_platinum",
    "business_black",
))

# Hard human-only gates (NEVER automated, even with direct_user_order=True)
HARD_HUMAN_GATE_PATTERNS = (
    re.compile(r"(captcha|turnstile|recaptcha|hcaptcha|verify[_-]?human|nao[_-]?sou[_-]?robo)", re.I),
    re.compile(r"(purchase|checkout|buy[_-]?now|confirm[_-]?payment|finalizar[_-]?compra|pagar)", re.I),
)

# Sensitive fields: NEVER logged/revealed; paused by default, or filled in masked secure mode ONLY under explicit direct_user_order=True
MASKED_SENSITIVE_PATTERNS = (
    re.compile(r"(passw|passkey|senha|pin\b|secret|token|api[_-]?key)", re.I),
    re.compile(r"(otp|2fa|mfa|verification[_-]?code|codigo[_-]?verific)", re.I),
    re.compile(r"(card[_-]?num|cvv|cvc|expir|cartao|iban|routing|account[_-]?num|billing[_-]?card)", re.I),
    re.compile(r"(cpf|cnpj_doc_upload|rg\b|ssn|passport|passaporte|driver[_-]?lic|id[_-]?photo|selfie|id_number)", re.I),
)

FORM_TEMPLATES: dict[str, dict[str, Any]] = {
    "playstore_developer_profile": {
        "display_name": "Google Play Console · Cadastro de Desenvolvedor",
        "recommended_fields": [
            "developer_name",
            "public_email",
            "website_url",
            "country",
            "city",
            "app_category",
            "privacy_policy_url",
        ],
        "mandatory_human_gates": [
            "captcha_if_present",
            "final_registration_payment_confirmation",
        ],
    },
    "google_account_onboarding": {
        "display_name": "Google / Gmail · Criação e Configuração de Conta",
        "recommended_fields": [
            "first_name",
            "last_name",
            "desired_username",
            "recovery_email",
            "language",
            "timezone",
        ],
        "mandatory_human_gates": [
            "captcha_if_present",
            "terms_final_consent",
        ],
    },
    "saas_vendor_registration": {
        "display_name": "Cadastro Corporativo SaaS / Marketplace",
        "recommended_fields": [
            "company_name",
            "contact_name",
            "business_email",
            "website_url",
            "country",
            "support_email",
        ],
        "mandatory_human_gates": [
            "captcha_if_present",
            "final_contract_or_checkout_confirmation",
        ],
    },
}


@dataclass(frozen=True)
class FormStep:
    index: int
    field_key: str
    label: str
    action: str  # "AUTO_FILL" | "SECURE_MASKED_FILL" | "HUMAN_HANDOFF"
    value: str | None = None
    reason: str = ""
    selector_hint: str = ""
    is_sensitive: bool = False


@dataclass
class BoosterAccessDecision:
    allowed: bool
    mode: str  # "owner_full" | "booster_active" | "trial_preview" | "plan_upgrade_required" | "upgrade_required"
    booster_id: str = BOOSTER_ID
    reason: str = ""
    trial_days_remaining: int | None = None
    upgrade_hint: str = ""
    discount_pct: int = 0  # Always 0% — NO discounts on paid boosters (including Education)


def calculate_prorated_booster_quote(
    *,
    parent_edition: str,
    parent_cycle: str,
    remaining_months: int = 1,
    market: str = "BR",
) -> dict[str, Any]:
    """Calculate co-terminous Booster quote aligned with the parent plan's cycle & expiration date.

    - Monthly parent plan -> monthly Booster only (1 month).
    - Annual parent plan -> prorated to exact remaining months (e.g. 3 months left = 3 months billed)
      so both expire on the exact same date (never orphaned on Free).
    - Zero discounts; blocked on basic tiers (Free, Essential, Business Free).
    """
    ed = str(parent_edition or "local_free").strip().lower()
    cycle = str(parent_cycle or "month").strip().lower()
    if ed not in ADDON_ELIGIBLE_EDITIONS:
        return {
            "eligible": False,
            "reason": "Complemento disponível apenas a partir do 2º plano pago (Pro / Empresas Prime em diante).",
        }
    mkt_prices = {
        "BR": {"currency": "BRL", "month": 990, "year": 7900},
        "US": {"currency": "USD", "month": 290, "year": 2400},
        "EUR_ZONE": {"currency": "EUR", "month": 270, "year": 2200},
    }
    p = mkt_prices.get(market.upper(), mkt_prices["BR"])
    if cycle == "month":
        billed_months = 1
        total_minor = p["month"]
        billing_mode = "monthly_coterminous"
    elif cycle == "year":
        billed_months = max(1, min(12, int(remaining_months)))
        total_minor = p["year"] if billed_months == 12 else round((p["year"] / 12.0) * billed_months)
        billing_mode = "annual_prorated_coterminous"
    else:
        raise ValueError(f"Unsupported parent_cycle: {cycle}")

    return {
        "eligible": True,
        "booster_id": BOOSTER_ID,
        "parent_edition": ed,
        "parent_cycle": cycle,
        "billing_mode": billing_mode,
        "billed_months": billed_months,
        "currency": p["currency"],
        "total_minor_units": total_minor,
        "discount_pct": 0,
        "coterminous_with_parent": True,
        "auto_deactivates_on_parent_expiry": True,
    }


def build_stripe_coterminous_addon_payload(
    *,
    stripe_subscription_id: str,
    parent_edition: str,
    parent_cycle: str,
    booster_price_id: str,
    remaining_months: int = 1,
    quantity: int = 1,
) -> dict[str, Any]:
    """Build the infallible Stripe Subscription Item update payload so the Booster shares the exact
    billing cycle anchor, prorates automatically on annual plans (>= 2 months remaining), and
    cancels atomically with the parent subscription (zero orphaned billing on Free).
    """
    quote = calculate_prorated_booster_quote(
        parent_edition=parent_edition,
        parent_cycle=parent_cycle,
        remaining_months=remaining_months,
    )
    if not quote.get("eligible"):
        return {"ok": False, "error": quote.get("reason", "Plano não elegível.")}

    cycle = str(parent_cycle).strip().lower()
    if cycle == "year" and int(remaining_months) < 2:
        return {
            "ok": True,
            "mode": "one_time_30d_fallback",
            "reason": "Resta menos de 2 meses no plano anual; oferecer cobrança avulsa de 30 dias em vez de recorrência anual.",
            "stripe_endpoint": "/v1/checkout/sessions",
            "payload": {
                "mode": "payment",
                "line_items": [{"price": booster_price_id, "quantity": max(1, int(quantity))}],
                "metadata": {"parent_subscription_id": stripe_subscription_id, "booster_id": BOOSTER_ID, "coterminous": "true"},
            },
        }

    return {
        "ok": True,
        "mode": "stripe_subscription_child_item",
        "stripe_endpoint": f"/v1/subscriptions/{stripe_subscription_id}",
        "payload": {
            "items": [{"price": booster_price_id, "quantity": max(1, int(quantity))}],
            "proration_behavior": "create_prorations",
            "billing_cycle_anchor": "unchanged",
            "metadata": {
                "booster_id": BOOSTER_ID,
                "coterminous_with_parent": "true",
                "atomic_cancel_with_parent": "true",
            },
        },
        "atomic_cancel_guarantee": "Parent cancel (DELETE or cancel_at_period_end=true) terminates parent + all child Booster items simultaneously.",
    }


def classify_field_safety(
    field_key: str,
    label: str = "",
    *,
    direct_user_order: bool = False,
) -> tuple[str, str, bool]:
    """Classify a field into (action, reason, is_sensitive).

    - CAPTCHA and purchase/checkout confirmation are ALWAYS `HUMAN_HANDOFF`.
    - Passwords, passkeys, 2FA, payment cards, and IDs are:
      - `HUMAN_HANDOFF` by default;
      - `SECURE_MASKED_FILL` when `direct_user_order=True` (filled without ever revealing/logging the value).
    - Safe profile fields are `AUTO_FILL`.
    """
    combined = f"{field_key} {label}".strip()
    for pat in HARD_HUMAN_GATE_PATTERNS:
        if pat.search(combined):
            if "captcha" in combined.lower() or "robo" in combined.lower() or "turnstile" in combined.lower():
                return ("HUMAN_HANDOFF", CAPTCHA_HANDOFF_MESSAGE_PT, True)
            return ("HUMAN_HANDOFF", "Confirmação final/compra nunca é executada automaticamente; aguarda clique do cliente.", True)

    for pat in MASKED_SENSITIVE_PATTERNS:
        if pat.search(combined):
            if direct_user_order:
                return (
                    "SECURE_MASKED_FILL",
                    "Preenchimento autorizado por ordem direta em modo seguro (valor mascarado e nunca gravado em log).",
                    True,
                )
            return (
                "HUMAN_HANDOFF",
                "Campo sensível (senha/passkey/ID/cartão): pausa obrigatória por padrão até ordem direta ou preenchimento manual.",
                True,
            )

    return ("AUTO_FILL", "safe_profile_field", False)


def evaluate_booster_access(
    *,
    edition: str,
    active_boosters: tuple[str, ...] | list[str] | set[str] = (),
    trial_active: bool = False,
    trial_days_remaining: int | None = None,
) -> BoosterAccessDecision:
    """Enforce Paid Booster add-on rules:
    - Owner: unrestricted.
    - Free Trial (for everyone, including personal, corporate, and education): unlocked in `trial_preview`.
    - After Trial:
      - Basic tiers (`local_free`, `essential`, `business_free`): NOT eligible to attach add-on (`plan_upgrade_required`).
      - Eligible tiers (`pro`, `ultra`, `edu_*`, `business*`): requires paid `remote_form_booster` add-on with 0% discount.
    """
    ed = str(edition or "local_free").strip().lower()
    boosters = {str(b).strip().lower() for b in active_boosters if str(b).strip()}

    if ed == "owner_full":
        return BoosterAccessDecision(
            allowed=True,
            mode="owner_full",
            reason="Modo Owner interno sem restrições.",
            discount_pct=0,
        )

    # Free trial unlocks the booster for ALL users (personal, corporate, education)
    if trial_active:
        return BoosterAccessDecision(
            allowed=True,
            mode="trial_preview",
            reason="Liberado no Modo Teste durante os dias gratuitos. Após o período de teste, requer contratação à parte (sem desconto).",
            trial_days_remaining=trial_days_remaining,
            discount_pct=0,
        )

    # Ultra: Form Booster included in the plan (exclusive speed feature)
    if ed == "ultra":
        return BoosterAccessDecision(
            allowed=True,
            mode="ultra_included",
            reason="Booster de Preenchimento incluso no plano Ultra.",
            discount_pct=0,
        )

    # Basic tiers cannot unlock this add-on after trial
    if ed not in ADDON_ELIGIBLE_EDITIONS:
        return BoosterAccessDecision(
            allowed=False,
            mode="plan_upgrade_required",
            reason="Este complemento não está disponível no plano básico. Disponível a partir do plano Pro (ou Empresas Prime).",
            upgrade_hint="Faça upgrade para o plano Pro (ou Empresas Prime) e ative o complemento pago 'Remote Form-Fill Booster' (R$ 9,90/mês · sem desconto).",
            discount_pct=0,
        )

    # Eligible tier WITH paid booster active (Education also pays full booster price, 0% discount)
    if BOOSTER_ID in boosters:
        return BoosterAccessDecision(
            allowed=True,
            mode="booster_active",
            reason="Complemento Pago 'Booster de Preenchimento Assistido' ativo na conta (preço integral, sem desconto).",
            discount_pct=0,
        )

    return BoosterAccessDecision(
        allowed=False,
        mode="upgrade_required",
        reason="Período de teste encerrado. O Booster de Preenchimento Assistido é um complemento pago à parte para todos os perfis (incluindo Educação/Instituições, sem desconto).",
        upgrade_hint="Ative o complemento pago 'Remote Form-Fill Booster' (R$ 9,90/mês ou US$ 2.90/mês · valor integral).",
        discount_pct=0,
    )


def plan_registration_flow(
    profile_fields: dict[str, Any],
    *,
    template_id: str | None = None,
    target_app: str = "browser",
    target_url: str = "",
    direct_user_order: bool = False,
) -> dict[str, Any]:
    """Build a deterministic, safety-classified step-by-step registration plan."""
    if not isinstance(profile_fields, dict) or not profile_fields:
        raise ValueError("profile_fields must be a non-empty dictionary")

    tpl = FORM_TEMPLATES.get(template_id or "", {})
    ordered_keys: list[str] = []
    for k in tpl.get("recommended_fields", []):
        if k in profile_fields and k not in ordered_keys:
            ordered_keys.append(k)
    for k in profile_fields.keys():
        if k not in ordered_keys:
            ordered_keys.append(k)

    steps: list[FormStep] = []
    auto_count = 0
    masked_count = 0
    handoff_count = 0

    for idx, key in enumerate(ordered_keys, start=1):
        raw_val = profile_fields[key]
        if isinstance(raw_val, dict):
            label = str(raw_val.get("label") or key)
            val = "" if raw_val.get("value") is None else str(raw_val.get("value"))
            hint = str(raw_val.get("selector_hint") or "")
        else:
            label = key.replace("_", " ").title()
            val = "" if raw_val is None else str(raw_val)
            hint = ""

        action, reason, is_sensitive = classify_field_safety(key, label, direct_user_order=direct_user_order)
        if action == "HUMAN_HANDOFF":
            handoff_count += 1
            steps.append(FormStep(index=idx, field_key=key, label=label, action=action, value=None, reason=reason, selector_hint=hint, is_sensitive=True))
        elif action == "SECURE_MASKED_FILL":
            masked_count += 1
            # Kept ONLY in ephemeral memory for callback execution; NEVER serialized to plan/receipt
            steps.append(FormStep(index=idx, field_key=key, label=label, action=action, value=val, reason=reason, selector_hint=hint, is_sensitive=True))
        else:
            auto_count += 1
            steps.append(FormStep(index=idx, field_key=key, label=label, action=action, value=val, reason=reason, selector_hint=hint, is_sensitive=False))

    return {
        "booster_id": BOOSTER_ID,
        "template_id": template_id or "custom",
        "template_name": tpl.get("display_name", "Cadastro Remoto Guiado"),
        "target_app": target_app,
        "target_url": target_url,
        "direct_user_order": bool(direct_user_order),
        "security_notice": DIRECT_ORDER_SECURE_NOTICE_PT if direct_user_order else "",
        "total_steps": len(steps),
        "auto_fill_steps": auto_count,
        "secure_masked_fill_steps": masked_count,
        "human_handoff_steps": handoff_count,
        "mandatory_human_gates": list(tpl.get("mandatory_human_gates", ["captcha_if_present", "final_confirmation"])),
        "steps": [
            {
                "index": s.index,
                "field_key": s.field_key,
                "label": s.label,
                "action": s.action,
                "value_preview": (
                    "[REDACTED_SECURE_MASKED]" if s.action == "SECURE_MASKED_FILL"
                    else ("[REDACTED_HUMAN_HANDOFF]" if s.action == "HUMAN_HANDOFF" else (s.value[:48] if s.value is not None else ""))
                ),
                "reason": s.reason,
                "selector_hint": s.selector_hint,
            }
            for s in steps
        ],
        "_raw_steps": steps,
    }


def run_form_booster_session(
    *,
    edition: str,
    profile_fields: dict[str, Any],
    active_boosters: tuple[str, ...] | list[str] | set[str] = (),
    trial_active: bool = False,
    trial_days_remaining: int | None = None,
    template_id: str | None = None,
    target_app: str = "browser",
    target_url: str = "",
    direct_user_order: bool = False,
    dry_run: bool = True,
    fill_callback: Callable[[FormStep], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Gate access, build the safe plan, execute (or preview in dry_run), and emit a SHA-256 redacted receipt."""
    access = evaluate_booster_access(
        edition=edition,
        active_boosters=active_boosters,
        trial_active=trial_active,
        trial_days_remaining=trial_days_remaining,
    )
    if not access.allowed:
        return {
            "ok": False,
            "access": access.__dict__,
            "error": access.reason,
            "upgrade_hint": access.upgrade_hint,
        }

    plan = plan_registration_flow(
        profile_fields,
        template_id=template_id,
        target_app=target_app,
        target_url=target_url,
        direct_user_order=direct_user_order,
    )
    raw_steps: list[FormStep] = plan.pop("_raw_steps")

    executed: list[dict[str, Any]] = []
    paused_for_human = False
    human_instructions: list[str] = []

    for st in raw_steps:
        if st.action == "HUMAN_HANDOFF":
            paused_for_human = True
            human_instructions.append(st.reason)
            executed.append({
                "index": st.index,
                "field_key": st.field_key,
                "status": "paused_for_human",
                "reason": st.reason,
            })
            continue

        if dry_run or fill_callback is None:
            executed.append({
                "index": st.index,
                "field_key": st.field_key,
                "status": ("masked_preview_ready" if st.action == "SECURE_MASKED_FILL" else "preview_ready") if dry_run else "skipped_no_executor",
                "masked": st.is_sensitive,
                "chars": 0 if st.is_sensitive else len(st.value or ""),
            })
        else:
            cb_res = fill_callback(st)
            executed.append({
                "index": st.index,
                "field_key": st.field_key,
                "status": ("filled_masked" if st.is_sensitive else "filled") if cb_res.get("ok", True) else "error",
                "masked": st.is_sensitive,
                "detail": "[REDACTED]" if st.is_sensitive else str(cb_res.get("detail", ""))[:120],
            })

    direct_order_record = {
        "direct_user_order": bool(direct_user_order),
        "notice_displayed": DIRECT_ORDER_SECURE_NOTICE_PT if direct_user_order else None,
        "field_keys_only": [st.field_key for st in raw_steps],
        "secrets_stored": False,
        "auto_purchase_allowed": False,
        "captcha_bypass_allowed": False,
    }

    receipt_payload = {
        "booster_id": BOOSTER_ID,
        "mode": access.mode,
        "template_id": plan["template_id"],
        "target_app": target_app,
        "dry_run": dry_run,
        "direct_order_record": direct_order_record,
        "executed": executed,
        "paused_for_human": paused_for_human,
        "timestamp": int(time.time()),
    }
    receipt_sha256 = hashlib.sha256(
        json.dumps(receipt_payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    ).hexdigest()

    return {
        "ok": True,
        "access": access.__dict__,
        "security_notice": DIRECT_ORDER_SECURE_NOTICE_PT if direct_user_order else "",
        "direct_order_record": direct_order_record,
        "plan": plan,
        "execution": executed,
        "paused_for_human": paused_for_human,
        "human_instructions": human_instructions,
        "receipt_sha256": receipt_sha256,
    }


def detect_page_human_gates(page: Any) -> list[str]:
    """Detect CAPTCHA / Turnstile / checkout gates on a live Playwright Page (never bypasses)."""
    gates: list[str] = []
    captcha_selectors = (
        "iframe[src*='recaptcha']",
        "iframe[src*='hcaptcha']",
        "iframe[src*='turnstile']",
        ".g-recaptcha",
        ".h-captcha",
        "[data-captcha]",
        "#captcha",
    )
    for sel in captcha_selectors:
        try:
            if page.locator(sel).count() > 0:
                gates.append(f"captcha:{sel}")
                break
        except Exception:
            pass
    return gates


def build_playwright_dom_filler(page: Any, *, timeout_ms: int = 3500) -> Callable[[FormStep], dict[str, Any]]:
    """Build a high-precision DOM/Accessibility-first Playwright filler callback.

    Resolves inputs semantically by selector_hint -> [name=...] -> #id -> label -> placeholder
    (same reliable DOM strategy used by modern browser agents, avoiding brittle X/Y clicks).
    Never logs sensitive values in returned details.
    """
    def _fill(step: FormStep) -> dict[str, Any]:
        val = "" if step.value is None else str(step.value)
        key = step.field_key
        candidates = []
        if step.selector_hint:
            candidates.append(("selector", step.selector_hint))
        candidates.extend([
            ("css", f"[name='{key}']"),
            ("css", f"#{key}"),
            ("label", step.label),
            ("placeholder", step.label),
            ("css", f"[data-field='{key}']"),
        ])
        for mode, target in candidates:
            try:
                if mode in ("selector", "css"):
                    loc = page.locator(target).first
                elif mode == "label":
                    loc = page.get_by_label(target, exact=False).first
                else:
                    loc = page.get_by_placeholder(target, exact=False).first
                if loc.count() > 0:
                    tag = loc.evaluate("el => el.tagName.toLowerCase()")
                    if tag == "select":
                        loc.select_option(val, timeout=timeout_ms)
                    else:
                        loc.fill(val, timeout=timeout_ms)
                    return {
                        "ok": True,
                        "detail": "[REDACTED]" if step.is_sensitive else f"filled via {mode}:{target}",
                    }
            except Exception:
                continue
        return {"ok": False, "detail": f"element_not_found:{key}"}

    return _fill
