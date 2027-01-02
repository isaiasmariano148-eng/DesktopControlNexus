"""Desktop Control Nexus — Ultra-Light Matte Local Dashboard UI (Zero External Dependencies).

Features:
- 4 curated matte & daylight themes: Fosco Escuro (default), Dia Claro, Noite Nexus, Fosco Esmeralda
  plus 1-click Dia/Noite switch persisted locally.
- 4 selectable dashboard layouts: Bento Operacional, Enxuto, Estúdio (Sidebar + Hero), Foco Comando.
- Strictly loopback-only (`127.0.0.1:<ephemeral_port>/<csrf_token>/`) with CSP nonce, Host check,
  Origin check, and `X-Nexus-Session` token — zero network exposure, local privacy, <40ms load.
"""
from __future__ import annotations

import hmac
import json
import os
import pathlib
import platform
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from nexus_device_mesh import DeviceMeshStore
from nexus_oauth import RealOAuthManager, load_oauth_config, save_oauth_config

from nexus_diagnostics import (
    VALID_CATEGORIES,
    build_github_issue_url,
    build_sanitized_report,
    list_app_feedback,
    save_app_feedback,
    save_local_report,
)
from nexus_entitlement import (
    COMMERCIAL_PLANS,
    FREE_TOOLS,
    ClassroomSeatStore,
    check_classroom_command_safety,
    get_seat_limit_for_edition,
    grant_owner_policy,
    issue_classroom_invite,
    revoke_owner_policy,
    cancel_commercial_license_at_period_end,
    get_plan_operational_limits,
    validate_addon_selection_for_edition,
    verify_academic_email,
    verify_corporate_email,
)
from nexus_remote_core import NexusRemoteCore, VERSION
from nexus_updater import AutoUpdater

VALID_THEMES = ('matte-dark', 'daylight', 'nexus-midnight', 'matte-emerald')


def _load_pricing_data() -> dict[str, Any]:
    candidates = [Path(__file__).with_name('pricing.json')]
    if getattr(sys, '_MEIPASS', None):
        candidates.insert(0, Path(sys._MEIPASS) / 'pricing.json')
    for pf in candidates:
        if pf.is_file():
            try:
                return json.loads(pf.read_text(encoding='utf8'))
            except Exception:
                continue
    return {}


def _emv_tlv(tag: str, value: str) -> str:
    return f'{tag}{len(value):02d}{value}'


def _pix_crc16(payload: str) -> str:
    crc = 0xFFFF
    for b in payload.encode('utf-8'):
        crc ^= (b << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f'{crc:04X}'


def _build_pix_brcode(key: str, merchant_name: str, merchant_city: str, amount: float | None = None, txid: str = 'NEXUS') -> str:
    import re as _re
    import unicodedata as _ud
    def _clean(s: str, maxlen: int) -> str:
        s = _ud.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
        s = _re.sub(r'[^A-Za-z0-9 ]+', '', s).strip().upper()
        return (s or 'NEXUS')[:maxlen]
    clean_txid = _re.sub(r'[^A-Za-z0-9]+', '', txid).upper()[:25] or 'NEXUS'
    mai = _emv_tlv('00', 'br.gov.bcb.pix') + _emv_tlv('01', key.strip())
    parts = [
        _emv_tlv('00', '01'),
        _emv_tlv('26', mai),
        _emv_tlv('52', '0000'),
        _emv_tlv('53', '986'),
    ]
    if amount is not None and amount > 0:
        parts.append(_emv_tlv('54', f'{amount:.2f}'))
    parts.extend([
        _emv_tlv('58', 'BR'),
        _emv_tlv('59', _clean(merchant_name, 25)),
        _emv_tlv('60', _clean(merchant_city, 15)),
        _emv_tlv('62', _emv_tlv('05', clean_txid)),
    ])
    raw = ''.join(parts) + '6304'
    return raw + _pix_crc16(raw)


def _generate_pix_charge(amount: float, txid_suffix: str = '') -> dict[str, Any]:
    pdata = _load_pricing_data()
    pix_cfg = pdata.get('pix') or {}
    key = str(pix_cfg.get('key') or '').strip()
    if not key:
        return {'ok': False, 'configured': False, 'error': 'Chave Pix não configurada em pricing.json.'}
    merchant = str(pix_cfg.get('merchant_name') or 'ISAIAS MARIANO').strip()
    city = str(pix_cfg.get('merchant_city') or 'BRASIL').strip()
    prefix = str(pix_cfg.get('txid_prefix') or 'NEXUS').strip()
    txid = f'{prefix}{txid_suffix or secrets.token_hex(4).upper()}'[:25]
    amt = round(float(amount), 2)
    payload = _build_pix_brcode(key, merchant, city, amount=amt if amt > 0 else None, txid=txid)
    qr_svg = ''
    try:
        import segno  # type: ignore
        qr = segno.make(payload, error='M')
        qr_svg = qr.svg_inline(scale=4, border=2, dark='#0f172a', light='#ffffff')
    except Exception:
        qr_svg = ''
    return {
        'ok': True,
        'configured': True,
        'key': key,
        'key_type': str(pix_cfg.get('key_type') or 'cpf'),
        'merchant_name': merchant,
        'merchant_city': city,
        'amount': amt,
        'amount_brl': f'{amt:.2f}'.replace('.', ','),
        'txid': txid,
        'payload': payload,
        'qr_svg': qr_svg,
    }


def _make_qr_svg(payload: str) -> str:
    try:
        import segno  # type: ignore
        return segno.make(payload, error='M').svg_inline(scale=4, border=2, dark='#0f172a', light='#ffffff')
    except Exception:
        return ''


def _generate_international_charge(
    *,
    market: str,
    payment_method: str,
    amount: float,
    currency: str,
    order_ref: str,
    item_label: str,
) -> dict[str, Any]:
    """Builds verified lowest-fee local/international payment rails (SEPA EPC QR, Wise USD ACH/WiseTag, PayPal Cards)."""
    from urllib.parse import urlencode

    pdata = _load_pricing_data()
    intl = pdata.get('international_payments') or {}
    holder = str(intl.get('account_holder') or 'ISAIAS MARIANO').strip()
    wise = intl.get('wise') or {}
    sepa = wise.get('eur_sepa') or {}
    usd = wise.get('usd_local') or {}
    pp = intl.get('paypal') or {}
    wise_url = str(wise.get('pay_url') or 'https://wise.com/pay/me/isaiasm204').strip()
    wisetag = str(wise.get('wisetag') or '@isaiasm204').strip()
    pp_email = str(pp.get('email') or 'isaiasmariano_1@hotmail.com').strip()

    amt = round(float(amount), 2)
    cur = currency.upper()
    pm = payment_method.lower()

    paypal_url = 'https://www.paypal.com/cgi-bin/webscr?' + urlencode({
        'cmd': '_xclick',
        'business': pp_email,
        'item_name': f'Desktop Control Nexus {item_label} ({order_ref})',
        'amount': f'{amt:.2f}',
        'currency_code': cur,
        'no_shipping': '1',
    })

    if pm in ('sepa', 'sepa_qr') and cur == 'EUR':
        iban = str(sepa.get('iban') or 'BE09905003176957').replace(' ', '').upper()
        bic = str(sepa.get('bic') or 'TRWIBEB1XXX').strip().upper()
        # Official European Payments Council (EPC069-12) SEPA Credit Transfer QR payload
        epc_payload = '\n'.join([
            'BCD',
            '002',
            '1',
            'SCT',
            bic,
            holder[:70],
            iban,
            f'EUR{amt:.2f}',
            '',
            '',
            f'{order_ref} Desktop Control Nexus'[:140],
        ])
        return {
            'ok': True,
            'rail': 'sepa_epc_qr',
            'title': f'SEPA Instant / EPC QR · EUR {amt:.2f} (0% fee)',
            'holder': holder,
            'iban': iban,
            'bic': bic,
            'wisetag': wisetag,
            'wise_url': wise_url,
            'paypal_url': paypal_url,
            'amount': amt,
            'currency': 'EUR',
            'copy_payload': iban,
            'epc_payload': epc_payload,
            'qr_svg': _make_qr_svg(epc_payload),
            'fee_note': str(sepa.get('fee_note') or 'EUR 0.00 SEPA Instant/Standard'),
        }

    if pm in ('wise', 'wise_ach', 'ach'):
        return {
            'ok': True,
            'rail': 'wise_global',
            'title': f'Wise Pay ({wisetag}) / USD ACH · {cur} {amt:.2f} (0% receive fee)',
            'holder': holder,
            'wisetag': wisetag,
            'wise_url': wise_url,
            'paypal_url': paypal_url,
            'bank_name': str(usd.get('bank_name') or 'Wise / Column Bank'),
            'routing_number': str(usd.get('routing_number') or '084009519'),
            'account_number': str(usd.get('account_number') or '818921675844572'),
            'swift_bic': str(usd.get('swift_bic') or 'TRWIUS35XXX'),
            'iban': str(sepa.get('iban') or 'BE09905003176957'),
            'amount': amt,
            'currency': cur,
            'copy_payload': wise_url,
            'qr_svg': _make_qr_svg(wise_url),
            'fee_note': str(usd.get('fee_note') or 'USD 0.00 domestic ACH receive'),
        }

    # PayPal / International Credit & Debit Cards (Visa, Mastercard, Amex in 200+ countries)
    return {
        'ok': True,
        'rail': 'paypal_card',
        'title': f'International Card / PayPal · {cur} {amt:.2f}',
        'holder': holder,
        'paypal_email': pp_email,
        'paypal_url': paypal_url,
        'wise_url': wise_url,
        'amount': amt,
        'currency': cur,
        'copy_payload': paypal_url,
        'qr_svg': _make_qr_svg(paypal_url),
        'fee_note': str(pp.get('fee_note') or 'Visa, Mastercard, Amex & PayPal global'),
    }
VALID_LAYOUTS = ('bento', 'studio', 'compact', 'command')

HTML_TEMPLATE = r"""<!doctype html>
<html lang="pt-BR" data-theme="matte-dark" data-layout="bento">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Desktop Control Nexus • Nexus IA by BeFree</title>
<link rel="icon" href="nexus.png">
<style>
:root{
  --bg:#121215;--bg-elev:#18181c;--bg-soft:#1f1f24;--edge:#2a2a31;--edge-hi:#3b3b45;
  --text:#f4f4f6;--muted:#a1a1aa;--accent:#e5bf6e;--accent-ink:#1a1406;
  --green:#34d399;--blue:#60a5fa;--red:#f87171;--shadow:0 10px 30px rgba(0,0,0,.28);
  --hero-bg:linear-gradient(125deg,#1d1d24,#141419 72%);
  --radius:14px;
}
[data-theme="daylight"]{
  --bg:#f4f5f7;--bg-elev:#ffffff;--bg-soft:#eef0f4;--edge:#dfe3ea;--edge-hi:#c7ceda;
  --text:#18181b;--muted:#52525b;--accent:#b4831a;--accent-ink:#ffffff;
  --green:#059669;--blue:#2563eb;--red:#dc2626;--shadow:0 6px 20px rgba(15,23,42,.07);
  --hero-bg:linear-gradient(125deg,#ffffff,#eef1f6 80%);
}
[data-theme="nexus-midnight"]{
  --bg:#0b101b;--bg-elev:#121a2b;--bg-soft:#182339;--edge:#24334f;--edge-hi:#39507a;
  --text:#f1f5f9;--muted:#9fb0cc;--accent:#f5c973;--accent-ink:#1b1304;
  --green:#5eead4;--blue:#7da7ff;--red:#fb7185;--shadow:0 12px 34px rgba(0,0,0,.36);
  --hero-bg:radial-gradient(ellipse at 85% 40%,#2a3f7a 0,#15203b 45%,#0f1627 100%);
}
[data-theme="matte-emerald"]{
  --bg:#0f1514;--bg-elev:#151e1c;--bg-soft:#1c2825;--edge:#273834;--edge-hi:#39544d;
  --text:#eff7f5;--muted:#96b0aa;--accent:#34d399;--accent-ink:#052117;
  --green:#34d399;--blue:#67e8f9;--red:#fb7185;--shadow:0 10px 30px rgba(0,0,0,.32);
  --hero-bg:linear-gradient(125deg,#182723,#101715 75%);
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 'Segoe UI',system-ui,-apple-system,sans-serif;min-height:100vh;transition:background .18s,color .18s}
button,input,select,textarea{font:inherit;color:inherit}
button,select{cursor:pointer}
button:focus-visible,select:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--accent);outline-offset:2px}

/* Header */
header{position:sticky;top:0;z-index:10;background:color-mix(in srgb,var(--bg-elev) 90%,transparent);backdrop-filter:blur(14px);border-bottom:1px solid var(--edge);padding:12px 24px;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:12px}
.brand img{width:40px;height:40px;object-fit:contain;filter:drop-shadow(0 0 10px color-mix(in srgb,var(--accent) 35%,transparent))}
.brand h1{margin:0;font-size:17px;font-weight:700;letter-spacing:.2px}
.brand small{display:block;font-size:11px;color:var(--muted)}
.controls{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.pill-group{display:inline-flex;background:var(--bg-soft);border:1px solid var(--edge);border-radius:10px;padding:3px;gap:2px}
.pill-btn{border:0;background:transparent;color:var(--muted);padding:5px 10px;border-radius:7px;font-size:12px;font-weight:600;transition:all .15s}
.pill-btn.active{background:var(--bg-elev);color:var(--text);box-shadow:0 1px 4px rgba(0,0,0,.2)}
.sel{background:var(--bg-soft);border:1px solid var(--edge);border-radius:9px;padding:6px 10px;font-size:12px;font-weight:600}
.status-chip{display:inline-flex;align-items:center;gap:7px;padding:6px 12px;border-radius:999px;border:1px solid var(--edge);background:var(--bg-soft);font-size:12px;font-weight:600}
.dot{width:8px;height:8px;border-radius:50%;background:var(--muted)}
.status-chip.ok .dot{background:var(--green);box-shadow:0 0 8px var(--green)}

/* Shell Layouts */
.wrap{max-width:1280px;margin:0 auto;padding:22px 24px 40px}
.shell{display:grid;grid-template-columns:1fr;gap:18px}
.sidebar{display:none}
.topbar-nav{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px}
.nav-btn{border:1px solid var(--edge);background:var(--bg-elev);color:var(--muted);padding:8px 14px;border-radius:10px;font-size:13px;font-weight:600;transition:all .15s}
.nav-btn:hover{border-color:var(--edge-hi);color:var(--text)}
.nav-btn.active{background:color-mix(in srgb,var(--accent) 16%,var(--bg-elev));border-color:var(--accent);color:var(--text)}

/* Layout: Studio (Sidebar + Hero) */
[data-layout="studio"] .shell{grid-template-columns:220px minmax(0,1fr);gap:24px}
[data-layout="studio"] .sidebar{display:flex;flex-direction:column;gap:4px;position:sticky;top:84px;align-self:start;background:var(--bg-elev);border:1px solid var(--edge);border-radius:var(--radius);padding:14px}
[data-layout="studio"] .sidebar .nav-btn{width:100%;text-align:left;border:0;background:transparent}
[data-layout="studio"] .sidebar .nav-btn.active{background:color-mix(in srgb,var(--accent) 16%,transparent);color:var(--text);border-left:3px solid var(--accent);border-radius:8px}
[data-layout="studio"] .topbar-nav{display:none}
.side-title{font-size:10px;letter-spacing:1.4px;color:var(--muted);font-weight:700;padding:8px 10px 4px;text-transform:uppercase}

/* Layout: Compact (Enxuto) */
[data-layout="compact"] .wrap{max-width:860px}
[data-layout="compact"] .hero{display:none}
[data-layout="compact"] .bento-grid{grid-template-columns:1fr}

/* Layout: Command (Raycast Foco) */
[data-layout="command"] .wrap{max-width:980px}
[data-layout="command"] .hero{min-height:110px;padding:18px 22px}
[data-layout="command"] .cmd-bar{display:flex}
.cmd-bar{display:none;gap:10px;margin-bottom:16px;background:var(--bg-elev);border:1px solid var(--edge-hi);border-radius:12px;padding:10px 14px;align-items:center}
.cmd-bar input{flex:1;background:transparent;border:0;font-size:14px;outline:none}

/* Hero */
.hero{position:relative;overflow:hidden;border:1px solid var(--edge);border-radius:18px;background:var(--hero-bg);padding:22px 26px;margin-bottom:18px;display:flex;align-items:center;justify-content:space-between;gap:20px;box-shadow:var(--shadow)}
.hero-kicker{font-size:11px;font-weight:700;letter-spacing:1.6px;color:var(--accent);text-transform:uppercase}
.hero h2{margin:4px 0 6px;font-size:24px;line-height:1.2;letter-spacing:-.4px}
.hero p{margin:0;color:var(--muted);max-width:620px;font-size:13px}
.hero-logo{width:76px;height:76px;object-fit:contain;filter:drop-shadow(0 0 22px color-mix(in srgb,var(--accent) 40%,transparent));flex-shrink:0}

/* Cards & Bento Grid */
.bento-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.card{background:var(--bg-elev);border:1px solid var(--edge);border-radius:var(--radius);padding:20px;box-shadow:var(--shadow)}
.card.span2{grid-column:span 2}
.card h3{margin:0 0 4px;font-size:15px;font-weight:700}
.sub{font-size:12px;color:var(--muted);margin:0 0 14px}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:16px}
.kpi{background:var(--bg-elev);border:1px solid var(--edge);border-radius:12px;padding:14px 16px}
.kpi span{display:block;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.8px}
.kpi strong{display:block;font-size:20px;margin-top:4px;font-variant-numeric:tabular-nums}
.kpi small{display:block;font-size:11px;color:var(--muted);margin-top:2px}

.btn{border:1px solid var(--edge-hi);background:var(--bg-soft);color:var(--text);padding:9px 14px;border-radius:9px;font-size:13px;font-weight:600;transition:all .14s}
.btn:hover:not(:disabled){border-color:var(--accent);transform:translateY(-1px)}
.btn.primary{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.btn.danger{color:var(--red);border-color:color-mix(in srgb,var(--red) 45%,var(--edge))}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.clients{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.note{margin-top:12px;padding:10px 12px;border-radius:9px;background:var(--bg-soft);border:1px solid var(--edge);font-size:12px;color:var(--muted)}
.note.ok{border-color:color-mix(in srgb,var(--green) 50%,var(--edge));color:var(--green)}
.note.err{border-color:color-mix(in srgb,var(--red) 50%,var(--edge));color:var(--red)}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid var(--edge);background:var(--bg-soft);color:var(--muted)}
.badge.free{color:var(--green);border-color:color-mix(in srgb,var(--green) 45%,var(--edge))}
.badge.pro{color:var(--accent);border-color:color-mix(in srgb,var(--accent) 45%,var(--edge))}

.tool-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:12px}
.tool-item{background:var(--bg-soft);border:1px solid var(--edge);border-radius:10px;padding:10px 12px;display:flex;justify-content:space-between;align-items:start;gap:10px}
.tool-item b{display:block;font-size:13px;font-family:Consolas,monospace}
.tool-item small{color:var(--muted);font-size:11px;display:block;margin-top:2px}

/* Luxury Dynamic Plans UI (Gold + Animated Crowns + Live Particles) */
#view-plans .card.plans-lux-shell{position:relative;overflow:visible;background:radial-gradient(ellipse at 50% 0%,rgba(212,175,55,.11),transparent 58%),linear-gradient(180deg,#0b0d14 0%,#08090f 100%);border:1px solid rgba(212,175,55,.28);box-shadow:0 24px 64px rgba(0,0,0,.55);padding:26px 22px 24px}
[data-theme="daylight"] #view-plans .card.plans-lux-shell{background:radial-gradient(ellipse at 50% 0%,rgba(212,175,55,.16),transparent 60%),linear-gradient(180deg,#161923 0%,#0d1018 100%);color:#f8fafc}
.plans-lux-head{text-align:center;margin-bottom:16px}
.plans-lux-brand{display:inline-flex;align-items:center;justify-content:center;gap:11px;margin-bottom:6px}
.plans-lux-brand img{width:34px;height:34px;border-radius:10px;padding:2px;background:linear-gradient(145deg,#252015,#0c0a07);border:1.5px solid rgba(234,197,104,.75);box-shadow:0 0 18px rgba(212,175,55,.35)}
.plans-lux-brand span{font-size:24px;font-weight:800;letter-spacing:-.3px;background:linear-gradient(180deg,#fff4cc 0%,#e5be5c 52%,#b58328 100%);-webkit-background-clip:text;background-clip:text;color:transparent}
.plans-lux-head h3{margin:0;font-size:15px;font-weight:600;color:#cbd5e1;letter-spacing:.1px}
.plans-lux-head .sub{max-width:780px;margin:6px auto 0;font-size:12px;color:#94a3b8}

.plan-toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;max-width:980px;margin:14px auto 34px;padding:6px 8px;border-radius:14px;background:rgba(15,18,28,.88);border:1px solid rgba(212,175,55,.3);box-shadow:inset 0 1px 0 rgba(255,235,170,.08),0 8px 24px rgba(0,0,0,.35)}
.plan-toolbar .pill-group{background:transparent;border:0;padding:0;gap:4px}
.plan-toolbar .pill-btn{border-radius:10px;padding:7px 14px;font-size:12px;font-weight:600;color:#cbd5e1;border:1px solid transparent;transition:all .2s ease}
.plan-toolbar .pill-btn:hover{color:#fef08a;background:rgba(212,175,55,.08)}
.plan-toolbar .pill-btn.active{background:linear-gradient(180deg,rgba(212,175,55,.22),rgba(161,118,28,.16));color:#fde68a;border:1px solid rgba(234,197,104,.62);box-shadow:0 0 14px rgba(212,175,55,.2)}

.plans{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-top:10px;align-items:stretch}
.plan{--mx:50%;--my:20%;position:relative;min-width:0;background:radial-gradient(280px circle at var(--mx) var(--my),rgba(234,197,104,.13),transparent 70%),linear-gradient(180deg,#1a1d26 0%,#10121a 38%,#0b0d13 100%);border:1.5px solid rgba(212,175,55,.52);border-radius:18px;padding:18px 14px 16px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;color:#f1f5f9;box-shadow:inset 0 1px 0 rgba(255,240,190,.16),0 14px 34px rgba(0,0,0,.45);transition:transform .24s cubic-bezier(.2,.8,.2,1),box-shadow .24s ease,border-color .24s ease;animation:planEnter .38s ease backwards}
.plan::after{content:'';position:absolute;inset:4px;border-radius:14px;border:1px solid rgba(212,175,55,.16);pointer-events:none}
.plan:hover,.plan.is-synced{transform:translateY(-6px);border-color:rgba(248,215,120,.92);box-shadow:inset 0 1px 0 rgba(255,244,204,.28),0 20px 44px rgba(0,0,0,.58),0 0 26px rgba(212,175,55,.22)}
.plan.plan-pro,.plan.featured{border-width:2px;border-color:#f3cf6d;background:radial-gradient(300px circle at var(--mx) var(--my),rgba(250,204,21,.2),transparent 68%),linear-gradient(180deg,#2a2315 0%,#15130f 42%,#0c0c11 100%);box-shadow:inset 0 1px 0 rgba(255,244,196,.35),0 0 34px rgba(245,188,52,.28),0 18px 42px rgba(0,0,0,.55);animation:planEnter .38s ease backwards,goldAuraPulse 3.6s ease-in-out infinite}
.plan.plan-ultra,.plan.plan-black{border-width:1.8px;border-color:rgba(110,231,130,.72);background:radial-gradient(300px circle at var(--mx) var(--my),rgba(74,222,128,.16),transparent 68%),linear-gradient(180deg,#15241b 0%,#101514 42%,#0a0d0e 100%);box-shadow:inset 0 1px 0 rgba(187,247,208,.24),0 0 30px rgba(74,222,128,.22),0 18px 42px rgba(0,0,0,.55);animation:planEnter .38s ease backwards,emeraldAuraPulse 3.4s ease-in-out infinite}
.plan.plan-ultra:hover,.plan.plan-black:hover{border-color:#86efac;box-shadow:inset 0 1px 0 rgba(220,252,231,.35),0 0 40px rgba(74,222,128,.36),0 22px 48px rgba(0,0,0,.6)}

/* Animated Floating 3D Crowns + Live Canvas Particles */
.plan-crown-stage{position:absolute;top:-42px;left:50%;transform:translateX(-50%);width:150px;height:66px;pointer-events:none;z-index:8;display:flex;align-items:center;justify-content:center}
.plan-crown-canvas{position:absolute;inset:-14px -18px -6px -18px;width:calc(100% + 36px);height:calc(100% + 20px);pointer-events:none}
.plan-crown-svg{position:relative;z-index:2;width:62px;height:46px;filter:drop-shadow(0 6px 12px rgba(0,0,0,.65));animation:crownFloat 2.8s ease-in-out infinite}
.plan-crown-stage.is-gold .plan-crown-svg{filter:drop-shadow(0 0 14px rgba(250,204,21,.75)) drop-shadow(0 6px 10px rgba(0,0,0,.7))}
.plan-crown-stage.is-emerald .plan-crown-svg{filter:drop-shadow(0 0 16px rgba(74,222,128,.85)) drop-shadow(0 6px 10px rgba(0,0,0,.7));animation:crownFloat 2.5s ease-in-out infinite}

.plan-head-box{text-align:center;padding:8px 6px 10px;border-radius:12px;background:linear-gradient(180deg,rgba(255,255,255,.045),rgba(255,255,255,.01));border-bottom:1px solid rgba(212,175,55,.18)}
.plan-name{display:block;font-size:20px;font-weight:800;letter-spacing:-.2px;color:#f8fafc;margin-top:2px}
.plan-badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:9.5px;font-weight:800;letter-spacing:.45px;text-transform:uppercase;margin-bottom:4px}
.plan-badge.b-free{background:rgba(16,185,129,.16);color:#6ee7b7;border:1px solid rgba(52,211,153,.4)}
.plan-badge.b-essential{background:rgba(56,189,248,.14);color:#7dd3fc;border:1px solid rgba(56,189,248,.4)}
.plan-badge.b-pro{background:linear-gradient(90deg,#f6d365,#d4a026);color:#141006}
.plan-badge.b-ultra{background:rgba(74,222,128,.16);color:#86efac;border:1px solid rgba(74,222,128,.5)}
.plan-badge.b-business{background:linear-gradient(90deg,#f6d365,#d4a026);color:#141006}
.plan-badge.b-platinum{background:rgba(148,163,184,.18);color:#e2e8f0;border:1px solid rgba(148,163,184,.45)}
.plan-badge.b-black{background:rgba(74,222,128,.16);color:#86efac;border:1px solid rgba(74,222,128,.5)}

.plan .price-row{display:flex;align-items:baseline;justify-content:center;gap:6px;flex-wrap:wrap;margin:4px 0 2px}
.plan .price{font-size:28px;font-weight:900;letter-spacing:-.6px;font-variant-numeric:tabular-nums;background:linear-gradient(180deg,#fff7d6 0%,#e8c266 55%,#b8872b 100%);-webkit-background-clip:text;background-clip:text;color:transparent;animation:pricePop .28s ease}
.plan-strike{font-size:12px;color:#94a3b8;text-decoration:line-through;font-weight:600}
.plan .subprice{font-size:11px;color:#9ca3af;line-height:1.35;text-align:center;margin-bottom:6px}
.plan-quota-pill{display:inline-flex;align-items:center;justify-content:center;gap:5px;padding:5px 12px;border-radius:999px;background:rgba(8,10,16,.86);border:1px solid rgba(212,175,55,.4);font-size:11px;font-weight:700;color:#fde68a;box-shadow:inset 0 1px 0 rgba(255,235,170,.12)}

.plan-cols-2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:4px 2px;flex:1}
.plan-sec{border-top:0;padding-top:2px;margin-top:0}
.plan-sec-lbl{font-size:9.5px;font-weight:800;letter-spacing:.55px;text-transform:uppercase;color:#d6b978;margin-bottom:6px;line-height:1.25}
.plan-check-list{list-style:none;padding:0;margin:0;display:flex;flex-direction:column;gap:7px;font-size:11.2px;color:#e2e8f0}
.plan-check-list li{display:flex;align-items:flex-start;gap:6px;line-height:1.34}
.plan-check-list li::before{content:'✓';display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;margin-top:1px;border-radius:50%;font-size:9px;font-weight:900;background:linear-gradient(180deg,#f6d365,#b8862b);color:#120e05;flex-shrink:0}
.plan.plan-ultra .plan-check-list li::before,.plan.plan-black .plan-check-list li::before{background:linear-gradient(180deg,#a7f3d0,#22c55e);color:#052e16}

.plan-cta-wrap{display:flex;flex-direction:column;gap:7px;margin-top:auto;padding-top:10px}
.plan-cta-pill{position:relative;overflow:hidden;width:100%;padding:10px 14px;border-radius:999px;font-size:12.5px;font-weight:800;letter-spacing:.15px;cursor:pointer;transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease;background:linear-gradient(180deg,#1e2028,#11131a);color:#f3dfaa;border:1.4px solid rgba(212,175,55,.68);box-shadow:inset 0 1px 0 rgba(255,240,190,.16)}
.plan-cta-pill:hover{transform:translateY(-1px);border-color:#fde047;color:#fffbeb;box-shadow:0 6px 18px rgba(212,175,55,.28)}
.plan-cta-pill.is-gold{background:linear-gradient(180deg,#f9df84 0%,#dca73b 52%,#b9821f 100%);color:#140f04;border:1.4px solid #fef08a;box-shadow:0 6px 22px rgba(234,179,8,.42),inset 0 1px 0 rgba(255,255,255,.55)}
.plan-cta-pill.is-gold::after{content:'';position:absolute;top:0;left:-120%;width:65%;height:100%;background:linear-gradient(110deg,transparent,rgba(255,255,255,.52),transparent);animation:goldSheen 3.2s ease-in-out infinite}
.plan-cta-pill.is-gold:hover{transform:translateY(-2px) scale(1.015);box-shadow:0 10px 28px rgba(245,190,40,.58)}
.plan-cta-pill.is-edu{font-size:11px;padding:7px 12px;opacity:.92}

.plan-compare-wrap{margin-top:20px;border:1.3px solid rgba(212,175,55,.42);border-radius:14px;overflow-x:auto;background:linear-gradient(180deg,#12141c,#0b0d13);box-shadow:0 12px 30px rgba(0,0,0,.4)}
.plan-compare{width:100%;border-collapse:collapse;font-size:12px;color:#e2e8f0}
.plan-compare th,.plan-compare td{padding:10px 14px;border-bottom:1px solid rgba(212,175,55,.2);border-right:1px solid rgba(212,175,55,.14);text-align:left;transition:background .18s ease}
.plan-compare th:last-child,.plan-compare td:last-child{border-right:0}
.plan-compare th{font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:.45px;color:#e7cb82;background:rgba(212,175,55,.08)}
.plan-compare tr:last-child td{border-bottom:none}
.plan-compare tr:hover td{background:rgba(212,175,55,.05)}
.plan-compare .col-hi{background:rgba(234,197,104,.13)!important;color:#fffbeb}

/* Luxury Gold Modular Add-ons Simulator */
.mod-sim-box{margin-top:20px;padding:18px 18px 16px;border-radius:16px;border:1.4px solid rgba(212,175,55,.45);background:radial-gradient(ellipse at 50% 0%,rgba(212,175,55,.1),transparent 62%),linear-gradient(180deg,#141720 0%,#0b0d13 100%);box-shadow:inset 0 1px 0 rgba(255,240,190,.14),0 14px 34px rgba(0,0,0,.42);color:#f1f5f9}
.mod-sim-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px}
.mod-sim-title{margin:0;font-size:16px;font-weight:800;display:inline-flex;align-items:center;gap:8px;background:linear-gradient(180deg,#fff5cc 0%,#e5be5c 58%,#b8862b 100%);-webkit-background-clip:text;background-clip:text;color:transparent}
.nx-rocket-stage{position:relative;display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:9px;background:rgba(229,190,92,.12);border:1px solid rgba(229,190,92,.32);overflow:hidden;flex-shrink:0}
.nx-rocket-ic{display:inline-block;font-size:15px;line-height:1;color:#fff;animation:nxRocketFloat 2.1s ease-in-out infinite}
.nx-rstar{position:absolute;font-size:8px;color:#fde68a;opacity:0;pointer-events:none;animation:nxStarPass 1.9s linear infinite}
.nx-rstar.s1{left:4px;animation-delay:0s}.nx-rstar.s2{right:4px;animation-delay:.65s}.nx-rstar.s3{left:13px;animation-delay:1.25s}
@keyframes nxRocketFloat{0%,100%{transform:translateY(2px) rotate(-14deg)}50%{transform:translateY(-3px) rotate(-8deg)}}
@keyframes nxStarPass{0%{transform:translateY(-10px);opacity:0}25%{opacity:.95}85%{opacity:.7}100%{transform:translateY(16px);opacity:0}}
.mod-sim-sub{margin:3px 0 0;font-size:12px;color:#94a3b8}
.mod-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.mod-card{position:relative;display:flex;flex-direction:column;justify-content:space-between;gap:8px;padding:13px 13px 12px;border-radius:14px;background:linear-gradient(180deg,#1a1d27,#101219);border:1.2px solid rgba(212,175,55,.28);transition:transform .18s ease,border-color .18s ease,box-shadow .18s ease}
.mod-card:hover{transform:translateY(-2px);border-color:rgba(245,208,118,.7)}
.mod-card.is-on{border-color:#f3cf6d;background:linear-gradient(180deg,#252014,#12110e);box-shadow:0 0 22px rgba(245,188,52,.22),inset 0 1px 0 rgba(255,244,196,.24)}
.mod-card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:8px}
.mod-card-name{font-size:13px;font-weight:800;color:#f8fafc;line-height:1.28}
.mod-card-price{font-size:12px;font-weight:800;color:#fde68a;white-space:nowrap}
.mod-card-desc{font-size:11.2px;color:#9ca3af;line-height:1.35}
.mod-ctrl{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:4px;padding-top:8px;border-top:1px solid rgba(212,175,55,.16)}
.mod-step-wrap{display:inline-flex;align-items:center;gap:6px}
.mod-step-btn{width:26px;height:26px;border-radius:50%;border:1px solid rgba(212,175,55,.55);background:rgba(15,18,28,.9);color:#fde68a;font-weight:900;font-size:14px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;transition:all .15s}
.mod-step-btn:hover{background:rgba(212,175,55,.22);border-color:#fef08a}
.mod-step-val{min-width:22px;text-align:center;font-size:13px;font-weight:800;color:#fffbeb;font-variant-numeric:tabular-nums}
.mod-toggle-btn{padding:5px 12px;border-radius:999px;font-size:11px;font-weight:800;cursor:pointer;border:1px solid rgba(212,175,55,.5);background:rgba(15,18,28,.9);color:#e2e8f0;transition:all .16s}
.mod-toggle-btn.on{background:linear-gradient(180deg,#f6d365,#c8962e);color:#140f04;border-color:#fef08a}
.mod-sim-bar{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;margin-top:14px;padding:12px 14px;border-radius:12px;background:rgba(8,10,16,.88);border:1px solid rgba(212,175,55,.35)}
.mod-total-val{font-size:20px;font-weight:900;font-variant-numeric:tabular-nums;background:linear-gradient(180deg,#fff7d6,#e8c266,#b8872b);-webkit-background-clip:text;background-clip:text;color:transparent}
.mod-summary-txt{font-size:11.5px;color:#cbd5e1;margin-top:2px}
@media(max-width:980px){.mod-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:640px){.mod-grid{grid-template-columns:1fr}}

@keyframes planEnter{from{opacity:0;transform:translateY(10px) scale(.985)}to{opacity:1;transform:translateY(0) scale(1)}}
@keyframes crownFloat{0%,100%{transform:translateY(0) rotate(-1deg)}50%{transform:translateY(-5px) rotate(1.5deg)}}
@keyframes goldAuraPulse{0%,100%{box-shadow:inset 0 1px 0 rgba(255,244,196,.35),0 0 28px rgba(245,188,52,.24),0 18px 42px rgba(0,0,0,.55)}50%{box-shadow:inset 0 1px 0 rgba(255,244,196,.48),0 0 42px rgba(245,188,52,.42),0 18px 44px rgba(0,0,0,.58)}}
@keyframes emeraldAuraPulse{0%,100%{box-shadow:inset 0 1px 0 rgba(187,247,208,.24),0 0 26px rgba(74,222,128,.2),0 18px 42px rgba(0,0,0,.55)}50%{box-shadow:inset 0 1px 0 rgba(187,247,208,.38),0 0 40px rgba(74,222,128,.38),0 18px 44px rgba(0,0,0,.58)}}
@keyframes goldSheen{0%,60%{left:-120%}100%{left:140%}}
@keyframes pricePop{from{opacity:.55;transform:scale(.94)}to{opacity:1;transform:scale(1)}}
@media(max-width:1120px){.plans{grid-template-columns:repeat(2,minmax(0,1fr))!important;row-gap:46px}}
@media(max-width:640px){.plans{grid-template-columns:1fr!important;row-gap:46px}.plan-cols-2{grid-template-columns:1fr}}

.reconnect-toast{position:fixed;bottom:18px;right:18px;z-index:9999;background:var(--bg-elev);border:1.5px solid #38bdf8;color:var(--ink);padding:11px 16px;border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,.45);font-size:13px;font-weight:600;display:flex;align-items:center;gap:10px}
.security-strip{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin-top:22px;margin-bottom:10px}
.sec-badge{display:inline-flex;align-items:center;gap:6px;padding:5px 11px;border-radius:999px;font-size:11px;font-weight:600;background:var(--bg-elev);border:1px solid var(--edge);color:var(--muted)}
.sec-badge strong{color:var(--green)}
.brand-icon-silver{width:40px;height:40px;object-fit:contain;border-radius:12px;padding:3px;background:linear-gradient(145deg,#1e2026,#0e0f12);border:1.8px solid #cbd5e1;box-shadow:0 0 0 1px rgba(241,245,249,.28),0 0 12px rgba(203,213,225,.35)}
.home-plan-promo{position:relative;overflow:hidden;display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;padding:13px 18px;margin-bottom:14px;border-radius:14px;border:1px solid rgba(250,204,21,.45);background:linear-gradient(120deg,rgba(15,23,42,.95),rgba(30,41,59,.92) 55%,rgba(88,28,135,.55));box-shadow:0 8px 24px rgba(0,0,0,.22)}
[data-theme="daylight"] .home-plan-promo{background:linear-gradient(120deg,#1e293b,#312e81 65%,#581c87);color:#f8fafc}
.hpp-left{display:flex;flex-direction:column;gap:3px;min-width:240px;flex:1}
.hpp-pill{display:inline-flex;align-items:center;align-self:flex-start;gap:5px;padding:3px 9px;border-radius:999px;font-size:10px;font-weight:800;letter-spacing:.5px;text-transform:uppercase;background:rgba(250,204,21,.18);color:#fde047;border:1px solid rgba(250,204,21,.45)}
.hpp-headline{font-size:14px;font-weight:800;color:#f8fafc;line-height:1.35}
.hpp-headline strong{background:linear-gradient(90deg,#fde047,#38bdf8,#c084fc);-webkit-background-clip:text;background-clip:text;color:transparent}
.hpp-sub{font-size:12px;color:rgba(241,245,249,.82);line-height:1.38}
.hpp-cta{cursor:pointer;border:none;border-radius:10px;padding:10px 16px;font-size:12px;font-weight:800;color:#111827;background:linear-gradient(135deg,#fde047,#f59e0b);box-shadow:0 4px 16px rgba(245,158,11,.42);transition:transform .16s,box-shadow .16s;white-space:nowrap}
.hpp-cta:hover{transform:translateY(-1px) scale(1.02);box-shadow:0 8px 22px rgba(245,158,11,.62)}
.dcn-title-wrap{position:relative;display:inline-block}
.dcn-d-wrap{position:relative;display:inline-block}
.dcn-santa-hat{position:absolute;top:-13px;left:-6px;width:22px;height:18px;pointer-events:none;background:url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 36 28'%3E%3Cpath d='M4 22 C7 7, 20 2, 31 12 C25 14, 22 18, 22 22 Z' fill='%23dc2626' stroke='%23991b1b' stroke-width='1'/%3E%3Crect x='2' y='20' width='22' height='5.5' rx='2.7' fill='%23ffffff'/%3E%3Ccircle cx='31.5' cy='12.5' r='3.6' fill='%23ffffff'/%3E%3C/svg%3E") center/contain no-repeat;transform:scaleX(-1) rotate(-8deg);filter:drop-shadow(0 2px 3px rgba(0,0,0,.55));z-index:5}
.dcn-snow-canvas{position:absolute;left:-8px;top:-10px;width:210px;height:40px;pointer-events:none;z-index:4}
.hpp-ny-center{position:relative;display:inline-flex;align-items:center;justify-content:center;min-width:210px;height:56px;padding:0 14px;overflow:hidden;border-radius:12px}
.hpp-fw-canvas{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:1}
.hpp-ny-text{position:relative;z-index:2;display:flex;flex-direction:column;align-items:center;line-height:1.15;text-align:center}
.hpp-ny-top{font-size:11px;font-weight:800;letter-spacing:.05em;color:#fef08a;text-shadow:0 1px 6px rgba(0,0,0,.75)}
.hpp-ny-year{font-size:18px;font-weight:900;letter-spacing:.03em;background:linear-gradient(90deg,#fde047,#38bdf8,#f472b6);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 1px 6px rgba(0,0,0,.65))}

.field{width:100%;padding:9px 12px;border-radius:9px;border:1px solid var(--edge-hi);background:var(--bg-soft);color:var(--text);margin-bottom:10px}
.hidden{display:none!important}
footer{text-align:center;color:var(--muted);font-size:11px;margin-top:26px;padding-top:14px;border-top:1px solid var(--edge)}
.verified-badge{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border-radius:999px;font-size:12px;font-weight:700;background:rgba(37,99,235,.16);color:#60a5fa;border:1px solid rgba(59,130,246,.35);margin-bottom:10px}
.verified-badge.teacher{background:rgba(16,185,129,.16);color:#34d399;border-color:rgba(16,185,129,.35)}
.presence-dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:#6b7280}
.presence-dot.on{background:#10b981;box-shadow:0 0 6px rgba(16,185,129,.7)}
.member-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 11px;border:1px solid var(--edge);border-radius:10px;margin-top:7px;font-size:12px}
.modal-backdrop{position:fixed;inset:0;background:rgba(0,0,0,.62);display:flex;align-items:center;justify-content:center;z-index:99;padding:16px}
.modal-backdrop.hidden{display:none}
.modal-card{width:100%;max-width:480px;background:var(--card);border:1px solid var(--edge);border-radius:16px;padding:18px;box-shadow:0 24px 60px rgba(0,0,0,.45)}
.stars{display:flex;gap:6px;margin:8px 0 12px}
.star-btn{font-size:22px;background:transparent;border:1px solid var(--edge);border-radius:8px;padding:4px 10px;cursor:pointer;color:var(--muted)}
.star-btn.on{color:#f59e0b;border-color:#f59e0b;background:rgba(245,158,11,.12)}
.user-pill{display:inline-flex;align-items:center;gap:8px;padding:5px 11px 5px 6px;border-radius:999px;background:var(--card);border:1px solid var(--edge);font-size:12px;font-weight:600}
.user-avatar{width:24px;height:24px;border-radius:50%;background:linear-gradient(135deg,#0ea5e9,#2563eb);color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:800;letter-spacing:.3px}
.blue-check{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border-radius:50%;background:#1d9bf0;color:#fff;font-size:10px;font-weight:900;line-height:1}
.btn.connected{border-color:#10b981;color:#34d399;background:rgba(16,185,129,.12)}
.toggle-row{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:8px 0 10px}
.switch-btn{position:relative;width:52px;height:28px;border-radius:999px;border:1px solid var(--edge);background:#4b5563;cursor:pointer;transition:background .2s}
.switch-btn::after{content:'';position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:transform .2s}
.switch-btn.on{background:#10b981;border-color:#059669}
.switch-btn.on::after{transform:translateX(24px)}
.warn-banner{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border-radius:10px;background:rgba(245,158,11,.14);border:1px solid rgba(245,158,11,.55);color:#fbbf24;font-size:12px;line-height:1.45;margin:8px 0 10px}
.warn-banner.hidden{display:none}
[data-theme="daylight"] .warn-banner{color:#92400e;background:rgba(245,158,11,.16)}
.quota-box{margin-top:14px;padding:11px;border-radius:12px;border:1px solid var(--edge);background:var(--bg);font-size:11px}
.quota-bar{height:6px;border-radius:999px;background:var(--edge);overflow:hidden;margin:7px 0}
.quota-fill{height:100%;background:linear-gradient(90deg,#0ea5e9,#10b981);width:8%;transition:width .25s}
.ai-list{display:grid;gap:8px;margin-top:8px}
.ai-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 11px;border-radius:10px;border:1px solid var(--edge);background:var(--bg)}
.ai-row-left{display:flex;align-items:center;gap:10px;min-width:0}
.ai-ico{width:30px;height:30px;border-radius:8px;display:inline-flex;align-items:center;justify-content:center;font-weight:800;font-size:12px;color:#fff;flex-shrink:0}
.ai-ico.agy{background:linear-gradient(135deg,#2563eb,#7c3aed)}
.ai-ico.claude{background:#d97757}
.ai-ico.codex{background:#10a37f}
.ai-ico.vscode{background:#007acc}
.ai-ico.mcp{background:#374151}
.dev-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border-radius:10px;border:1px solid var(--edge);background:var(--bg);margin-top:8px}
.help-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-top:10px}
.help-card{padding:12px;border-radius:12px;border:1px solid var(--edge);background:var(--bg)}
.donate-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px}
.donate-card{padding:14px;border-radius:12px;border:1px solid var(--edge);background:var(--bg)}

@media(max-width:760px){
  .help-grid,.donate-grid{grid-template-columns:1fr}
  [data-layout="studio"] .shell{grid-template-columns:1fr}
  [data-layout="studio"] .sidebar{display:none}
  [data-layout="studio"] .topbar-nav{display:flex}
  .bento-grid,.tool-list,.plans,.kpis{grid-template-columns:1fr}
  .card.span2{grid-column:span 1}
  .clients{grid-template-columns:repeat(2,minmax(0,1fr))}
}
.side-title-btn{display:flex;align-items:center;justify-content:space-between;width:100%;background:transparent;border:0;text-align:left;cursor:pointer;padding:12px 10px 6px;font-size:10px;font-weight:700;letter-spacing:1.1px;text-transform:uppercase;color:var(--muted);border-radius:6px;transition:color .14s,background .14s}
.side-title-btn:hover{color:var(--accent);background:color-mix(in srgb,var(--accent) 10%,transparent)}
.plan.plan-current{border:2px solid #22c55e !important;box-shadow:0 0 0 3px rgba(34,197,94,.28),0 0 26px rgba(34,197,94,.38) !important;position:relative}
.plan.plan-current::before{content:'✓ SEU PLANO ATIVO';position:absolute;top:-11px;left:50%;transform:translateX(-50%);background:#16a34a;color:#fff;font-size:10px;font-weight:800;letter-spacing:.06em;padding:3px 12px;border-radius:999px;z-index:3;white-space:nowrap}
.plan-cta-pill.is-current{background:#16a34a !important;color:#fff !important;border-color:#22c55e !important;cursor:default}
.plan-ic-crown::before,.plan-ic-free::before{content:'';display:inline-block;vertical-align:-3px;width:18px;height:16px;margin-right:6px;background-repeat:no-repeat;background-position:center;background-size:contain}
.plan-ic-crown::before{background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 20'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%23fde68a'/%3E%3Cstop offset='.55' stop-color='%23d4af37'/%3E%3Cstop offset='1' stop-color='%23a16207'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M2 17 1 5l6 5 5-8 5 8 6-5-1 12z' fill='url(%23g)' stroke='%2392400e' stroke-width='.8' stroke-linejoin='round'/%3E%3Crect x='2' y='17.500' width='20' height='2.200' rx='1' fill='url(%23g)' stroke='%2392400e' stroke-width='.6'/%3E%3Ccircle cx='1' cy='5' r='1.400' fill='%23fff7d6'/%3E%3Ccircle cx='12' cy='2' r='1.400' fill='%23fff7d6'/%3E%3Ccircle cx='23' cy='5' r='1.400' fill='%23fff7d6'/%3E%3C/svg%3E")}
.plan-ic-free::before{background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 22'%3E%3Cpath d='M10 1 18 4v6c0 5.500-3.500 9.500-8 11-4.500-1.500-8-5.500-8-11V4z' fill='%231e3a8a' stroke='%2338bdf8' stroke-width='1.200'/%3E%3Cpath d='m6 11 3 3 5-6' fill='none' stroke='%2334d399' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E")}
</style>
</head>
<body>
<header>
  <div class="brand">
    <img src="nexus.png" alt="Desktop Control Nexus" class="brand-icon-silver">
    <div>
      <h1><span class="dcn-title-wrap"><span class="dcn-d-wrap"><span id="dcnSantaHat" class="dcn-santa-hat hidden" aria-hidden="true"></span>D</span>esktop Control Nexus<canvas id="dcnSnowCanvas" class="dcn-snow-canvas hidden" width="210" height="40" aria-hidden="true"></canvas></span> <span id="brandPlanBadge" class="badge pro" style="margin-left:8px;vertical-align:middle;font-size:11px;font-weight:800">Verificando…</span></h1>
      <small>Nexus IA by BeFree · v__VERSION__ · Desenvolvido por Isaías Mariano</small>
    </div>
  </div>
  <div class="controls">
    <button id="btnTopDonate" class="btn" data-jump="donate" title="Apoiar financeiramente o projeto">♥ Apoiar</button>
    <button id="btnOpenFeedback" class="btn" title="Avaliar aplicativo e enviar comentários">★ Avaliar</button>
    <button id="statusChip" type="button" class="user-pill" title="Status real da sessão (clique para gerenciar Conta &amp; Login)" style="cursor:pointer">
      <span class="presence-dot on" id="topOnlineDot" style="margin-right:2px"></span>
      <span id="planLabelChip">Verificando…</span>
      <span id="verifiedTick" class="blue-check" title="Conta / licença verificada">✓</span>
    </button>
  </div>
</header>

<div class="wrap">
  <section id="homePlanPromoBanner" class="home-plan-promo" role="region" aria-label="Oferta de Lançamento e Planos Desktop Control Nexus">
    <div class="hpp-left">
      <span id="hppPill" class="hpp-pill">⚡ OFERTA DE LANÇAMENTO · 7 DIAS PRO AUTOMÁTICOS NO CADASTRO</span>
      <div id="hppHeadline" class="hpp-headline">Turbine sua IA no Windows com <strong>ESSENCIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> ou <strong>EMPRESAS</strong></div>
      <div id="hppSub" class="hpp-sub">39 ferramentas nativas, Modo Turbo UI Booster, cliques e preenchimento inteligente + <strong>atualizações automáticas seguras</strong>.</div>
    </div>
    <div id="hppNewYearCenter" class="hpp-ny-center hidden" aria-live="polite">
      <canvas id="hppFireworksCanvas" class="hpp-fw-canvas" width="220" height="58" aria-hidden="true"></canvas>
      <div class="hpp-ny-text">
        <span class="hpp-ny-top">✨ Feliz Ano Novo!</span>
        <strong id="hppNewYearYear" class="hpp-ny-year">Feliz 2027</strong>
      </div>
    </div>
    <div>
      <button id="btnHomeOpenPlans" type="button" class="hpp-cta" data-jump="plans">👑 Ver Planos →</button>
    </div>
  </section>

  <div class="cmd-bar">
    <span>⌘</span>
    <input id="cmdSearch" placeholder="Filtrar ferramentas MCP ou ações rápidas (ex: edit_block, process, search, report)...">
  </div>

  <div class="topbar-nav">
    <button class="nav-btn active" data-view="overview">Painel</button>
    <button class="nav-btn" data-view="tools">39 Ferramentas</button>
    <button class="nav-btn hidden" id="navEduTop" data-view="education">Educação &amp; Equipe</button>
    <button class="nav-btn" data-view="updates">Novidades</button>
    <button class="nav-btn" data-view="help">Ajuda</button>
    <button class="nav-btn" data-view="plans">Planos</button>
    <button class="nav-btn" data-view="settings">⚙️ Configurações</button>
  </div>

  <div class="shell">
    <aside class="sidebar">
      <div class="side-title" id="stLocal">Controle Local</div>
      <button class="nav-btn active" data-view="overview">Painel &amp; Dispositivos</button>
      <button class="nav-btn" data-view="tools">Catálogo (39 Ferramentas)</button>
      <button class="nav-btn hidden" id="navEduSide" data-view="education">Educação &amp; Turmas</button>
      <button class="nav-btn" data-view="updates">Novidades &amp; Atalhos</button>
      <button type="button" id="btnToggleSupportGroup" class="side-title-btn" aria-expanded="true" title="Expandir ou recolher Suporte &amp; Planos"><span id="stSupport">Suporte &amp; Planos</span><span id="supportGroupArrow" style="opacity:.75">▾</span></button>
      <div id="supportSubmenu" style="display:flex;flex-direction:column;gap:4px">
        <button class="nav-btn" data-view="help">Central de Ajuda</button>
        <button class="nav-btn" data-view="support">Relatar Erro / Suporte</button>
        <button class="nav-btn" data-view="plans">Planos Free / Pro / Ultra</button>
      </div>
      <div class="side-title" id="stPrefs">Preferências</div>
      <button class="nav-btn" data-view="settings">⚙️ Configurações</button>
      <div class="quota-box">
        <div style="display:flex;justify-content:space-between;font-weight:700">
          <span id="lblMonthlyUsage">Uso mensal</span>
          <span id="quotaPct">—</span>
        </div>
        <div class="quota-bar"><div id="quotaFill" class="quota-fill"></div></div>
        <div id="quotaSub" style="color:var(--muted)">Carregando cota…</div>
        <button id="btnQuotaUpgrade" class="btn primary" data-jump="plans" style="width:100%;margin-top:8px;padding:6px 8px;font-size:11px">Ver planos &amp; upgrade</button>
      </div>
    </aside>

    <main>
      <section class="hero">
        <div>
          <div class="hero-kicker">Privacidade Local | Windows Nativo | MCP | Controle Preciso de Suas IAs</div>
          <h2>Controle preciso para suas IAs, no seu ritmo.</h2>
          <p>39 ferramentas MCP nativas (Tela, Mouse, Teclado, Janelas, Apps, Edição SHA-256 e PowerShell UTF-8), acesso simples com plano Free automático e atualizações automáticas verificadas.</p>
        </div>
        <img class="hero-logo" src="nexus.png" alt="Logo Nexus" style="border-radius:18px;padding:4px;background:linear-gradient(145deg,#1e2026,#0e0f12);border:2px solid #cbd5e1;box-shadow:0 0 16px rgba(203,213,225,.32)">
      </section>

      <div class="kpis">
        <div class="kpi"><span>Edição Ativa</span><strong id="kEdition">—</strong><small id="kTelemetry">Privacidade local</small></div>
        <div class="kpi"><span>Ferramentas MCP</span><strong id="kTools">—</strong><small id="kScopes">Escopos ativos</small></div>
        <div class="kpi"><span>Pastas Autorizadas</span><strong id="kRoots">0</strong><small id="kPersist">Permissão local</small></div>
        <div class="kpi"><span>Auto-Update</span><strong id="kUpdate">Ativo</strong><small id="kUpdateSub">SHA-256 verificado</small></div>
      </div>

      <!-- VIEW: OVERVIEW -->
      <section id="view-overview" class="view">
        <div class="bento-grid">
          <div class="card">
            <h3>Pastas Permitidas &amp; Proteção do Windows</h3>
            <p class="sub" id="ovFolderSub">Escolha exatamente quais pastas (ou um disco como <code>D:\</code>) a IA pode acessar — em modo <strong>Somente Leitura</strong> ou <strong>Leitura &amp; Edição</strong>, com proteção automática contra disco <code>C:\</code> inteiro e segredos (<code>.env</code>, chaves).</p>
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <select id="folderPermMode" class="sel" aria-label="Modo de permissão da pasta">
                <option value="read_write">Leitura &amp; Edição (Completo)</option>
                <option value="read_only">Somente Leitura (Seguro)</option>
              </select>
              <button id="btnChooseFolder" class="btn primary">Escolher pastas permitidas</button>
              <button id="btnRevoke" class="btn danger">Revogar acesso</button>
            </div>
            <div id="rootsNote" class="note">Verificando autorização local…</div>
          </div>

          <div class="card" id="studentClassroomModeCard">
            <h3 style="display:flex;align-items:center;justify-content:space-between;gap:8px">
              <span>🎓 Modo Turma / Equipe (Aluno &amp; Colaborador)</span>
              <button id="btnToggleClassroomMode" type="button" class="btn" style="padding:4px 12px;font-size:12px">Modo Turma: OFF</button>
            </h3>
            <p class="sub">Recebeu um código de turma do professor ou da equipe? Cole aqui para vincular. Com <strong>Modo Turma ON</strong>, a IA respeita a pasta e os limites de segurança da turma (bloqueando comandos destrutivos/envios indevidos). Coloque em <strong>OFF</strong> para voltar ao uso pessoal no seu PC.</p>
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <input id="joinClsCode" class="field" placeholder="Código da turma (ex: NX-TURMA-ABC123)" style="margin:0;flex:1;min-width:190px;text-transform:uppercase" />
              <input id="joinClsHandle" class="field" placeholder="Seu nome ou e-mail" style="margin:0;flex:1;min-width:160px" />
              <button id="btnJoinClsCode" type="button" class="btn primary">Vincular Turma</button>
            </div>
            <div id="studentClsNote" class="note">Modo pessoal ativo. Cole um código de convite acima para participar de uma turma.</div>
            <div id="studentClsAnns" class="note hidden" style="margin-top:8px"></div>
          </div>

          <div class="card">
            <h3>Onde você utiliza (IAs &amp; Clientes MCP)</h3>
            <p class="sub">Qualquer cliente MCP pode usar o mesmo conector local <code>desktop-control-nexus</code> — clique para conectar ou copie o JSON MCP.</p>
            <div class="ai-list">
              <div class="ai-row">
                <div class="ai-row-left"><span class="ai-ico agy">AG</span><div><strong>Antigravity</strong><div style="font-size:11px;color:var(--muted)">Conector MCP nativo no Windows</div></div></div>
                <button class="btn" data-client="agy">Conectar</button>
              </div>
              <div class="ai-row">
                <div class="ai-row-left"><span class="ai-ico claude">CL</span><div><strong>Claude Desktop</strong><div style="font-size:11px;color:var(--muted)">Use o pacote <code>.mcpb</code> ou copie o JSON</div></div></div>
                <button class="btn" id="btnCopyMcpJson2" type="button">Copiar JSON</button>
              </div>
              <div class="ai-row">
                <div class="ai-row-left"><span class="ai-ico codex">CX</span><div><strong>ChatGPT / Codex &amp; Copilot</strong><div style="font-size:11px;color:var(--muted)">Registro automático via CLI local</div></div></div>
                <div style="display:flex;gap:6px"><button class="btn" data-client="codex">Codex</button><button class="btn" data-client="copilot">Copilot</button></div>
              </div>
              <div class="ai-row">
                <div class="ai-row-left"><span class="ai-ico vscode">VS</span><div><strong>VS Code · Cursor · Windsurf · Outros</strong><div style="font-size:11px;color:var(--muted)">Qualquer cliente MCP via stdio</div></div></div>
                <div style="display:flex;gap:6px"><button class="btn" data-client="code">VS Code</button><button id="btnCopyMcpJson" class="btn" type="button">JSON MCP</button></div>
              </div>
            </div>
            <div id="clientNote" class="note">Pronto para conectar em qualquer assistente de IA compatível com MCP.</div>
          </div>

          <div class="card">
            <h3 style="font-size:16.5px;letter-spacing:.15px">💻 Computadores &amp; Controle Remoto</h3>
            <p class="sub">Controle outro computador, ou deixe alguém controlar este, com código de uso único, aceite na tela, permissões e tempo limite.</p>
            <div class="dev-row" style="padding:12px 14px;border-width:1.5px">
              <div>
                <div style="font-size:15.5px;font-weight:800;display:flex;align-items:center;gap:6px"><span class="presence-dot on"></span><strong id="devHostname" style="font-size:16px">Este Computador</strong> <span class="badge free" style="margin-left:4px;font-size:11.5px">Principal</span></div>
                <div id="devOs" style="font-size:12.5px;color:var(--muted);margin-top:3px">Windows · Conector MCP Local</div>
              </div>
              <span id="devOnlinePill" class="verified-badge teacher" style="margin:0;font-size:12.5px;padding:6px 14px">● Online</span>
            </div>
            <div id="meshDeviceList" style="margin-top:8px"></div>
            <div class="row" style="margin-top:10px;gap:8px;flex-wrap:wrap">
              <button id="btnOpenPairWizard" class="btn primary" type="button">🖥 Controlar outro PC / Permitir controle</button>
              <button id="btnToggleLiveRemote" class="btn" type="button" style="border-color:rgba(52,211,153,.55);color:#6ee7b7">📺 Acesso Visual Ao Vivo (Tela &amp; Mouse)</button>
            </div>
            <div id="liveRemoteViewerBox" class="note hidden" style="margin-top:10px;padding:12px;border:1px solid rgba(52,211,153,.45);border-radius:12px;background:rgba(15,23,42,.82)">
              <div class="row" style="justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
                <strong>📺 Tela ao vivo deste computador</strong>
                <div class="row" style="gap:6px;flex-wrap:wrap">
                  <select id="liveRemoteWin" class="sel" aria-label="O que transmitir" title="Tela inteira ou só uma janela (a janela é recortada da tela; se outra janela passar na frente, ela aparece)"><option value="0">🖥 Tela inteira</option></select>
                  <button id="btnLiveWinRefresh" class="btn" type="button" title="Atualizar lista de janelas">↻</button>
                  <select id="liveRemoteFps" class="sel" aria-label="Taxa de atualização">
                    <option value="1000">1 FPS (Econômico)</option>
                    <option value="500" selected>2 FPS (Fluido)</option>
                    <option value="280">3.5 FPS (Rápido)</option>
                  </select>
                  <button id="btnStartLiveStream" class="btn primary" type="button">▶ Iniciar Tela</button>
                  <button id="btnStopLiveStream" class="btn danger" type="button">🛑 Parar Controle</button>
                  <button id="btnLiveShot" class="btn" type="button" title="Salvar a imagem atual como PNG">📸 Salvar print</button>
                  <button id="btnLiveRec" class="btn" type="button" title="Gravar a transmissão em vídeo (WebM)">⏺ Gravar</button>
                  <button id="btnLiveClear" class="btn" type="button" title="Apagar a imagem exibida">🧹 Limpar</button>
                  <button id="btnLiveClose" class="btn" type="button" title="Fechar o painel">✕ Fechar</button>
                </div>
              </div>
              <div class="row" style="gap:10px;flex-wrap:wrap;margin-bottom:8px;align-items:center">
                <label style="display:inline-flex;align-items:center;gap:6px;font-size:12px;cursor:pointer">
                  <input id="chkLiveMouseControl" type="checkbox">
                  <span><strong>🖱 Clique na tela envia clique real</strong></span>
                </label>
                <button id="btnLiveClipboardGet" class="btn" type="button" style="font-size:11.5px;padding:4px 9px">📋 Ler Clipboard</button>
                <button id="btnLiveClipboardSet" class="btn" type="button" style="font-size:11.5px;padding:4px 9px">📤 Enviar p/ Clipboard</button>
                <button id="btnLiveAltTab" class="btn" type="button" style="font-size:11.5px;padding:4px 9px">⇄ Alt+Tab</button>
              </div>
              <div class="row" style="gap:6px;margin-bottom:8px;flex-wrap:wrap">
                <input id="liveRemoteTextInput" class="field" placeholder="Digite texto ou comando para enviar ao teclado / clipboard..." style="margin:0;flex:1;min-width:200px">
                <button id="btnLiveSendText" class="btn" type="button">⌨ Digitar</button>
                <button id="btnLiveSendEnter" class="btn" type="button">↵ Enter</button>
              </div>
              <div id="liveRemoteStatus" style="font-size:11.5px;color:var(--muted);margin-bottom:6px">Pronto. Clique em <strong>▶ Iniciar Tela</strong> para visualizar a área de trabalho em tempo real.</div>
              <div style="text-align:center;background:#020617;border-radius:10px;padding:4px;border:1px solid rgba(255,255,255,.08)">
                <img id="liveRemoteImg" alt="Tela Remota Ao Vivo" style="max-width:100%;max-height:420px;border-radius:8px;display:none;cursor:crosshair;margin:0 auto">
              </div>
              <div class="note" style="margin-top:8px;font-size:11.5px;line-height:1.5">
                <strong>ℹ Como usar:</strong> esta área mostra a tela <strong>deste computador</strong> (onde o Desktop Control Nexus está aberto), atualizada na taxa escolhida (1, 2 ou 3.5 quadros/s — quanto maior, mais fluido e mais pesado).
                <strong>▶ Iniciar Tela</strong> começa a transmissão; <strong>🛑 Parar Controle</strong> encerra.
                Com <strong>🖱 Clique na tela envia clique real</strong> marcado, clicar na imagem move o mouse e clica de verdade no PC.
                <strong>⌨ Digitar</strong> escreve o texto do campo no teclado do PC; <strong>↵ Enter</strong> pressiona Enter; <strong>⇄ Alt+Tab</strong> troca de janela;
                <strong>📋 Ler / 📤 Enviar Clipboard</strong> copia texto entre o campo e a área de transferência do PC.
                Para controlar <em>outro</em> PC, use o botão <em>🖥 Controlar outro PC / Permitir controle</em>.
              </div>
            </div>
__REMOTE_HTML__
          </div>

          <div class="card">
            <div class="toggle-row" style="margin-top:0">
              <h3 style="margin:0">Atualização Automática Segura</h3>
              <span id="autoSwitchLabel" class="verified-badge teacher" style="margin:0">● Ativo (Automático)</span>
            </div>
            <p class="sub" id="updateDateLine">Última atualização: verificando…</p>
            <div class="row">
              <button id="btnCheckUpdate" class="btn">Verificar agora</button>
              <button id="btnInstallUpdate" class="btn primary hidden">⬇ Instalar atualização agora</button>
            </div>
            <div id="updateNote" class="note">Proteção contínua com verificação SHA-256 em 2 camadas.</div>
          </div>

          <div class="card">
            <h3>Qualidade &amp; Relato Rápido</h3>
            <p class="sub">Encontrou qualquer erro ou sugestão? O diagnóstico remove caminhos pessoais e segredos e cai direto na fila de correção do Nexus.</p>
            <div class="row">
              <button class="btn primary" data-jump="support">Relatar erro / melhoria</button>
              <button class="btn" data-jump="tools">Ver todas as ferramentas</button>
            </div>
            <div id="auditNote" class="note">Auditoria local rotativa (máx 5 MiB × 3) · Privacidade local.</div>
          </div>
        </div>
      </section>

      <!-- VIEW: TOOLS -->
      <section id="view-tools" class="view hidden">
        <div class="card">
          <h3>Catálogo Completo de Ferramentas MCP (38)</h3>
          <p class="sub">17 ferramentas disponíveis desde o plano Free (leitura, busca regex ripgrep, telemetria em tempo real, diagnóstico + <strong>Booster de Preenchimento Ultrarrápido liberado por 7 dias no teste grátis</strong>) + 22 ferramentas Pro/Owner (edição cirúrgica SHA-256, tela ao vivo, clipboard, mouse/teclado, UIA Turbo, janelas, apps e processos).</p>
          <input id="toolFilter" class="field" placeholder="Buscar ferramenta por nome ou descrição...">
          <div id="toolList" class="tool-list"></div>
        </div>
      </section>

      <!-- VIEW: EDUCATION -->
      <section id="view-education" class="view hidden">
        <div class="bento-grid">
          <div class="card">
            <h3>Programa Nexus Education (Global · BR, US, ES, FR)</h3>
            <p class="sub" id="eduSub">Identificação automática pelo e-mail institucional (modelo Canva / JetBrains Swot). <strong>Universidades Federais e IFs</strong>: acesso institucional grátis (Empresas Prime). <strong>Professores de Escolas Públicas</strong>: <strong>50% OFF</strong>. <strong>Estudantes &amp; Docentes</strong>: Pro 100% Grátis + 30% OFF no Ultra.</p>
            <div id="eduBadgeWrap"></div>
            <input id="eduEmail" class="field" maxlength="180" placeholder="Seu e-mail institucional (ex: nome@ufrj.br, prof@educacao.sp.gov.br, @ac-paris.fr, @educa.madrid.org, @mit.edu)">
            <div class="row">
              <button id="btnEduVerify" class="btn primary">Verificar e-mail institucional</button>
            </div>
            <div id="eduNote" class="note">Validação automática por domínio institucional real (SHA-256 local, privacidade local). E-mails comuns (Gmail/Outlook) são bloqueados para evitar fraudes.</div>
          </div>

          <div class="card" id="teacherPanelCard">
            <h3>Painel do Professor / Equipe · Turmas, Convites por E-mail &amp; Segurança</h3>
            <p class="sub" id="clsSub">O limite de convites é ajustado automaticamente pelo seu plano ativo (<strong id="clsPlanLimitBadge">até 30 alunos</strong>). Defina a pasta, o modo de segurança (Somente Leitura ou Leitura + Edição com bloqueio anti-destrutivo) e adicione os e-mails dos alunos abaixo.</p>
            <input id="clsId" class="field" maxlength="48" placeholder="Código da turma (ex: turma_algoritmos_2026)">
            <input id="clsName" class="field" maxlength="80" placeholder="Nome da equipe / turma (ex: Algoritmos I — UFRJ)">
            <input id="clsFolder" class="field" maxlength="260" placeholder="Pasta compartilhada da turma (ex: D:\Turmas\Algoritmos)">
            <div class="row" style="gap:8px;margin-bottom:8px;flex-wrap:wrap">
              <select id="clsPolicyMode" class="sel" aria-label="Política de segurança da turma">
                <option value="read_only">🛡️ Somente Leitura (Seguro · Zero escrita)</option>
                <option value="read_write">🛡️ Leitura &amp; Edição na pasta (Bloqueia comandos destrutivos/vírus)</option>
              </select>
              <span id="clsEmailCounter" class="badge pro" style="padding:6px 10px">0 / 30 e-mails do plano</span>
            </div>
            <textarea id="clsInviteEmails" class="field" rows="3" placeholder="E-mails dos alunos/membros para convidar (um por linha ou separados por vírgula) — bloqueio automático acima do limite do plano..."></textarea>
            <div class="row">
              <button id="btnClsSave" class="btn primary">Salvar turma, gerar convite &amp; preparar e-mails</button>
              <button id="btnClsRefresh" class="btn">Atualizar presença</button>
              <button id="btnClsRevokeAll" class="btn danger">Revogar turma</button>
            </div>
            <div id="clsNote" class="note">Disponível após verificação automática de e-mail institucional ou plano Empresas/Owner.</div>
            <div id="clsEmailDispatchBox" class="note hidden" style="margin-top:8px"></div>
            <div id="clsMembers"></div>
            <div style="margin-top:12px">
              <input id="clsAnnMsg" class="field" maxlength="280" placeholder="Aviso curto para a turma (máx. 280 caracteres)...">
              <button id="btnClsAnn" class="btn">Publicar aviso na turma</button>
              <div id="clsAnnList" class="note" style="margin-top:8px">Nenhum aviso publicado ainda.</div>
            </div>
          </div>
        </div>
      </section>

      <!-- VIEW: UPDATES -->
      <section id="view-updates" class="view hidden">
        <div class="card">
          <h3>Novidades, Atalhos &amp; Recuperação</h3>
          <p class="sub" id="updViewSub">Atualização automática segura sempre ativa · Verificação SHA-256 em 2 camadas · Rollback limitado à última versão anterior verificada (máx. 1 versão).</p>
          <div class="row" style="margin-bottom:12px;flex-wrap:wrap;gap:8px">
            <button id="btnCreateShortcuts" class="btn primary" type="button">Criar atalhos (Área de Trabalho + Menu Iniciar)</button>
            <button id="btnRollback" class="btn danger" type="button">Restaurar versão anterior (janela de 7 dias)</button>
          </div>
          <div id="rollbackReasonBox" class="note hidden" style="margin-bottom:10px;border:1px solid rgba(248,113,113,.45);border-radius:10px;padding:12px">
            <strong>Motivo obrigatório para restaurar versão (janela máxima de 7 dias)</strong>
            <p class="sub" style="margin:4px 0 8px">Descreva o problema encontrado (mín. 10 caracteres). A versão anterior ficará fixada por até <strong>7 dias</strong> para não interromper seu trabalho e depois atualizará automaticamente com a correção.</p>
            <textarea id="rollbackReasonInput" class="field" rows="2" maxlength="500" placeholder="Ex.: Conflito específico ao abrir planilha local na versão atual..."></textarea>
            <div class="row" style="gap:8px">
              <button id="btnConfirmRollbackReason" class="btn danger" type="button">Confirmar Restauração (7 dias)</button>
              <button id="btnCancelRollbackReason" class="btn" type="button">Manter versão atual</button>
            </div>
          </div>
          <div id="shortcutNote" class="note" style="margin-bottom:10px">Para sair desta tela sem interromper suas IAs, basta fechar a aba do navegador — o serviço local na porta 47820 permanece protegido em segundo plano.</div>
          <div id="whatsNewBox" class="note">Nenhuma atualização pendente. Quando uma nova versão for aplicada, o resumo das melhorias aparecerá aqui.</div>
        </div>
      </section>

      <!-- VIEW: HELP -->
      <section id="view-help" class="view hidden">
        <div class="card">
          <h3>Central de Ajuda — Desktop Control Nexus</h3>
          <p class="sub">Guia rápido sobre visão geral, conexões com IAs, dispositivos, segurança, planos e programa educacional.</p>
          <div class="help-grid">
            <div class="help-card">
              <strong>1. Começando &amp; Visão Geral</strong>
              <p class="sub">O Desktop Control Nexus conecta suas IAs ao seu computador Windows com <strong>privacidade local</strong>, edição cirúrgica SHA-256 e proteção contra danos ao sistema (bloqueando disco C:\ inteiro e arquivos secretos).</p>
            </div>
            <div class="help-card">
              <strong>2. Como Conectar em cada IA &amp; Outro PC</strong>
              <p class="sub">Para IAs neste PC, clique direto nos botões do Painel Principal (<strong>Antigravity, Codex, Copilot, VS Code</strong>). Para <strong>conectar e encadear outro computador</strong>, clique em <em>+ Conectar / Encadear Outro PC</em> no card <strong>Dispositivos Conectados</strong> — basta gerar o código de 5 min ou baixar o conector 1-clique, sem usar terminal.</p>
            </div>
            <div class="help-card">
              <strong>3. Dispositivos &amp; Atualizações</strong>
              <p class="sub">Mantenha o switch de <strong>Atualização Automática</strong> ligado (verde) para receber melhorias verificadas por SHA-256 em 2 camadas. Crie atalhos no Menu Iniciar e Área de Trabalho na aba <em>Novidades &amp; Atalhos</em>.</p>
            </div>
            <div class="help-card">
              <strong>4. Conta, Planos &amp; Educação</strong>
              <p class="sub">Plano <strong>Free</strong> permanente (até 15.000 ações da IA/mês + <strong>7 dias grátis do Pro</strong> para testar tudo). Estudantes e professores de universidades públicas ganham <strong>Pro 100% Grátis</strong> + <strong>30% OFF no Ultra</strong>, e professores podem criar turmas de até 30 alunos.</p>
            </div>
          </div>
          <div class="row" style="margin-top:12px">
            <button class="btn primary" data-jump="support">Contatar suporte / relatar erro</button>
            <button class="btn" data-jump="plans">Ver planos e limites</button>
          </div>
        </div>
      </section>

      <!-- VIEW: DONATE / SUPPORT PROJECT -->
      <section id="view-donate" class="view hidden">
        <div class="card">
          <h3>♥ Apoiar o Projeto Nexus IA by BeFree</h3>
          <p class="sub">Seu apoio financeiro voluntário ajuda a manter o <strong>Desktop Control Nexus</strong> com privacidade local, atualizações contínuas e <strong>Plano Pro 100% gratuito para estudantes e professores de universidades públicas</strong>.</p>

          <div class="donate-grid" style="grid-template-columns:1.35fr .65fr">
            <div class="donate-card">
              <strong>💳 Apoio Financeiro (Escolha a modalidade e o valor)</strong>
              <p class="sub" style="margin:4px 0 8px">Selecione se deseja fazer um apoio único no Pix ou um apoio fixo mensal:</p>
              <div class="row" style="gap:8px;margin-bottom:10px">
                <button type="button" class="btn primary" data-donate-mode="pix_unico" id="btnDonPix">⚡ Apoio Único (Pix)</button>
                <button type="button" class="btn" data-donate-mode="mensal_fixo" id="btnDonMensal">🔁 Apoio Fixo Mensal</button>
              </div>
              <div class="row" style="gap:6px;flex-wrap:wrap;margin-bottom:10px">
                <button type="button" class="btn" data-donate-amt="10">R$ 10</button>
                <button type="button" class="btn primary" data-donate-amt="20">R$ 20</button>
                <button type="button" class="btn" data-donate-amt="30">R$ 30</button>
                <button type="button" class="btn" data-donate-amt="50">R$ 50</button>
                <button type="button" class="btn" data-donate-amt="100">R$ 100</button>
              </div>
              <div class="row" style="gap:8px;align-items:center;margin-bottom:10px">
                <input id="donCustomAmt" class="field" type="number" min="5" step="1" placeholder="Outro valor livre (ex.: 15, 75, 200)" style="margin:0;flex:1" />
                <button type="button" class="btn primary" id="btnDonContinue">Continuar Apoio →</button>
              </div>
              <div id="donCheckoutBox" class="note" style="display:none;padding:12px;border:1px solid rgba(56,189,248,.45);border-radius:10px"></div>
            </div>

            <div class="donate-card">
              <strong>🤝 Colaboração Técnica (Não Financeira · GitHub)</strong>
              <p class="sub">Quer ajudar tecnicamente sem doar dinheiro? Dê uma estrela ⭐, relate melhorias ou envie sugestões no repositório oficial.</p>
              <div class="note" style="margin:8px 0">Segurança: ninguém consegue alterar o código do projeto sem revisão e aprovação expressa do criador (Isaías Mariano).</div>
              <div class="row" style="margin-top:8px">
                <a class="btn" href="https://github.com/isaiasmariano148-eng/DesktopControlNexus" target="_blank" rel="noopener" style="text-decoration:none">Abrir repositório GitHub →</a>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- VIEW: SUPPORT -->
      <section id="view-support" class="view hidden">
        <div class="card">
          <h3>Relatar Erro ou Sugestão (Direto para Triagem Nexus)</h3>
          <p class="sub">Caminhos pessoais (<code>C:\Users\...</code>), e-mails e chaves são mascarados automaticamente antes de gerar o diagnóstico.</p>
          <select id="repCat" class="field">
            <option value="bug">Bug / Comportamento inesperado</option>
            <option value="crash">Travamento / Crash</option>
            <option value="update_failure">Falha de atualização</option>
            <option value="security">Segurança</option>
            <option value="ux_feedback">Sugestão de layout / melhoria</option>
          </select>
          <input id="repTitle" class="field" maxlength="140" placeholder="Título curto do problema ou sugestão (mín. 4 caracteres)">
          <textarea id="repDesc" class="field" rows="4" maxlength="1500" placeholder="Descreva o que aconteceu (mín. 8 caracteres)..."></textarea>
          <textarea id="repSteps" class="field" rows="2" maxlength="800" placeholder="Passos para reproduzir (opcional)"></textarea>
          <div class="row">
            <button id="btnSendReport" class="btn primary">Gerar diagnóstico sanitizado &amp; abrir envio</button>
          </div>
          <div id="repNote" class="note">Nenhum relato enviado nesta sessão.</div>
        </div>
      </section>

      <!-- VIEW: PLANS -->
      <section id="view-plans" class="view hidden">
        <div class="card plans-lux-shell">
          <div class="plans-lux-head">
            <div class="plans-lux-brand">
              <img src="nexus.png" alt="Desktop Control Nexus">
              <span>Desktop Control Nexus</span>
            </div>
            <h3>Planos — Preço Justo para Adoção em Massa</h3>
            <p class="sub" id="plansSub">Ao criar sua conta, o plano <strong>Free</strong> já inicia automaticamente com <strong>7 dias do Pro (30.000 ações)</strong> e depois segue gratuito permanente. Todas as cotas mostram o limite de <strong>ações executadas pela IA por mês</strong>, sem custos ocultos.</p>
          </div>
          <div class="plan-toolbar">
            <div class="pill-group" role="group" aria-label="Categoria de planos">
              <button class="pill-btn active" id="btnTabPersonal" data-plan-tab="personal">👤 Pessoal (4 Planos)</button>
              <button class="pill-btn" id="btnTabBusiness" data-plan-tab="business">🏢 Empresas (4 Planos)</button>
              <button class="pill-btn" id="btnTabEdu" data-plan-tab="education">🎓 Educação &amp; Universidades</button>
            </div>
            <div class="pill-group" role="group" aria-label="Ciclo de cobrança">
              <button class="pill-btn active" id="btnCycleMonth" data-plan-cycle="month">Mensal</button>
              <button class="pill-btn" id="btnCycleYear" data-plan-cycle="year">Anual (até 33% OFF)</button>
            </div>
          </div>
          <div id="planCards" class="plans"></div>
          <div id="planCompareBox" class="plan-compare-wrap"></div>
          <div id="modularAddonsBox" class="mod-sim-box">
            <div class="mod-sim-head">
              <div>
                <h4 class="mod-sim-title"><span class="nx-rocket-stage" aria-hidden="true"><span class="nx-rstar s1">✦</span><span class="nx-rstar s2">✧</span><span class="nx-rstar s3">✦</span><span class="nx-rocket-ic">🚀</span></span> Dar um up no seu plano · Complementos + Booster</h4>
                <p class="mod-sim-sub">Verifique a disponibilidade conforme o plano · acompanha o ciclo e a data de vencimento do seu plano*.</p>
              </div>
              <button type="button" id="btnResetAddons" class="mod-toggle-btn">Limpar seleção</button>
            </div>
            <div id="modAddonsGrid" class="mod-grid"></div>
            <div class="mod-sim-bar">
              <div>
                <div id="modTotalVal" class="mod-total-val">R$ 0,00 / mês</div>
                <div id="modSummaryTxt" class="mod-summary-txt">Selecione um ou mais complementos acima para simular o valor exato.</div>
              </div>
              <div style="min-width:220px">
                <button type="button" id="btnCheckoutAddons" class="plan-cta-pill is-gold">⚡ Contratar Complementos →</button>
              </div>
            </div>
          </div>
          <div class="note" id="cancelSubBox" style="margin-top:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
            <span><strong>Gestão de Assinatura &amp; Cancelamento Transparente:</strong> ao cancelar, seu plano pago continua <strong>100% ativo até o fim do período já pago</strong> e depois retorna ao Free sem nenhuma nova cobrança.</span>
            <button type="button" id="btnCancelPaidPlan" class="btn">Cancelar renovação ao fim do período</button>
          </div>
          <div class="note" id="activateLicBox" style="margin-top:12px">
            <strong>🔑 Ativar licença paga:</strong> após o pagamento você recebe um código de licença (começa com <code>NXL1.</code>). Cole abaixo e clique em Ativar, com internet. O primeiro computador vira o <strong>principal</strong>; para usar em outro, é preciso um número que só aparece no principal.
            <div class="row" style="gap:8px;margin-top:8px;flex-wrap:wrap">
              <input id="licenseCodeInput" class="inp" type="text" autocomplete="off" spellcheck="false" placeholder="NXL1.…" style="flex:1;min-width:260px">
              <input id="licenseAuthInput" class="inp hidden" type="text" inputmode="numeric" autocomplete="off" maxlength="7" aria-label="Número do computador principal" placeholder="000000" style="width:110px">
              <button type="button" id="btnActivateLicense" class="btn">Ativar licença</button>
              <button type="button" id="btnRemoveLicense" class="btn danger">Remover licença deste PC</button>
            </div>
            <div id="activateLicFeedback" class="note hidden" style="margin-top:8px"></div>
          </div>
          <div id="cancelPlanFeedback" class="note hidden" style="margin-top:8px"></div>
          <div id="plansFooterNote" class="note" style="margin-top:14px;background:rgba(15,18,28,.7);border-color:rgba(212,175,55,.26);color:#cbd5e1">
            ✓ Atualizações automáticas seguras incluídas · Privacidade local · 🎓 <strong>Universidades Federais</strong> têm acesso institucional grátis (Empresas Prime) e <strong>professores de escolas públicas</strong> têm <strong>50% OFF</strong> com e-mail institucional verificado.
          </div>
        </div>
      </section>

      <!-- VIEW: SETTINGS -->
      <section id="view-settings" class="view hidden">
        <div class="bento-grid">
          <div class="card" id="myPlanCard" style="grid-column:1/-1;border-color:rgba(212,175,55,.5)">
            <h3 style="display:flex;align-items:center;gap:8px;font-size:17.5px"><span id="myPlanIcon" class="plan-ic-free"></span><span>Meu plano</span></h3>
            <div id="myPlanLine" style="font-size:15px;font-weight:700;margin:4px 0">Carregando…</div>
            <div id="myPlanSub" class="sub" style="font-size:12.5px"></div>
            <div class="row" style="gap:8px;margin-top:10px;flex-wrap:wrap">
              <button type="button" id="btnManagePlan" class="btn primary">Gerir plano</button>
              <button type="button" class="btn" data-jump="plans">Ver planos</button>
            </div>
            <div id="managePlanPanel" class="note hidden" style="margin-top:10px">
              <div id="managePlanInfo" style="margin-bottom:8px;font-size:12.5px"></div>
              <div class="row" style="gap:8px;flex-wrap:wrap">
                <button type="button" id="btnMgCancel" class="btn">Cancelar renovação ao fim do período</button>
                <button type="button" id="btnMgRemove" class="btn danger">Remover licença deste PC</button>
                <button type="button" id="btnMgAuth" class="btn hidden">Autorizar outro computador</button>
              </div>
              <div id="mgAuthBox" class="note hidden" role="status" aria-live="polite" style="margin-top:8px"></div>
              <div id="mgAddons" class="hidden" style="margin-top:8px"></div>
              <div id="managePlanMsg" class="note hidden" style="margin-top:8px"></div>
              <div style="margin-top:10px"><strong>Computadores deste plano</strong> <span id="devCountTxt" class="sub"></span>
                <div id="devListBox" style="margin-top:6px"></div>
              </div>
            </div>
          </div>
                    <div class="card" style="grid-column:1/-1;border-color:color-mix(in srgb,var(--accent) 42%,var(--edge))">
            <h3 style="display:flex;align-items:center;gap:8px;font-size:17.5px"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2l7 4v6c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6l7-4z"/><path d="M9 12l2 2 4-4"/></svg> <span class="set-h3-txt" id="sgTitle">Conta &amp; Login (OAuth Real · GitHub &amp; Google)</span></h3>
            <p class="sub" id="sgSub" style="font-size:13px">Autenticação real no navegador oficial (GitHub OAuth / Device Flow e Google OAuth PKCE RFC 8252) com retorno verificado ao aplicativo — nunca simulamos login. Você também pode usar modo local com e-mail ou e-mail institucional para liberar Educação &amp; Equipe.</p>
            <p class="sub" id="sgEulaNote" style="font-size:11px;line-height:1.45;margin:8px 0 0;padding:8px 10px;border-radius:8px;border:1px solid rgba(148,163,184,.25);background:rgba(15,23,42,.35);color:#cbd5e1"><strong>Termos de Uso / EULA:</strong> Ao iniciar ou fazer login, você declara ciência de que o Desktop Control Nexus está em evolução e atualização contínua (&ldquo;como está&rdquo; / <em>as-is</em>). Atualizações podem adicionar, alterar ou descontinuar ferramentas, recursos ou benefícios sem aviso prévio (inclusive sem custo adicional, conforme o plano ativo). Recomendamos manter sempre a versão mais recente.</p>
            <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:10px">
              <button id="btnLoginGithub" class="btn primary" type="button" data-oauth-prov="github">🔐 Entrar com GitHub (Real)</button>
              <button id="btnLoginGoogle" class="btn" type="button" data-oauth-prov="google">🔐 Entrar com Google (Real)</button>
              <input id="sgHandle" class="field" placeholder="Ou e-mail local / institucional (ex: voce@empresa.com)" style="margin:0;flex:1;min-width:220px" />
              <select id="sgIdleMin" class="sel" aria-label="Tempo até Auto-Offline">
                <option value="30" selected>Auto-Offline: 30 min</option>
                <option value="480">Auto-Offline: 8 horas</option>
                <option value="720">Auto-Offline: 12 horas</option>
              </select>
              <button id="btnSgLogin" class="btn primary" type="button" title="Ativa / salva sessão local">Entrar / Reativar</button>
              <button id="btnSgLogout" class="btn danger" type="button">Sair (Offline)</button>
            </div>
            <div id="oauthFlowBox" class="note hidden" style="margin-bottom:10px;padding:12px;border:1px solid rgba(56,189,248,.45);border-radius:10px"></div>
            <div id="oauthConfigBox" class="note hidden" style="margin-bottom:10px;padding:12px;border:1px solid rgba(250,204,21,.45);border-radius:10px">
              <strong>⚙️ Configurar OAuth Real (Client IDs públicos · zero segredos)</strong>
              <p class="sub" style="margin:4px 0 8px">Para abrir a tela oficial de autorização do GitHub ou Google diretamente deste computador, salve o Client ID público (RFC 8252 / Device Flow — não usa client_secret):</p>
              <div class="row" style="gap:8px;flex-wrap:wrap">
                <input id="cfgGithubCid" class="field" placeholder="GitHub OAuth Client ID (ex: Ov23li...)" style="margin:0;flex:1;min-width:200px" />
                <input id="cfgGoogleCid" class="field" placeholder="Google OAuth Desktop Client ID (...apps.googleusercontent.com)" style="margin:0;flex:1;min-width:240px" />
                <button id="btnSaveOauthCfg" class="btn primary" type="button">Salvar Client IDs</button>
              </div>
            </div>
            <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <button id="btnOpenEduFromSettings" class="btn" type="button" data-jump="education">🎓 Verificar E-mail Institucional (Educação / Univ. Federal)</button>
              <button id="btnToggleOauthCfg" class="btn" type="button">⚙️ Configurar Client IDs OAuth</button>
            </div>
            <div id="sgStatus" class="note" style="margin-top:0">Clique em "Entrar com GitHub (Real)" ou "Entrar com Google (Real)" para autenticar no navegador oficial.</div>
          </div>

          <div class="card">
            <h3 style="display:flex;align-items:center;gap:8px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18"/><circle cx="9.5" cy="9.5" r="1.2" fill="#facc15"/><circle cx="14.5" cy="9.5" r="1.2" fill="#38bdf8"/><circle cx="9.5" cy="14.5" r="1.2" fill="#a855f7"/></svg> <span class="set-h3-txt">Aparência &amp; Tema</span></h3>
            <p class="sub">Escolha o tema visual do painel ou alterne rapidamente entre modo claro e escuro.</p>
            <div class="row" style="gap:10px;align-items:center">
              <select id="themeSel" class="sel" aria-label="Tema visual">
                <option value="matte-dark">Fosco Escuro</option>
                <option value="daylight">Dia Claro</option>
                <option value="nexus-midnight">Noite Nexus</option>
                <option value="matte-emerald">Fosco Esmeralda</option>
              </select>
              <button id="dayNightBtn" class="btn" type="button" title="Alternar Dia / Noite">☀ / ☾ Alternar Dia / Noite</button>
            </div>
          </div>

          <div class="card">
            <h3 style="display:flex;align-items:center;gap:8px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#a855f7" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/><rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/></svg> <span class="set-h3-txt">Layout do Painel</span></h3>
            <p class="sub">Ajuste a densidade e o formato de navegação do Desktop Control Nexus.</p>
            <div class="pill-group" role="group" aria-label="Layout do painel">
              <button class="pill-btn" data-set-layout="bento">Bento</button>
              <button class="pill-btn" data-set-layout="studio">Estúdio</button>
              <button class="pill-btn" data-set-layout="compact">Enxuto</button>
              <button class="pill-btn" data-set-layout="command">Foco</button>
            </div>
          </div>

          <div class="card">
            <h3 style="display:flex;align-items:center;gap:8px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/></svg> <span class="set-h3-txt">Idioma / Language</span></h3>
            <p class="sub">Altere o idioma da interface instantaneamente (não altera a moeda de cobrança, protegida por Anti-VPN).</p>
            <div class="row">
              <select id="langSel" class="sel" title="Idioma / Language" aria-label="Selecionar idioma">
                <option value="pt">Português (BR)</option>
                <option value="en">English</option>
                <option value="es">Español</option>
                <option value="fr">Français</option>
                <option value="de">Deutsch</option>
                <option value="zh">中文</option>
              </select>
            </div>
          </div>

          <div class="card">
            <h3 style="display:flex;align-items:center;gap:8px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#facc15" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/><path d="M13 8l-3 5h4l-2 4"/></svg> <span class="set-h3-txt">Guia &amp; Atualizações</span></h3>
            <p class="sub">Refaça o tour interativo ou acompanhe a data da última atualização verificada.</p>
            <div id="settingsUpdateDate" class="note" style="margin-top:0;margin-bottom:10px">Verificando data da última atualização…</div>
            <div class="row" style="gap:8px">
              <button id="btnStartTour" class="btn" type="button" title="Iniciar tour guiado passo a passo">🧭 Iniciar Tour Guiado</button>
              <button class="btn primary" type="button" data-jump="updates">Atualizações &amp; Atalhos →</button>
            </div>
          </div>
        </div>
      </section>

      <div class="security-strip" id="securityStrip" aria-label="Verificações de Segurança">
        <span class="sec-badge">🔒 <strong>Loopback 127.0.0.1</strong> · CSP + HTTPS</span>
        <span class="sec-badge">🛡️ <strong>Privacidade Local*</strong> · 100% Local</span>
        <span class="sec-badge">✅ <strong>SHA-256</strong> · Binário Verificado</span>
        <span class="sec-badge">🔐 <strong>Cofre .env</strong> · Segredos Bloqueados</span>
        <span class="sec-badge">📋 <strong>Auditoria Local</strong> · Auto-Update Ativo</span>
          <a class="sec-badge" href="https://scorecard.dev/viewer/?uri=github.com/isaiasmariano148-eng/DesktopControlNexus" target="_blank" rel="noopener noreferrer" style="text-decoration:none;border-color:rgba(52,211,153,.5)" title="Verificar nota oficial ao vivo na Linux Foundation OpenSSF Scorecard">🏅 <strong>OpenSSF Scorecard</strong> · CodeQL + Fuzzing + SLSA L3 ↗</a>
          <a class="sec-badge" href="https://www.bestpractices.dev/en/projects/17861" target="_blank" rel="noopener noreferrer" style="text-decoration:none;border-color:rgba(52,211,153,.5)" title="Selo oficial Linux Foundation OpenSSF Best Practices Passing #17861 (67/67)">✅ <strong>Best Practices Passing</strong> · #17861 ↗</a>
      </div>
<div id="nexusSealBar" style="display:flex;justify-content:center;gap:14px;margin:14px 0 6px;flex-wrap:wrap">
  <button type="button" id="btnNexusSeal" class="nexus-seal" aria-label="Selo de Qualidade Nexus: ver o que foi verificado">
    <svg width="46" height="52" viewBox="0 0 46 52" aria-hidden="true"><defs><linearGradient id="sg1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fde68a"/><stop offset=".5" stop-color="#d4af37"/><stop offset="1" stop-color="#92400e"/></linearGradient><linearGradient id="sg2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0f172a"/><stop offset="1" stop-color="#1e3a8a"/></linearGradient></defs><path d="M23 2 43 9v15c0 13-8.6 22-20 26C11.600 46 3 37 3 24V9z" fill="url(#sg1)"/><path d="M23 6.500 39.500 12v12c0 10.800-7 18.500-16.500 21.800C13.500 42.500 6.500 34.800 6.500 24V12z" fill="url(#sg2)"/><path d="m14 25 6.500 6.500L32.500 18" fill="none" stroke="#34d399" stroke-width="4.500" stroke-linecap="round" stroke-linejoin="round"/></svg>
    <span><strong>SELO DE QUALIDADE NEXUS</strong><small>Testado na prática · Verificação ampla · Privacidade local</small></span>
  </button>
</div>
<div id="nexusSealModal" style="position:fixed;inset:0;z-index:99999;background:rgba(2,6,23,.78);display:none;align-items:center;justify-content:center;padding:18px">
  <div style="max-width:620px;width:100%;max-height:86vh;overflow:auto;background:#0f172a;color:#e2e8f0;border:2px solid #d4af37;border-radius:16px;padding:20px;box-shadow:0 0 40px rgba(212,175,55,.35)">
    <h3 id="sealTitle" style="margin:0 0 6px">🛡️ Selo de Qualidade Nexus</h3>
    <p id="sealIntro" style="font-size:13px;opacity:.9;margin:0 0 10px"></p>
    <ul id="sealList" style="font-size:12.5px;line-height:1.55;padding-left:18px;margin:0 0 12px"></ul>
    <p id="sealNote" style="font-size:11.5px;opacity:.8;margin:0 0 12px">O selo é atualizado a cada versão, somente após testes reais comprovados. Um produto sem selo válido não é aprovado pelo sistema Nexus.</p>
    <button type="button" id="btnSealClose" class="btn primary">Fechar</button>
  </div>
</div>
<style>.nexus-seal{display:inline-flex;align-items:center;gap:10px;padding:8px 16px;border-radius:14px;border:1.5px solid #d4af37;background:linear-gradient(145deg,#0b1220,#16233f);color:#fde68a;cursor:pointer;box-shadow:0 0 18px rgba(212,175,55,.3)}.nexus-seal:hover{box-shadow:0 0 26px rgba(212,175,55,.6)}.nexus-seal span{display:flex;flex-direction:column;text-align:left;font-size:12px}.nexus-seal small{font-size:10.5px;color:#cbd5e1}</style>
      __REMOTE_OVERLAYS__
      <footer id="appFooter">Desktop Control Nexus v__VERSION__ · Nexus IA by BeFree · Desenvolvido por Isaías Mariano · Interface 100% local (127.0.0.1) · Privacidade local</footer>
      <p id="privacyNote" data-rs="privacy" style="font-size:10.5px;color:var(--muted);text-align:center;margin:4px 12px 14px"></p>
    </main>
  </div>
</div>

<!-- GLOBAL FEEDBACK / RATING MODAL -->
<div id="feedbackModal" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-label="Avaliar Desktop Control Nexus">
  <div class="modal-card">
    <div class="row" style="justify-content:space-between;margin-bottom:6px">
      <h3 style="margin:0">Avaliar Aplicativo &amp; Comentários</h3>
      <button id="btnCloseFeedback" class="btn" type="button">✕</button>
    </div>
    <p class="sub">Dê sua nota e diga o que achou positivo ou negativo. Caminhos pessoais e e-mails são removidos automaticamente.</p>
    <div class="stars" id="starRow">
      <button type="button" class="star-btn on" data-star="1">★</button>
      <button type="button" class="star-btn on" data-star="2">★</button>
      <button type="button" class="star-btn on" data-star="3">★</button>
      <button type="button" class="star-btn on" data-star="4">★</button>
      <button type="button" class="star-btn on" data-star="5">★</button>
    </div>
    <textarea id="fbPos" class="field" rows="2" maxlength="600" placeholder="O que você mais gostou (pontos positivos)..."></textarea>
    <textarea id="fbNeg" class="field" rows="2" maxlength="600" placeholder="O que pode melhorar ou reclamações (pontos negativos)..."></textarea>
    <div class="row">
      <button id="btnSaveFeedback" class="btn primary" type="button">Salvar avaliação</button>
    </div>
    <div id="fbNote" class="note">Suas avaliações ficam registradas localmente com opção de envio ao Nexus.</div>
  </div>
</div>

<!-- INTERACTIVE GUIDED TOUR MODAL -->
<div id="tourModal" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-label="Tour Guiado Desktop Control Nexus">
  <div class="modal-card">
    <div class="row" style="justify-content:space-between;margin-bottom:6px">
      <h3 id="tourTitle" style="margin:0">🧭 Tour Guiado (1/5)</h3>
      <button id="btnCloseTour" class="btn" type="button">✕</button>
    </div>
    <p id="tourBody" class="sub" style="line-height:1.5;margin:10px 0 14px"></p>
    <div class="row" style="justify-content:space-between">
      <button id="btnTourPrev" class="btn" type="button">← Anterior</button>
      <button id="btnTourNext" class="btn primary" type="button">Próximo →</button>
    </div>
  </div>
</div>

<!-- SUBTLE UPDATE OVERLAY (NO BROKEN PAGE / NO BLACK SCREEN) -->
<div id="updateOverlay" class="modal-backdrop hidden" role="status" aria-live="polite">
  <div class="modal-card" style="text-align:center;max-width:420px">
    <div style="font-size:28px;margin-bottom:8px">✨</div>
    <h3 id="updOvTitle" style="margin:0 0 8px">Atualização em andamento…</h3>
    <p id="updOvSub" class="sub" style="line-height:1.5">Aplicando nova versão verificada por SHA-256 em segundo plano. A nova versão será aberta automaticamente em instantes.</p>
  </div>
</div>

<!-- PLAN CHECKOUT / TRIAL / LICENSE MODAL -->
<div id="checkoutModal" class="modal-backdrop hidden" role="dialog" aria-modal="true" aria-label="Assinar Plano Desktop Control Nexus">
  <div class="modal-card">
    <div class="row" style="justify-content:space-between;margin-bottom:6px">
      <h3 id="chkTitle" style="margin:0">Assinar Plano</h3>
      <button id="btnCloseCheckout" class="btn" type="button">✕</button>
    </div>
    <p id="chkSummary" class="sub" style="margin:6px 0 10px"></p>
    <div class="row" style="gap:8px;margin-bottom:10px">
      <button type="button" class="btn primary" id="chkBillMonth" data-chk-cycle="month">Mensal</button>
      <button type="button" class="btn" id="chkBillYear" data-chk-cycle="year">Anual (33% OFF)</button>
    </div>
    <select id="chkPayMethod" class="field">
      <option value="pix">Pix (Aprovação imediata · Brasil)</option>
      <option value="card">Cartão de Crédito (BRL / USD / EUR)</option>
      <option value="boleto">Boleto / Fatura Corporativa</option>
    </select>
    <div id="chkCorpBox" class="hidden" style="margin-bottom:10px">
      <input id="chkCorpEmail" class="field" placeholder="E-mail corporativo (ex: ti@suaempresa.com.br)" />
      <input id="chkCorpCnpj" class="field" placeholder="CNPJ da empresa (14 dígitos · opcional fora do Brasil)" style="margin-bottom:0" />
    </div>
    <div id="chkPriceBox" class="note ok" style="margin-bottom:10px"></div>
    <div class="row" style="gap:8px;flex-wrap:wrap">
      <button type="button" class="btn primary" id="btnProceedCheckout">Ir para Pagamento →</button>
      <button type="button" class="btn hidden" id="btnStartTrial">Testar 7 dias (Empresa verificada)</button>
    </div>
    <div id="chkResult" class="note" style="margin-top:10px">Downgrade automático para Free garantido ao cancelar ou terminar o período.</div>
  </div>
</div>

<script nonce="__NONCE__">
const TOKEN='__TOKEN__';
const $=id=>document.getElementById(id);
let allTools=[], currentState=null;
function detectAutoMarket(langCode){
  const navLoc=(navigator.language||'').toLowerCase();
  if(langCode==='pt'||navLoc.startsWith('pt-br')) return 'BR';
  if(['fr','de'].includes(langCode)||navLoc==='es-es'||navLoc.endsWith('-fr')||navLoc.endsWith('-de')||navLoc.endsWith('-it')||navLoc.endsWith('-pt')) return 'EUR_ZONE';
  return 'US';
}
let market='BR';
let geoMarketLocked=false;
let _lastSessionOnline=true;
let _planSeatLimit=30;
async function detectVerifiedGeoMarket(){
  try{
    const g=await api('geo-market');
    if(g && g.market){
      market=g.market;
      geoMarketLocked=true;
      if($('planGeoNotice')) $('planGeoNotice').textContent='🛡️ Moeda verificada por região real ('+(g.country||'BR')+' · Anti-VPN ativo'+(g.vpn_detected?' · VPN detectada: cobrança em USD':'')+' · Cartão/Pix validado no país emissor)';
      if(typeof renderPlans==='function') renderPlans();
    }
  }catch{}
}
let planTab='personal', chkPlan='pro', chkCycle='month', planCycle='month', eduUnlocked=false;
function setEduVisibility(show){
  eduUnlocked=Boolean(show);
  if($('navEduTop')) $('navEduTop').classList.toggle('hidden',!eduUnlocked);
  if($('navEduSide')) $('navEduSide').classList.toggle('hidden',!eduUnlocked);
}

let _reconnecting=false;
let _reconnectTimer=null;
function startAutoReconnect(){
  if(_reconnecting) return;
  _reconnecting=true;
  let toast=document.getElementById('dcnReconnectToast');
  if(!toast){
    toast=document.createElement('div');
    toast.id='dcnReconnectToast';
    toast.className='reconnect-toast';
    toast.textContent='🔄 Reconectando automaticamente ao Desktop Control Nexus… (não feche esta aba)';
    document.body.appendChild(toast);
  }
  const started=Date.now();
  let slowed=false;
  const poll=async()=>{
    try{
      const hr=await fetch('./api/health',{cache:'no-store'});
      if(hr.ok){
        if(_reconnectTimer){clearInterval(_reconnectTimer);_reconnectTimer=null;}
        _reconnecting=false;
        toast.textContent='✅ Reconectado! Atualizando painel…';
        setTimeout(()=>window.location.reload(),350);
        return;
      }
    }catch{}
    if(!slowed && Date.now()-started>35000){
      slowed=true;
      if(_reconnectTimer){clearInterval(_reconnectTimer);}
      toast.textContent='⚠️ Painel local pausado. Reabra o atalho Desktop Control Nexus — esta aba reconectará automaticamente.';
      _reconnectTimer=setInterval(poll,3000);
    }
  };
  _reconnectTimer=setInterval(poll,700);
}

async function api(path,body){
  let r;
  try{
    r=await fetch('./api/'+path,{
      method:body===undefined?'GET':'POST',
      headers:{'X-Nexus-Session':TOKEN,...(body===undefined?{}:{'Content-Type':'application/json'})},
      body:body===undefined?undefined:JSON.stringify(body),
      cache:'no-store'
    });
  }catch(netErr){
    startAutoReconnect();
    throw Error('Reconectando automaticamente ao painel local… aguarde 2 segundos.');
  }
  let j={};
  try{j=await r.json();}catch{j={error:'Resposta inválida do servidor local ('+r.status+')'};}
  if(r.status===403 && String(j.error||'').includes('Local session')){
    // Server restarted on the same fixed port with a fresh session token -> seamless reload
    window.location.reload();
    throw Error('Atualizando sessão local…');
  }
  if(!r.ok) throw Error(j.error||'Operação recusada');
  return j;
}

function applyPrefs(theme,layout){
  const t=['matte-dark','daylight','nexus-midnight','matte-emerald'].includes(theme)?theme:'matte-dark';
  const l=['bento','studio','compact','command'].includes(layout)?layout:'bento';
  document.documentElement.dataset.theme=t;
  document.documentElement.dataset.layout=l;
  $('themeSel').value=t;
  document.querySelectorAll('[data-set-layout]').forEach(b=>b.classList.toggle('active',b.dataset.setLayout===l));
  try{localStorage.setItem('dcn_theme',t);localStorage.setItem('dcn_layout',l)}catch(e){}
}

function showView(v){
  document.querySelectorAll('.view').forEach(el=>el.classList.toggle('hidden',el.id!=='view-'+v));
  document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===v));
  const promo=$('homePlanPromoBanner');
  if(promo) promo.classList.toggle('hidden',v==='plans');
  if(v==='plans'){ renderPlans(); }else{ stopPlanCrownFx(); }
  if(v==='settings'){ try{renderMyPlan()}catch(_){} }
  try{window.scrollTo({top:0,behavior:'smooth'})}catch{}
}

const TOOL_ESSENTIAL=new Set(['nexus_write_file','nexus_edit_block','nexus_create_directory','nexus_move_file','nexus_delete_file','nexus_start_process','nexus_read_process_output','nexus_interact_with_process','nexus_list_sessions','nexus_force_terminate','nexus_manage_apps']);
function toolTier(t){ if(t.tier==='free') return 'free'; return TOOL_ESSENTIAL.has(t.name)?'essential':'pro'; }
const TOOL_PT={
 nexus_status:'Lê o status do conector Nexus: edição ativa, permissões, cota e saúde do agente. Privacidade local.',
 nexus_workspace:'Lista os arquivos da pasta de trabalho autorizada (busca de metadados).',
 nexus_list_directory:'Lista pastas e arquivos com profundidade, ordenação e paginação.',
 nexus_read_file:'Lê arquivo UTF-8 com linha inicial, leitura do final (ex.: -50), limite de tamanho e hash SHA-256.',
 nexus_read_text:'Lê texto UTF-8 na pasta autorizada (modo legado, até 128 KiB).',
 nexus_read_multiple_files:'Lê até 10 arquivos de texto autorizados em uma única chamada.',
 nexus_file_info:'Mostra tamanho, datas, número de linhas e SHA-256 de um arquivo ou pasta.',
 nexus_search_files:'Busca arquivos por nome ou padrão (glob), com paginação.',
 nexus_search_content:'Busca texto ou regex nos arquivos autorizados, com filtro, contexto e exclusão de segredos.',
 nexus_inspect_document:'Prévia estruturada (somente leitura) de JSON, CSV, TSV, TOML, PDF ou texto.',
 nexus_get_config:'Lê a política de segurança ativa, a edição, os limites e o catálogo de planos (somente leitura).',
 nexus_usage_stats:'Mostra estatísticas locais de auditoria e os recibos SHA-256 recentes.',
 nexus_list_processes:'Lista os processos em execução e um resumo de CPU e disco.',
 nexus_report_issue:'Gera um relato de erro ou sugestão sem dados pessoais, com link de 1 clique para o GitHub.',
 nexus_system_telemetry:'Dados do computador em tempo real: RAM, CPU, disco, tempo ligado e resolução de tela.',
 nexus_read_screen_text:'Lê todo o texto visível na tela e as coordenadas clicáveis em milissegundos (OCR do Windows + acessibilidade), sem imagens.',
 nexus_form_booster:'Preenchimento ultrarrápido de cadastros e formulários (7 dias grátis; depois, complemento a partir do Pro). Exige confirmação humana em CAPTCHA e pagamentos.',
 nexus_write_file:'Cria, sobrescreve ou acrescenta um arquivo UTF-8 com trava SHA-256 opcional e backup automático.',
 nexus_edit_block:'Troca exata e cirúrgica de trecho, com SHA-256 opcional e prévia das diferenças (dry_run).',
 nexus_create_directory:'Cria uma pasta dentro da raiz autorizada.',
 nexus_move_file:'Move ou renomeia arquivo ou pasta dentro das raízes autorizadas.',
 nexus_delete_file:'Envia um arquivo para a lixeira do Nexus (recuperável).',
 nexus_start_process:'Inicia um processo controlado (argv ou PowerShell/cmd UTF-8) com proteção contra comandos destrutivos.',
 nexus_read_process_output:'Lê a saída paginada de um processo controlado.',
 nexus_interact_with_process:'Envia texto ao processo interativo em execução e lê a resposta.',
 nexus_list_sessions:'Lista as sessões de processos ativas e recentes.',
 nexus_force_terminate:'Encerra uma sessão de processo e toda a sua árvore de processos filhos.',
 nexus_screen_capture:'Captura a tela do Windows (ou uma região) em PNG e salva na pasta autorizada.',
 nexus_mouse_move:'Move o cursor do mouse para coordenadas exatas da tela.',
 nexus_mouse_click:'Clica com o mouse (esquerdo, direito ou meio; 1 a 3 cliques) nas coordenadas indicadas.',
 nexus_mouse_scroll:'Rola a roda do mouse na vertical.',
 nexus_keyboard_type:'Digita texto Unicode (com acentos) no aplicativo em foco.',
 nexus_keyboard_hotkey:'Pressiona atalhos de teclado (ex.: Ctrl+C, Alt+Tab, Enter).',
 nexus_list_windows:'Lista as janelas visíveis com identificador, título e posição na tela.',
 nexus_focus_window:'Traz uma janela para o primeiro plano pelo título ou identificador.',
 nexus_open_url:'Abre com segurança um endereço http/https no navegador padrão.',
 nexus_manage_apps:'Lista, busca, instala, desinstala ou atualiza apps do Windows (winget), com confirmação do ID.',
 nexus_ui_turbo:'Automação turbo da interface: inspeciona botões e campos, clica e digita pelo nome ou preenche vários campos de uma vez.',
 nexus_clipboard:'Lê, escreve ou limpa a área de transferência do Windows (até 64 KB).'
};
const TOOL_ES={"nexus_status": "Lee el estado del conector Nexus: edición activa, permisos, cuota y salud del agente. Privacidad local.", "nexus_workspace": "Lista los archivos de la carpeta de trabajo autorizada (búsqueda de metadatos).", "nexus_list_directory": "Lista carpetas y archivos con profundidad, orden y paginación.", "nexus_read_file": "Lee un archivo UTF-8 con línea inicial, lectura del final (ej.: -50), límite de tamaño y hash SHA-256.", "nexus_read_text": "Lee texto UTF-8 en la carpeta autorizada (modo heredado, hasta 128 KiB).", "nexus_read_multiple_files": "Lee hasta 10 archivos de texto autorizados en una sola llamada.", "nexus_file_info": "Muestra tamaño, fechas, número de líneas y SHA-256 de un archivo o carpeta.", "nexus_search_files": "Busca archivos por nombre o patrón (glob), con paginación.", "nexus_search_content": "Busca texto o regex en los archivos autorizados, con filtro, contexto y exclusión de secretos.", "nexus_inspect_document": "Vista previa estructurada (solo lectura) de JSON, CSV, TSV, TOML, PDF o texto.", "nexus_get_config": "Lee la política de seguridad activa, la edición, los límites y el catálogo de planes (solo lectura).", "nexus_usage_stats": "Muestra estadísticas locales de auditoría y los recibos SHA-256 recientes.", "nexus_list_processes": "Lista los procesos en ejecución y un resumen de CPU y disco.", "nexus_report_issue": "Genera un informe de error o sugerencia sin datos personales, con enlace de 1 clic a GitHub.", "nexus_system_telemetry": "Datos del equipo en tiempo real: RAM, CPU, disco, tiempo encendido y resolución de pantalla.", "nexus_read_screen_text": "Lee todo el texto visible en pantalla y las coordenadas clicables en milisegundos (OCR de Windows + accesibilidad), sin imágenes.", "nexus_form_booster": "Relleno ultrarrápido de registros y formularios (7 días gratis; después, complemento desde Pro, incluido en Ultra). Requiere confirmación humana en CAPTCHA y pagos.", "nexus_write_file": "Crea, sobrescribe o añade a un archivo UTF-8 con bloqueo SHA-256 opcional y copia de seguridad automática.", "nexus_edit_block": "Reemplazo exacto y quirúrgico de un fragmento, con SHA-256 opcional y vista previa de diferencias (dry_run).", "nexus_create_directory": "Crea una carpeta dentro de la raíz autorizada.", "nexus_move_file": "Mueve o renombra un archivo o carpeta dentro de las raíces autorizadas.", "nexus_delete_file": "Envía un archivo a la papelera de Nexus (recuperable).", "nexus_start_process": "Inicia un proceso controlado (argv o PowerShell/cmd UTF-8) con protección contra comandos destructivos.", "nexus_read_process_output": "Lee la salida paginada de un proceso controlado.", "nexus_interact_with_process": "Envía texto al proceso interactivo en ejecución y lee la respuesta.", "nexus_list_sessions": "Lista las sesiones de procesos activas y recientes.", "nexus_force_terminate": "Termina una sesión de proceso y todo su árbol de procesos hijos.", "nexus_screen_capture": "Captura la pantalla de Windows (o una región) en PNG y la guarda en la carpeta autorizada.", "nexus_mouse_move": "Mueve el cursor del ratón a coordenadas exactas de la pantalla.", "nexus_mouse_click": "Hace clic con el ratón (izquierdo, derecho o central; 1 a 3 clics) en las coordenadas indicadas.", "nexus_mouse_scroll": "Desplaza la rueda del ratón en vertical.", "nexus_keyboard_type": "Escribe texto Unicode (con acentos) en la aplicación en primer plano.", "nexus_keyboard_hotkey": "Pulsa atajos de teclado (ej.: Ctrl+C, Alt+Tab, Enter).", "nexus_list_windows": "Lista las ventanas visibles con identificador, título y posición en pantalla.", "nexus_focus_window": "Trae una ventana al primer plano por título o identificador.", "nexus_open_url": "Abre de forma segura una dirección http/https en el navegador predeterminado.", "nexus_manage_apps": "Lista, busca, instala, desinstala o actualiza aplicaciones de Windows (winget), con confirmación del ID.", "nexus_ui_turbo": "Automatización turbo de la interfaz: inspecciona botones y campos, hace clic y escribe por nombre o rellena varios campos a la vez.", "nexus_clipboard": "Lee, escribe o borra el portapapeles de Windows (hasta 64 KB)."};
const TOOL_FR={"nexus_status": "Lit l'état du connecteur Nexus : édition active, permissions, quota et santé de l'agent. Données locales.", "nexus_workspace": "Liste les fichiers du dossier de travail autorisé (recherche de métadonnées).", "nexus_list_directory": "Liste dossiers et fichiers avec profondeur, tri et pagination.", "nexus_read_file": "Lit un fichier UTF-8 avec ligne de départ, lecture de la fin (ex. : -50), limite de taille et hash SHA-256.", "nexus_read_text": "Lit du texte UTF-8 dans le dossier autorisé (mode hérité, jusqu'à 128 Kio).", "nexus_read_multiple_files": "Lit jusqu'à 10 fichiers texte autorisés en un seul appel.", "nexus_file_info": "Affiche taille, dates, nombre de lignes et SHA-256 d'un fichier ou dossier.", "nexus_search_files": "Recherche des fichiers par nom ou motif (glob), avec pagination.", "nexus_search_content": "Recherche du texte ou une regex dans les fichiers autorisés, avec filtre, contexte et exclusion des secrets.", "nexus_inspect_document": "Aperçu structuré (lecture seule) de JSON, CSV, TSV, TOML, PDF ou texte.", "nexus_get_config": "Lit la politique de sécurité active, l'édition, les limites et le catalogue des offres (lecture seule).", "nexus_usage_stats": "Affiche les statistiques d'audit locales et les reçus SHA-256 récents.", "nexus_list_processes": "Liste les processus en cours et un résumé CPU et disque.", "nexus_report_issue": "Génère un rapport de bug ou de suggestion sans données personnelles, avec lien GitHub en 1 clic.", "nexus_system_telemetry": "Données de l'ordinateur en temps réel : RAM, CPU, disque, durée de fonctionnement et résolution d'écran.", "nexus_read_screen_text": "Lit tout le texte visible à l'écran et les coordonnées cliquables en millisecondes (OCR Windows + accessibilité), sans images.", "nexus_form_booster": "Remplissage ultrarapide d'inscriptions et de formulaires (7 jours gratuits ; ensuite option dès Pro, inclus dans Ultra). Confirmation humaine requise pour CAPTCHA et paiements.", "nexus_write_file": "Crée, écrase ou complète un fichier UTF-8 avec verrou SHA-256 optionnel et sauvegarde automatique.", "nexus_edit_block": "Remplacement exact et chirurgical d'un extrait, avec SHA-256 optionnel et aperçu des différences (dry_run).", "nexus_create_directory": "Crée un dossier dans la racine autorisée.", "nexus_move_file": "Déplace ou renomme un fichier ou dossier dans les racines autorisées.", "nexus_delete_file": "Envoie un fichier dans la corbeille Nexus (récupérable).", "nexus_start_process": "Démarre un processus contrôlé (argv ou PowerShell/cmd UTF-8) avec protection contre les commandes destructrices.", "nexus_read_process_output": "Lit la sortie paginée d'un processus contrôlé.", "nexus_interact_with_process": "Envoie du texte au processus interactif en cours et lit la réponse.", "nexus_list_sessions": "Liste les sessions de processus actives et récentes.", "nexus_force_terminate": "Termine une session de processus et toute son arborescence de processus enfants.", "nexus_screen_capture": "Capture l'écran Windows (ou une région) en PNG et l'enregistre dans le dossier autorisé.", "nexus_mouse_move": "Déplace le curseur de la souris vers des coordonnées exactes de l'écran.", "nexus_mouse_click": "Clique avec la souris (gauche, droit ou milieu ; 1 à 3 clics) aux coordonnées indiquées.", "nexus_mouse_scroll": "Fait défiler la molette de la souris à la verticale.", "nexus_keyboard_type": "Saisit du texte Unicode (avec accents) dans l'application active.", "nexus_keyboard_hotkey": "Appuie sur des raccourcis clavier (ex. : Ctrl+C, Alt+Tab, Entrée).", "nexus_list_windows": "Liste les fenêtres visibles avec identifiant, titre et position à l'écran.", "nexus_focus_window": "Met une fenêtre au premier plan par titre ou identifiant.", "nexus_open_url": "Ouvre en toute sécurité une adresse http/https dans le navigateur par défaut.", "nexus_manage_apps": "Liste, recherche, installe, désinstalle ou met à jour des applications Windows (winget), avec confirmation de l'ID.", "nexus_ui_turbo": "Automatisation turbo de l'interface : inspecte boutons et champs, clique et saisit par nom ou remplit plusieurs champs d'un coup.", "nexus_clipboard": "Lit, écrit ou efface le presse-papiers Windows (jusqu'à 64 Ko)."};
function toolDesc(t){ const m={pt:TOOL_PT,es:TOOL_ES,fr:TOOL_FR}[currentLang]; return (m&&m[t.name])||t.description; }
const TIER_LBL={pt:['Free (todos os planos)','Essencial ou superior','Pro ou superior (Pro e Ultra)'],en:['Free (all plans)','Essential or higher','Pro or higher (Pro and Ultra)'],es:['Free (todos los planes)','Esencial o superior','Pro o superior (Pro y Ultra)'],fr:['Free (toutes les offres)','Essentiel ou supérieur','Pro ou supérieur (Pro et Ultra)'],de:['Free (alle Tarife)','Essential oder höher','Pro oder höher (Pro und Ultra)'],zh:['Free（所有方案）','Essential 及以上','Pro 及以上（Pro 与 Ultra）']};
const SEAL_L={pt:['Selo de Qualidade Nexus','Verificação Nexus','Aplicativo','Última atualização do selo','O selo é atualizado a cada versão, somente após testes reais comprovados. Um produto sem selo válido não é aprovado pelo sistema Nexus.','Fechar'],en:['Nexus Quality Seal','Nexus verification','App','Seal last updated','The seal is updated with every version, only after proven real-world tests. A product without a valid seal is not approved by the Nexus system.','Close'],es:['Sello de Calidad Nexus','Verificación Nexus','Aplicación','Última actualización del sello','El sello se actualiza en cada versión, solo tras pruebas reales comprobadas. Un producto sin sello válido no es aprobado por el sistema Nexus.','Cerrar'],fr:['Sceau de Qualité Nexus','Vérification Nexus','Application','Dernière mise à jour du sceau','Le sceau est mis à jour à chaque version, uniquement après des tests réels prouvés. Un produit sans sceau valide n’est pas approuvé par le système Nexus.','Fermer']};
function sealL(){ return SEAL_L[currentLang]||SEAL_L.en; }
function renderTools(filter=''){
  const q=filter.trim().toLowerCase();
  const list=allTools.filter(t=>!q||t.name.toLowerCase().includes(q)||toolDesc(t).toLowerCase().includes(q));
  $('toolList').replaceChildren(...list.map(t=>{
    const el=document.createElement('div');el.className='tool-item';
    const left=document.createElement('div');
    const b=document.createElement('b');b.textContent=t.name;
    const s=document.createElement('small');s.textContent=toolDesc(t);
    left.append(b,s);
    const badge=document.createElement('span');
    const _tt=toolTier(t);
    badge.className='badge '+(_tt==='free'?'free':'pro');
    {const _tl=TIER_LBL[currentLang]||TIER_LBL.en; badge.textContent=(_tt==='free')?_tl[0]:(_tt==='essential'?_tl[1]:_tl[2]);}
    el.append(left,badge);
    return el;
  }));
}

const PLAN_DATA={
  BR:{sym:'R$ ',essOld:'14,90',essM:'9,90',essY:'79,00',essEq:'R$ 6,58/mês',proOld:'19,90',proM:'14,90',proY:'119,00',proEq:'R$ 9,91/mês',ultOld:'39,90',ultM:'29,90',ultY:'239,00',ultEq:'R$ 19,91/mês',ultEdu:'20,90',bizOld:'69,90',bizM:'49,90',bizY:'449,00',bizEq:'R$ 37,41/mês',platOld:'89,90',platM:'69,90',platY:'629,00',platEq:'R$ 52,41/mês',blkOld:'139,90',blkM:'99,90',blkY:'899,00',blkEq:'R$ 74,91/mês'},
  US:{sym:'$ ',essOld:'4.90',essM:'2.90',essY:'24.00',essEq:'$ 2.00/mo',proOld:'7.90',proM:'4.90',proY:'39.00',proEq:'$ 3.25/mo',ultOld:'14.90',ultM:'9.90',ultY:'79.00',ultEq:'$ 6.58/mo',ultEdu:'6.90',bizOld:'24.90',bizM:'16.90',bizY:'149.00',bizEq:'$ 12.41/mo',platOld:'32.90',platM:'22.90',platY:'199.00',platEq:'$ 16.58/mo',blkOld:'44.90',blkM:'32.90',blkY:'289.00',blkEq:'$ 24.08/mo'},
  EUR_ZONE:{sym:'€ ',essOld:'4.50',essM:'2.70',essY:'22.00',essEq:'€ 1.83/mo',proOld:'7.50',proM:'4.50',proY:'36.00',proEq:'€ 3.00/mo',ultOld:'13.90',ultM:'9.50',ultY:'75.00',ultEq:'€ 6.25/mo',ultEdu:'6.65',bizOld:'22.90',bizM:'15.90',bizY:'139.00',bizEq:'€ 11.58/mo',platOld:'29.90',platM:'21.90',platY:'189.00',platEq:'€ 15.75/mo',blkOld:'39.90',blkM:'29.90',blkY:'269.00',blkEq:'€ 22.41/mo'}
};

const PLAN_COPY={
  pt:{
    mo:'/mês',yr:'/ano',eq:'Equivale a ',or:'ou ',
    tabPersonal:'👤 Pessoal (4 Planos)',tabBusiness:'🏢 Empresas & Instituições (4 Planos)',
    cycleM:'Mensal',cycleY:'Anual (até 33% OFF)',
    freeBadge:'GRÁTIS + 7D PRO',freeName:'Free',freeSub:'Ativo no cadastro · Inclui 7 dias do Pro (30.000 ações)',freeQ:'⚡ 15.000 ações/mês (30k nos 7d Pro)',
    freeB:['17 ferramentas nativas permanentes (leitura, busca, PDF/DOCX)','7 dias automáticos do Pro (30.000 ações) ao criar conta','Conexão 1 clique com Antigravity, Claude, Codex e VS Code','Privacidade local e atualização automática segura'],freeCta:'Plano Free Ativo',
    essBadge:'OFERTA LANÇAMENTO',essName:'Essencial',essQ:'⚡ Até 60.000 ações/mês',
    essB:['28 ferramentas (leitura + escrita segura SHA-256)','Terminal PowerShell UTF-8 e gestão de Apps','Até 2 sessões simultâneas no computador','Auto-Offline automático configurável'],essCta:'Assinar Essencial',
    proBadge:'★ MAIS POPULAR',proName:'Pro',proEdu:'🎓 Grátis p/ universidades',proQ:'⚡ Até 100.000 ações/mês',
    proB:['Todas as 39 ferramentas + Modo Turbo UI Booster ⚡','Cliques precisos, preenchimento em lote e controle de tela','Até 4 sessões paralelas + múltiplas pastas','Professores escolas públicas: 50% OFF'],proCta:'Assinar Pro',proEduBtn:'🎓 Educação / Univ. Federal',
    ultBadge:'BOOSTER INTENSIVO ⚡',ultName:'Ultra',ultEdu:'🎓 Estudantes 30% OFF',ultQ:'⚡ Até 350.000 ações/mês',
    ultB:['Tudo do Pro com Modo Turbo em prioridade máxima','3,5× mais ações da IA por mês','Até 12 sessões paralelas + pastas ilimitadas','Booster de Cadastros incluso + execução prioritária mais rápida'],ultCta:'Assinar Ultra',
    bfBadge:'EMPRESA VERIFICADA',bfName:'Empresas Free',bfSub:'Permanente · E-mail corporativo / CNPJ verificado',bfQ:'⚡ 30.000 ações/mês · 20 ferramentas',
    bfB:['20 ferramentas corporativas (6 extras sobre o Free pessoal)','Validação de e-mail corporativo / CNPJ','Política de pastas autorizadas da equipe','Privacidade local e auditoria local'],bfCta:'Verificar Empresa (Grátis)',
    bpBadge:'EMPRESAS · PRIME',bpName:'Empresas Prime',bpSub:'por assento · 7d teste c/ CNPJ/e-mail corp.',bpQ:'⚡ Até 500.000 ações/mês',
    bpB:['Tudo do Ultra + gestão de assentos de equipe','Auditoria multi-dispositivo (SHA-256)','Política corporativa de pastas permitidas','🎓 Grátis p/ Universidades Federais'],bpCta:'Contratar Prime',
    bplBadge:'EMPRESAS · PLATINUM',bplName:'Empresas Platinum',bplSub:'por assento · equipes médias',bplQ:'⚡ Até 750.000 ações/mês',
    bplB:['Tudo do Prime + até 24 sessões paralelas','Gestão avançada de equipes e permissões','Booster corporativo otimizado','Suporte prioritário'],bplCta:'Contratar Platinum',
    bbBadge:'EMPRESAS · BLACK',bbName:'Empresas Black',bbSub:'por assento · escala máxima',bbQ:'⚡ Até 1.200.000 ações/mês',
    bbB:['Tudo do Platinum + até 48 sessões paralelas','Assentos ilimitados + auditoria corporativa total','Booster em prioridade máxima dedicada','SLA dedicado de recuperação'],bbCta:'Contratar Black',
    chkAcquire:'Assinar Plano ',chkSel:'Valor selecionado',chkMonthly:'Mensal',chkAnnual:'Anual',chkCorpTrial:'Testar 7 dias (Empresa verificada)',chkDowngrade:'Downgrade automático para Free garantido ao cancelar.'
  },
  en:{
    mo:'/mo',yr:'/yr',eq:'Equals ',or:'or ',
    tabPersonal:'👤 Personal (4 Plans)',tabBusiness:'🏢 Business & Institutions (4 Plans)',
    cycleM:'Monthly',cycleY:'Annual (up to 33% OFF)',
    freeBadge:'FREE + 7D PRO',freeName:'Free',freeSub:'Active on sign-in · Includes 7-day Pro (30,000 actions)',freeQ:'⚡ 15,000 actions/mo (30k in 7d Pro)',
    freeB:['17 permanent native tools (read, regex search, PDF/DOCX)','Automatic 7-day Pro trial (30,000 actions) on sign-up','1-click connect with Antigravity, Claude, Codex & VS Code','Local privacy & verified auto-updates'],freeCta:'Free Plan Active',
    essBadge:'LAUNCH OFFER',essName:'Essential',essQ:'⚡ Up to 60,000 actions/mo',
    essB:['28 tools (read + SHA-256 surgical write)','Safe UTF-8 PowerShell & App management','Up to 2 concurrent sessions','Configurable Auto-Offline protection'],essCta:'Subscribe Essential',
    proBadge:'★ MOST POPULAR',proName:'Pro',proEdu:'🎓 Free for universities',proQ:'⚡ Up to 100,000 actions/mo',
    proB:['All 39 tools + UI Booster Turbo Mode ⚡','Precision clicks, batch forms & screen control','Up to 4 parallel sessions + multi-folder','Public school teachers: 50% OFF'],proCta:'Subscribe Pro',proEduBtn:'🎓 Education / Federal Univ.',
    ultBadge:'INTENSIVE BOOSTER ⚡',ultName:'Ultra',ultEdu:'🎓 Students 30% OFF',ultQ:'⚡ Up to 350,000 actions/mo',
    ultB:['Everything in Pro with top-priority Turbo Mode','3.5× more monthly AI actions','Up to 12 parallel sessions + unlimited folders','Form Booster included + faster priority execution'],ultCta:'Subscribe Ultra',
    bfBadge:'VERIFIED BUSINESS',bfName:'Business Free',bfSub:'Permanent · Verified corporate email',bfQ:'⚡ 30,000 actions/mo · 20 tools',
    bfB:['20 business tools (6 extra over personal Free)','Corporate domain verification','Team folder allowlist policy','Local privacy & local audit'],bfCta:'Verify Business (Free)',
    bpBadge:'BUSINESS · PRIME',bpName:'Business Prime',bpSub:'per seat · 7d verified corporate trial',bpQ:'⚡ Up to 500,000 actions/mo',
    bpB:['Everything in Ultra + centralized seat management','Multi-device SHA-256 audit receipts','Corporate folder allowlist policy','🎓 Free for Federal Universities'],bpCta:'Get Prime',
    bplBadge:'BUSINESS · PLATINUM',bplName:'Business Platinum',bplSub:'per seat · growing teams',bplQ:'⚡ Up to 750,000 actions/mo',
    bplB:['Everything in Prime + up to 24 parallel sessions','Advanced team roles & permissions','Optimized business Booster','Priority support'],bplCta:'Get Platinum',
    bbBadge:'BUSINESS · BLACK',bbName:'Business Black',bbSub:'per seat · maximum scale',bbQ:'⚡ Up to 1,200,000 actions/mo',
    bbB:['Everything in Platinum + up to 48 parallel sessions','Unlimited seats + full corporate audit','Dedicated top-priority Booster','Dedicated recovery SLA'],bbCta:'Get Black',
    chkAcquire:'Subscribe to ',chkSel:'Selected price',chkMonthly:'Monthly',chkAnnual:'Annual',chkCorpTrial:'Start 7-Day Business Trial',chkDowngrade:'Automatic downgrade to Free guaranteed if canceled.'
  },
  es:{
    mo:'/mes',yr:'/año',eq:'Equivale a ',or:'o ',
    tabPersonal:'👤 Personal (4 Planes)',tabBusiness:'🏢 Empresas e Instituciones (4 Planes)',
    cycleM:'Mensual',cycleY:'Anual (hasta 33% OFF)',
    freeBadge:'GRATIS + 7D PRO',freeName:'Free',freeSub:'Activo al iniciar sesión · Incluye 7 días Pro (30.000 acciones)',freeQ:'⚡ 15.000 acciones/mes (30k en 7d Pro)',
    freeB:['17 herramientas nativas permanentes (lectura, regex, PDF/DOCX)','7 días automáticos de Pro (30.000 acciones) al registrarte','Conexión en 1 clic con Antigravity, Claude, Codex y VS Code','Privacidad local y actualización automática segura'],freeCta:'Plan Free Activo',
    essBadge:'OFERTA LANZAMIENTO',essName:'Esencial',essQ:'⚡ Hasta 60.000 acciones/mes',
    essB:['28 herramientas (lectura + escritura segura SHA-256)','Terminal PowerShell UTF-8 y gestión de Apps','Hasta 2 sesiones simultáneas','Auto-Offline configurable'],essCta:'Suscribir Esencial',
    proBadge:'★ MÁS POPULAR',proName:'Pro',proEdu:'🎓 Gratis p/ universidades',proQ:'⚡ Hasta 100.000 acciones/mes',
    proB:['Las 39 herramientas + Modo Turbo UI Booster ⚡','Clics precisos, formularios en lote y control de pantalla','Hasta 4 sesiones paralelas + múltiples carpetas','Docentes de escuelas públicas: 50% OFF'],proCta:'Suscribir Pro',proEduBtn:'🎓 Educación / Univ. Pública',
    ultBadge:'BOOSTER INTENSIVO ⚡',ultName:'Ultra',ultEdu:'🎓 Estudiantes 30% OFF',ultQ:'⚡ Hasta 350.000 acciones/mes',
    ultB:['Todo lo de Pro con Modo Turbo prioritario','3,5× más acciones de IA por mes','Hasta 12 sesiones paralelas + carpetas ilimitadas','Booster de formularios incluido + ejecución prioritaria más rápida'],ultCta:'Suscribir Ultra',
    bfBadge:'EMPRESA VERIFICADA',bfName:'Empresas Free',bfSub:'Permanente · Correo corporativo verificado',bfQ:'⚡ 30.000 acciones/mes · 20 herramientas',
    bfB:['20 herramientas empresariales (6 extras sobre Free)','Verificación de dominio corporativo','Política de carpetas permitidas del equipo','Privacidad local y auditoría local'],bfCta:'Verificar Empresa (Gratis)',
    bpBadge:'EMPRESAS · PRIME',bpName:'Empresas Prime',bpSub:'por asiento · 7d prueba corporativa',bpQ:'⚡ Hasta 500.000 acciones/mes',
    bpB:['Todo lo de Ultra + gestión de asientos','Auditoría multidispositivo (SHA-256)','Política corporativa de carpetas','🎓 Gratis para Universidades Federales'],bpCta:'Contratar Prime',
    bplBadge:'EMPRESAS · PLATINUM',bplName:'Empresas Platinum',bplSub:'por asiento · equipos medianos',bplQ:'⚡ Hasta 750.000 acciones/mes',
    bplB:['Todo lo de Prime + hasta 24 sesiones paralelas','Gestión avanzada de equipos y permisos','Booster corporativo optimizado','Soporte prioritario'],bplCta:'Contratar Platinum',
    bbBadge:'EMPRESAS · BLACK',bbName:'Empresas Black',bbSub:'por asiento · escala máxima',bbQ:'⚡ Hasta 1.200.000 acciones/mes',
    bbB:['Todo lo de Platinum + hasta 48 sesiones paralelas','Asientos ilimitados + auditoría total','Booster de máxima prioridad','SLA dedicado de recuperación'],bbCta:'Contratar Black',
    chkAcquire:'Suscribir Plan ',chkSel:'Precio seleccionado',chkMonthly:'Mensual',chkAnnual:'Anual',chkCorpTrial:'Probar 7 días (Empresa verificada)',chkDowngrade:'Vuelta automática a Free garantizada al cancelar.'
  },
  fr:{
    mo:'/mois',yr:'/an',eq:'Équivaut à ',or:'ou ',
    tabPersonal:'👤 Personnel (4 Offres)',tabBusiness:'🏢 Entreprises & Institutions (4 Offres)',
    cycleM:'Mensuel',cycleY:'Annuel (jusqu’à -33%)',
    freeBadge:'GRATUIT + 7J PRO',freeName:'Free',freeSub:'Actif dès la connexion · Inclut 7 jours Pro (30 000 actions)',freeQ:'⚡ 15 000 actions/mois (30k pendant 7j Pro)',
    freeB:['17 outils natifs permanents (lecture, regex, PDF/DOCX)','7 jours Pro automatiques (30 000 actions) à l’inscription','Connexion 1 clic avec Antigravity, Claude, Codex et VS Code','Données locales et mises à jour automatiques sécurisées'],freeCta:'Offre Free Active',
    essBadge:'OFFRE DE LANCEMENT',essName:'Essentiel',essQ:'⚡ Jusqu’à 60 000 actions/mois',
    essB:['28 outils (lecture + écriture sécurisée SHA-256)','Terminal PowerShell UTF-8 et gestion d’apps','Jusqu’à 2 sessions simultanées','Auto-Offline configurable'],essCta:'Choisir Essentiel',
    proBadge:'★ PLUS POPULAIRE',proName:'Pro',proEdu:'🎓 Gratuit universités',proQ:'⚡ Jusqu’à 100 000 actions/mois',
    proB:['Les 39 outils + Mode Turbo UI Booster ⚡','Clics précis, saisie en lot et contrôle d’écran','Jusqu’à 4 sessions parallèles + multi-dossiers','Enseignants écoles publiques : -50%'],proCta:'Choisir Pro',proEduBtn:'🎓 Éducation / Université',
    ultBadge:'BOOSTER INTENSIF ⚡',ultName:'Ultra',ultEdu:'🎓 Étudiants -30%',ultQ:'⚡ Jusqu’à 350 000 actions/mois',
    ultB:['Tout le Pro avec Mode Turbo prioritaire','3,5× plus d’actions IA par mois','Jusqu’à 12 sessions parallèles + dossiers illimités','Booster de formulaires inclus + exécution prioritaire plus rapide'],ultCta:'Choisir Ultra',
    bfBadge:'ENTREPRISE VÉRIFIÉE',bfName:'Entreprises Free',bfSub:'Permanent · E-mail professionnel vérifié',bfQ:'⚡ 30 000 actions/mois · 20 outils',
    bfB:['20 outils pro (6 en plus que le Free personnel)','Vérification du domaine professionnel','Politique de dossiers autorisés pour l’équipe','Données locales et audit local'],bfCta:'Vérifier Entreprise (Gratuit)',
    bpBadge:'ENTREPRISES · PRIME',bpName:'Entreprises Prime',bpSub:'par siège · essai 7j pro vérifié',bpQ:'⚡ Jusqu’à 500 000 actions/mois',
    bpB:['Tout Ultra + gestion centralisée des sièges','Audit multi-appareils (SHA-256)','Politique de dossiers d’entreprise','🎓 Gratuit pour Universités Fédérales'],bpCta:'Choisir Prime',
    bplBadge:'ENTREPRISES · PLATINUM',bplName:'Entreprises Platinum',bplSub:'par siège · équipes en croissance',bplQ:'⚡ Jusqu’à 750 000 actions/mois',
    bplB:['Tout Prime + jusqu’à 24 sessions parallèles','Gestion avancée des équipes et droits','Booster entreprise optimisé','Support prioritaire'],bplCta:'Choisir Platinum',
    bbBadge:'ENTREPRISES · BLACK',bbName:'Entreprises Black',bbSub:'par siège · échelle maximale',bbQ:'⚡ Jusqu’à 1 200 000 actions/mois',
    bbB:['Tout Platinum + jusqu’à 48 sessions parallèles','Sièges illimités + audit complet','Booster priorité maximale dédiée','SLA de récupération dédié'],bbCta:'Choisir Black',
    chkAcquire:'Souscrire à ',chkSel:'Tarif sélectionné',chkMonthly:'Mensuel',chkAnnual:'Annuel',chkCorpTrial:'Essai 7 jours (Entreprise vérifiée)',chkDowngrade:'Retour automatique vers Free garanti en cas d’annulation.'
  }
};

function getPlanCopy(){ return PLAN_COPY[currentLang]||PLAN_COPY.en; }

function paintCheckout(){
  const m=PLAN_DATA[market]||PLAN_DATA.BR;
  const c=getPlanCopy();
  const isCorp=chkPlan.startsWith('business');
  const map={
    essential:{label:c.essName,month:m.sym+m.essM+c.mo,year:m.sym+m.essY+c.yr+' ('+m.essEq+')',ops:c.essQ},
    pro:{label:c.proName,month:m.sym+m.proM+c.mo,year:m.sym+m.proY+c.yr+' ('+m.proEq+')',ops:c.proQ},
    ultra:{label:c.ultName,month:m.sym+m.ultM+c.mo,year:m.sym+m.ultY+c.yr+' ('+m.ultEq+')',ops:c.ultQ},
    business_free:{label:c.bfName,month:m.sym+'0',year:m.sym+'0',ops:c.bfQ},
    business:{label:c.bpName,month:m.sym+m.bizM+c.mo,year:m.sym+m.bizY+c.yr+' ('+m.bizEq+')',ops:c.bpQ},
    business_platinum:{label:c.bplName,month:m.sym+m.platM+c.mo,year:m.sym+m.platY+c.yr+' ('+m.platEq+')',ops:c.bplQ},
    business_black:{label:c.bbName,month:m.sym+m.blkM+c.mo,year:m.sym+m.blkY+c.yr+' ('+m.blkEq+')',ops:c.bbQ}
  };
  const info=map[chkPlan]||map.pro;
  $('chkTitle').textContent=c.chkAcquire+info.label;
  $('chkSummary').textContent=info.ops;
  $('chkBillMonth').textContent=c.chkMonthly;
  $('chkBillYear').textContent=c.cycleY;
  $('chkBillMonth').classList.toggle('primary',chkCycle==='month');
  $('chkBillYear').classList.toggle('primary',chkCycle==='year');
  if($('chkCorpBox')) $('chkCorpBox').classList.toggle('hidden',!isCorp);
  if($('btnStartTrial')){
    $('btnStartTrial').classList.toggle('hidden',!isCorp);
    $('btnStartTrial').textContent=chkPlan==='business_free'?c.bfCta:c.chkCorpTrial;
  }
  if($('btnProceedCheckout')) $('btnProceedCheckout').classList.toggle('hidden',chkPlan==='business_free');
  $('chkPriceBox').textContent=c.chkSel+' ('+(chkCycle==='year'?c.chkAnnual:c.chkMonthly)+'): '+(chkCycle==='year'?info.year:info.month);
}
function syncCheckoutPaymentMethods(){
  const sel=$('chkPayMethod');
  if(!sel) return;
  const opts=(market==='BR')
    ? [
        {v:'pix',t:'⚡ Pix Direto (0% taxa · Instantâneo · Brasil)'},
        {v:'card',t:'💳 Cartão de Crédito (Stripe · assinatura segura)'},
        {v:'paypal_card',t:'💳 PayPal / Cartão internacional (Visa, Master, Amex)'},
        {v:'wise',t:'🌍 Wise (@isaiasm204 · Transferência Internacional)'}
      ]
    : (market==='EUR_ZONE')
      ? [
          {v:'sepa',t:'🇪🇺 SEPA Instant / EPC QR + IBAN Wise (0% fee · Europe)'},
          {v:'wise',t:'⚡ Wise Pay Link (@isaiasm204 · QR + Instant)'},
          {v:'paypal_card',t:'💳 Credit / Debit Card or PayPal (Visa, Mastercard, Amex)'}
        ]
      : [
          {v:'wise',t:'⚡ Wise (@isaiasm204) / US Local ACH (0% receive fee)'},
          {v:'paypal_card',t:'💳 International Card / PayPal (Visa, Mastercard, Amex)'}
        ];
  const cur=sel.value;
  sel.replaceChildren(...opts.map(o=>{
    const el=document.createElement('option');el.value=o.v;el.textContent=o.t;return el;
  }));
  if(opts.some(o=>o.v===cur)) sel.value=cur;
}
function openCheckout(planId){
  chkPlan=planId;chkCycle=planCycle||'month';
  syncCheckoutPaymentMethods();
  $('chkResult').className='note';
  $('chkResult').textContent=getPlanCopy().chkDowngrade;
  paintCheckout();
  $('checkoutModal').classList.remove('hidden');
}

let _planFxRaf=0;
function stopPlanCrownFx(){ if(_planFxRaf){ cancelAnimationFrame(_planFxRaf); _planFxRaf=0; } }
function startPlanCrownFx(){
  stopPlanCrownFx();
  const stages=Array.from(document.querySelectorAll('.plan-crown-canvas')).map(cv=>{
    const kind=cv.dataset.fx||'gold';
    const ctx=cv.getContext('2d');
    const W=cv.width, H=cv.height;
    const pts=Array.from({length:kind==='emerald'?26:22},()=>({
      x:W*0.2+Math.random()*W*0.6,
      y:kind==='emerald'?(H*0.85-Math.random()*H*0.3):(H*0.2+Math.random()*H*0.6),
      vx:(Math.random()-0.5)*(kind==='emerald'?0.55:1.15),
      vy:kind==='emerald'?(-0.65-Math.random()*1.15):(-0.35-Math.random()*0.85),
      r:kind==='emerald'?(2.2+Math.random()*3.8):(1.1+Math.random()*2.1),
      life:Math.random()
    }));
    return {cv,ctx,W,H,kind,pts};
  });
  if(!stages.length) return;
  function tick(){
    for(const st of stages){
      const {ctx,W,H,kind,pts}=st;
      ctx.clearRect(0,0,W,H);
      for(const p of pts){
        p.x+=p.vx; p.y+=p.vy; p.life-=kind==='emerald'?0.022:0.026;
        if(p.life<=0 || p.y<2){
          p.x=W*0.22+Math.random()*W*0.56;
          p.y=kind==='emerald'?(H*0.88):(H*0.42+Math.random()*H*0.35);
          p.vx=(Math.random()-0.5)*(kind==='emerald'?0.65:1.3);
          p.vy=kind==='emerald'?(-0.7-Math.random()*1.2):(-0.35-Math.random()*0.95);
          p.life=0.85+Math.random()*0.35;
        }
        const a=Math.max(0,Math.min(1,p.life));
        if(kind==='emerald'){
          const g=ctx.createRadialGradient(p.x,p.y,0,p.x,p.y,p.r*2.4);
          g.addColorStop(0,`rgba(220,252,231,${(a*0.92).toFixed(2)})`);
          g.addColorStop(0.45,`rgba(74,222,128,${(a*0.72).toFixed(2)})`);
          g.addColorStop(1,'rgba(16,185,129,0)');
          ctx.fillStyle=g;
          ctx.beginPath();ctx.arc(p.x,p.y,p.r*2.4,0,Math.PI*2);ctx.fill();
        }else{
          ctx.fillStyle=`rgba(254,240,138,${(a*0.95).toFixed(2)})`;
          ctx.beginPath();ctx.arc(p.x,p.y,p.r,0,Math.PI*2);ctx.fill();
          if(p.r>2.1){
            ctx.strokeStyle=`rgba(253,224,71,${(a*0.75).toFixed(2)})`;
            ctx.lineWidth=1;
            ctx.beginPath();ctx.moveTo(p.x-4,p.y);ctx.lineTo(p.x+4,p.y);ctx.moveTo(p.x,p.y-4);ctx.lineTo(p.x,p.y+4);ctx.stroke();
          }
        }
      }
    }
    _planFxRaf=requestAnimationFrame(tick);
  }
  _planFxRaf=requestAnimationFrame(tick);
}

function makeCrownHtml(kind){
  if(kind==='gold'){
    return `<div class="plan-crown-stage is-gold" aria-hidden="true"><canvas class="plan-crown-canvas" data-fx="gold" width="186" height="86"></canvas><svg class="plan-crown-svg" viewBox="0 0 72 52"><defs><linearGradient id="cgGold" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#fff8d6"/><stop offset="45%" stop-color="#f5c953"/><stop offset="100%" stop-color="#a67218"/></linearGradient></defs><path d="M10 42 L6 16 L24 27 L36 7 L48 27 L66 16 L62 42 Z" fill="url(#cgGold)" stroke="#fef08a" stroke-width="1.6" stroke-linejoin="round"/><rect x="10" y="40" width="52" height="7" rx="3.2" fill="url(#cgGold)" stroke="#fef08a" stroke-width="1.2"/><circle cx="36" cy="27" r="3.4" fill="#fffbeb"/><circle cx="20" cy="31" r="2.2" fill="#fde047"/><circle cx="52" cy="31" r="2.2" fill="#fde047"/><circle cx="36" cy="6" r="2.6" fill="#fffbeb"/><circle cx="6" cy="15" r="2.2" fill="#fde047"/><circle cx="66" cy="15" r="2.2" fill="#fde047"/></svg></div>`;
  }
  if(kind==='emerald'){
    return `<div class="plan-crown-stage is-emerald" aria-hidden="true"><canvas class="plan-crown-canvas" data-fx="emerald" width="186" height="86"></canvas><svg class="plan-crown-svg" viewBox="0 0 72 52"><defs><linearGradient id="cgEm" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ecfccb"/><stop offset="45%" stop-color="#86efac"/><stop offset="100%" stop-color="#16a34a"/></linearGradient></defs><path d="M10 42 L6 16 L24 27 L36 7 L48 27 L66 16 L62 42 Z" fill="url(#cgEm)" stroke="#dcfce7" stroke-width="1.6" stroke-linejoin="round"/><rect x="10" y="40" width="52" height="7" rx="3.2" fill="url(#cgEm)" stroke="#dcfce7" stroke-width="1.2"/><circle cx="36" cy="27" r="3.4" fill="#f0fdf4"/><circle cx="20" cy="31" r="2.2" fill="#bbf7d0"/><circle cx="52" cy="31" r="2.2" fill="#bbf7d0"/><circle cx="36" cy="6" r="2.6" fill="#f0fdf4"/><circle cx="6" cy="15" r="2.2" fill="#bbf7d0"/><circle cx="66" cy="15" r="2.2" fill="#bbf7d0"/></svg></div>`;
  }
  return '';
}

function renderPlans(){
  if(!geoMarketLocked) market=detectAutoMarket(currentLang);  // currency follows the verified country, never the UI language
  const m=PLAN_DATA[market]||PLAN_DATA.BR;
  const c=getPlanCopy();
  const isYear=(planCycle==='year');
  if($('btnTabPersonal')) $('btnTabPersonal').textContent=c.tabPersonal;
  if($('btnTabBusiness')) $('btnTabBusiness').textContent=c.tabBusiness;
  if($('btnCycleMonth')) $('btnCycleMonth').textContent=c.cycleM;
  if($('btnCycleYear')) $('btnCycleYear').textContent=c.cycleY;

  const personalItems=[
    {id:'free',cls:'plan-free',crown:'',badge:c.freeBadge,badgeCls:'b-free',name:c.freeName,price:m.sym+'0',strike:'',sub:c.freeSub,quota:c.freeQ,bullets:c.freeB,feat:false,cta:c.freeCta,eduBtn:false},
    {id:'essential',cls:'plan-essential',crown:'',badge:c.essBadge,badgeCls:'b-essential',name:c.essName,price:isYear?(m.sym+m.essY+c.yr):(m.sym+m.essM+c.mo),strike:isYear?'':(m.sym+m.essOld),sub:isYear?(c.eq+m.essEq):(c.or+m.sym+m.essY+c.yr+' ('+m.essEq+')'),quota:c.essQ,bullets:c.essB,feat:false,cta:c.essCta,eduBtn:false},
    {id:'pro',cls:'plan-pro',crown:'gold',badge:c.proBadge,badgeCls:'b-pro',name:c.proName,price:isYear?(m.sym+m.proY+c.yr):(m.sym+m.proM+c.mo),strike:isYear?'':(m.sym+m.proOld),sub:isYear?(c.eq+m.proEq+' · '+c.proEdu):(c.or+m.sym+m.proY+c.yr+' · '+c.proEdu),quota:c.proQ,bullets:c.proB,feat:true,cta:c.proCta,eduBtn:true},
    {id:'ultra',cls:'plan-ultra',crown:'emerald',badge:c.ultBadge,badgeCls:'b-ultra',name:c.ultName,price:isYear?(m.sym+m.ultY+c.yr):(m.sym+m.ultM+c.mo),strike:isYear?'':(m.sym+m.ultOld),sub:isYear?(c.eq+m.ultEq+' · '+c.ultEdu):(c.ultEdu+' ('+m.sym+m.ultEdu+c.mo+')'),quota:c.ultQ,bullets:c.ultB,feat:false,cta:c.ultCta,eduBtn:true}
  ];
  const businessItems=[
    {id:'business_free',cls:'plan-free',crown:'',badge:c.bfBadge,badgeCls:'b-free',name:c.bfName,price:m.sym+'0',strike:'',sub:c.bfSub,quota:c.bfQ,bullets:c.bfB,feat:false,cta:c.bfCta,eduBtn:false},
    {id:'business',cls:'plan-business',crown:'gold',badge:c.bpBadge,badgeCls:'b-business',name:c.bpName,price:isYear?(m.sym+m.bizY+c.yr):(m.sym+m.bizM+c.mo),strike:isYear?'':(m.sym+m.bizOld),sub:isYear?(c.eq+m.bizEq):c.bpSub,quota:c.bpQ,bullets:c.bpB,feat:true,cta:c.bpCta,eduBtn:false},
    {id:'business_platinum',cls:'plan-platinum',crown:'',badge:c.bplBadge,badgeCls:'b-platinum',name:c.bplName,price:isYear?(m.sym+m.platY+c.yr):(m.sym+m.platM+c.mo),strike:isYear?'':(m.sym+m.platOld),sub:isYear?(c.eq+m.platEq):c.bplSub,quota:c.bplQ,bullets:c.bplB,feat:false,cta:c.bplCta,eduBtn:false},
    {id:'business_black',cls:'plan-black',crown:'emerald',badge:c.bbBadge,badgeCls:'b-black',name:c.bbName,price:isYear?(m.sym+m.blkY+c.yr):(m.sym+m.blkM+c.mo),strike:isYear?'':(m.sym+m.blkOld),sub:isYear?(c.eq+m.blkEq):c.bbSub,quota:c.bbQ,bullets:c.bbB,feat:false,cta:c.bbCta,eduBtn:false}
  ];
  const educationItems=[
    {id:'edu_student',cls:'plan-free',crown:'',badge:'🎓 ESTUDANTES · 100% GRÁTIS',badgeCls:'b-free',name:'Estudante (Pro Grátis)',price:m.sym+'0',strike:m.sym+m.proM+c.mo,sub:'E-mail institucional (.edu, .edu.br, @universidade) · + 30% OFF no Ultra',quota:'⚡ 100.000 ações/mês (Plano Pro)',bullets:['Todas as 39 ferramentas MCP + Modo Turbo UI Booster','30% OFF garantido caso queira fazer upgrade para Ultra','Até 4 sessões paralelas + múltiplas pastas','Renovação automática anual com validação local'],feat:false,cta:'🎓 Verificar E-mail de Estudante',eduAction:true},
    {id:'edu_teacher',cls:'plan-pro',crown:'gold',badge:'🎓 PROFESSORES · REDE PÚBLICA',badgeCls:'b-pro',name:'Professor & Turmas',price:m.sym+'0',strike:m.sym+m.proM+c.mo,sub:'Pro 100% Grátis + Painel de Turmas (até 3×30 alunos) + 50% OFF em upgrades',quota:'⚡ 100.000 ações/mês + 30 assentos/turma',bullets:['Criação de até 3 turmas com pasta compartilhada e presença Online','Convite HMAC seguro para alunos + revogação em 1 clique','50% OFF vitalício em planos superiores para rede pública','Compatível com BR (.gov.br/.edu.br), FR (ac-*), ES (educa.*) e EUA (.edu)'],feat:true,cta:'🎓 Verificar E-mail Docente',eduAction:true},
    {id:'edu_federal',cls:'plan-black',crown:'emerald',badge:'🏛️ UNIVERSIDADES FEDERAIS & IFs',badgeCls:'b-black',name:'Institucional (Empresas Prime)',price:m.sym+'0',strike:m.sym+m.bizM+c.mo,sub:'Acesso institucional gratuito para laboratórios, pesquisa e extensão',quota:'⚡ Até 500.000 ações/mês por assento',bullets:['Tudo do Empresas Prime + gestão centralizada de laboratórios','Auditoria multi-dispositivo SHA-256 + encadeamento de PCs','Política institucional de pastas permitidas com privacidade local','Suporte dedicado para projetos acadêmicos e pesquisa (SINAPAD / IFs)'],feat:false,cta:'🏛️ Validar Instituição Federal',eduAction:true}
  ];
  const items=(planTab==='business')?businessItems:((planTab==='education')?educationItems:personalItems);
  $('planCards').style.gridTemplateColumns=(planTab==='education')?'repeat(3,minmax(0,1fr))':'repeat(4,minmax(0,1fr))';
  $('planCards').replaceChildren(...items.map((p,colIdx)=>{
    const card=document.createElement('div');
    const curEd=(currentState&&currentState.status&&currentState.status.edition)||'local_free';
    const edMap={free:'local_free',edu_federal:'edu_federal_institution'};
    const isCur=(edMap[p.id]||p.id)===curEd;
    card.className='plan '+p.cls+(p.feat?' featured':'')+(isCur?' plan-current':'');
    if(isCur) card.dataset.current='1';
    card.style.animationDelay=(colIdx*55)+'ms';
    card.dataset.colIdx=String(colIdx+1);
    card.addEventListener('mousemove',ev=>{
      const r=card.getBoundingClientRect();
      card.style.setProperty('--mx',((ev.clientX-r.left)/r.width*100).toFixed(1)+'%');
      card.style.setProperty('--my',((ev.clientY-r.top)/r.height*100).toFixed(1)+'%');
    });
    card.addEventListener('mouseenter',()=>highlightCompareCol(colIdx+1));
    card.addEventListener('mouseleave',()=>highlightCompareCol(-1));
    const top=document.createElement('div');
    top.style.display='flex';top.style.flexDirection='column';top.style.gap='10px';top.style.flex='1';
    const b1=(p.bullets||[]).slice(0,2).map(b=>`<li>${b}</li>`).join('');
    const b2=(p.bullets||[]).slice(2).map(b=>`<li>${b}</li>`).join('');
    const strikeHtml=p.strike?`<span class="plan-strike">${p.strike}</span>`:'';
    top.innerHTML=`${makeCrownHtml(p.crown)}<div class="plan-head-box"><span class="plan-badge ${p.badgeCls}">${p.badge}</span><strong class="plan-name">${p.name}</strong><div class="price-row"><div class="price">${p.price}</div>${strikeHtml}</div><div class="subprice">${p.sub}</div><div class="plan-quota-pill">${p.quota}</div></div><div class="plan-cols-2"><div class="plan-sec"><div class="plan-sec-lbl">Ferramentas &amp; Recursos</div><ul class="plan-check-list">${b1}</ul></div><div class="plan-sec"><div class="plan-sec-lbl">Capacidade &amp; Segurança</div><ul class="plan-check-list">${b2}</ul></div></div>`;
    const act=document.createElement('div');act.className='plan-cta-wrap';
    const btn=document.createElement('button');btn.type='button';btn.className='plan-cta-pill'+(p.feat?' is-gold':'');btn.textContent=p.cta;
    btn.dataset.selectPlan=p.id;
    if(isCur){btn.textContent='✓ Plano ativo';btn.classList.add('is-current');btn.disabled=(p.id!=='free');}
    else if(p.id==='free'){btn.textContent='Free · grátis para sempre';}
    btn.addEventListener('click',()=>{
      if(p.eduAction){setEduVisibility(true);showView('education');}
      else if(p.id==='free'){showView('overview');}
      else{openCheckout(p.id);}
    });
    act.append(btn);
    if(p.eduBtn){
      const eb=document.createElement('button');eb.type='button';eb.className='plan-cta-pill is-edu';eb.textContent=c.proEduBtn;
      eb.addEventListener('click',()=>{setEduVisibility(true);showView('education');});
      act.append(eb);
    }
    card.append(top,act);
    return card;
  }));
  const cmpBox=$('planCompareBox');
  if(cmpBox){
    if(planTab==='personal'){
      cmpBox.innerHTML=`<table class="plan-compare"><thead><tr><th>Divisão / Recurso</th><th>Free</th><th>Essencial</th><th>Pro 👑</th><th>Ultra 👑</th></tr></thead><tbody><tr><td><strong>Ferramentas MCP</strong></td><td>17 (39 nos 7d)</td><td>28</td><td>39 (Completo)</td><td>39 (Prioridade + execução mais rápida)</td></tr><tr><td><strong>Ações da IA / mês</strong></td><td>15.000 (30k 7d)</td><td>60.000</td><td>100.000</td><td>350.000</td></tr><tr><td><strong>Sessões Paralelas</strong></td><td>1</td><td>2</td><td>4</td><td>12</td></tr><tr><td><strong>Tela Ao Vivo + Clipboard + UIA</strong></td><td>7 dias grátis</td><td>Escrita + Terminal</td><td>✓ Completo</td><td>✓ Prioridade Máx.</td></tr><tr><td><strong>⚡ Booster Cadastros Ultrarrápido</strong></td><td>7 dias grátis</td><td>Não disponível</td><td>+R$ 9,90 / $2.90</td><td>✓ Incluso</td></tr><tr><td><strong>Encadear Dispositivos</strong></td><td>Local + LAN</td><td>Local + LAN</td><td>Multi-PC</td><td>Ilimitado</td></tr></tbody></table>`;
    }else if(planTab==='business'){
      cmpBox.innerHTML=`<table class="plan-compare"><thead><tr><th>Divisão / Recurso</th><th>Empresas Free</th><th>Prime 👑</th><th>Platinum</th><th>Black 👑</th></tr></thead><tbody><tr><td><strong>Ferramentas MCP</strong></td><td>20</td><td>39 + Equipe</td><td>39 + Equipe</td><td>39 + Dedicado</td></tr><tr><td><strong>Ações da IA / mês</strong></td><td>30.000</td><td>500.000</td><td>750.000</td><td>1.200.000</td></tr><tr><td><strong>Sessões Paralelas</strong></td><td>2</td><td>12</td><td>24</td><td>48</td></tr><tr><td><strong>⚡ Booster Cadastros Ultrarrápido</strong></td><td>7 dias grátis</td><td>+R$ 9,90 / $2.90</td><td>+R$ 9,90 / $2.90</td><td>+R$ 9,90 / $2.90</td></tr><tr><td><strong>Auditoria Multi-PC</strong></td><td>Local</td><td>SHA-256 Equipe</td><td>Avançada</td><td>Corporativa Total</td></tr><tr><td><strong>Validação CNPJ / Domínio</strong></td><td>✓ Obrigatório</td><td>✓ 7d Teste</td><td>✓ 7d Teste</td><td>✓ SLA Dedicado</td></tr></tbody></table>`;
    }else{
      cmpBox.innerHTML=`<table class="plan-compare"><thead><tr><th>Benefício Educacional</th><th>Estudantes</th><th>Professores 👑</th><th>Universidades Federais 👑</th></tr></thead><tbody><tr><td><strong>Plano Liberado</strong></td><td>Pro (100% Grátis)</td><td>Pro + Painel Turmas (Grátis)</td><td>Empresas Prime (100% Grátis)</td></tr><tr><td><strong>Desconto em Upgrades</strong></td><td>30% OFF no Ultra</td><td>50% OFF vitalício</td><td>Institucional Grátis</td></tr><tr><td><strong>Validação</strong></td><td>E-mail .edu / .edu.br</td><td>E-mail institucional docente</td><td>Domínio federal / IF</td></tr></tbody></table>`;
    }
  }
  document.querySelectorAll('[data-plan-tab]').forEach(b=>b.classList.toggle('active',b.dataset.planTab===planTab));
  document.querySelectorAll('[data-plan-cycle]').forEach(b=>b.classList.toggle('active',b.dataset.planCycle===planCycle));
  renderModularAddons();
  startPlanCrownFx();
}

const MOD_ADDONS_CATALOG=[
  {id:'booster_turbo_forms',type:'toggle',max:1,name:'Booster Turbo & Cadastros',desc:'Preenchimentos precisos e ágeis de cadastros (Store, e-mail, SaaS e formulários web) + Warm UIA v2 (1,8 ms) em modo seguro*, sob sua ordem direta. Liberado no teste de 7 dias; após o teste, a partir do Pro. Incluso no plano Ultra.',prices:{BR:9.90,US:2.90,EUR_ZONE:2.70},unit:'/mês',bizOnly:false},
  {id:'extra_actions',type:'count',max:2,name:'Pacote +100k Ações da IA',desc:'Adiciona 100k ações no saldo compartilhado da conta (Essencial e Pro: até 1× · Ultra: até 2× · válido por 30 dias ou recorrente junto ao plano).',prices:{BR:7.90,US:2.50,EUR_ZONE:2.30},unit:'/30d',bizOnly:false},
  {id:'extra_pc',type:'count',max:2,name:'+1 PC na Malha (Device Mesh)',desc:'Encadeia outro computador Windows via chave HMAC compartilhando o mesmo saldo do plano (Pro: +1 PC · Ultra: +2 PCs).',prices:{BR:6.90,US:1.90,EUR_ZONE:1.80},unit:'/mês',bizOnly:false},
  {id:'extra_seat',type:'count',max:50,name:'+1 Assento Extra de Equipe',desc:'Expanda sua equipe corporativa sob medida acompanhando a vigência do plano Empresas.',prices:{BR:12.90,US:3.90,EUR_ZONE:3.60},unit:'/mês',bizOnly:true}
];
const modAddonState={booster_turbo_forms:0,extra_actions:0,extra_pc:0,extra_seat:0};
function fmtMoney(val,mkt){
  const sym=(PLAN_DATA[mkt]||PLAN_DATA.BR).sym;
  return sym+(mkt==='BR'?val.toFixed(2).replace('.',','):val.toFixed(2));
}
function renderModularAddons(){
  const grid=$('modAddonsGrid');
  if(!grid) return;
  const mkt=market||'BR';
  const visibleAddons=MOD_ADDONS_CATALOG.filter(a=>!a.bizOnly || planTab==='business');
  grid.replaceChildren(...visibleAddons.map(a=>{
    const qty=modAddonState[a.id]||0;
    const unitPrice=a.prices[mkt]??a.prices.BR;
    const card=document.createElement('div');
    card.className='mod-card'+(qty>0?' is-on':'');
    card.dataset.addonId=a.id;
    const top=document.createElement('div');
    top.innerHTML=`<div class="mod-card-top"><span class="mod-card-name">${a.name}</span><span class="mod-card-price">${fmtMoney(unitPrice,mkt)} ${a.unit}</span></div><div class="mod-card-desc">${a.desc}</div>`;
    const ctrl=document.createElement('div');ctrl.className='mod-ctrl';
    if(a.type==='count'){
      const lbl=document.createElement('span');lbl.style.fontSize='11px';lbl.style.color='#cbd5e1';lbl.textContent='Quantidade';
      const sw=document.createElement('div');sw.className='mod-step-wrap';
      const bMin=document.createElement('button');bMin.type='button';bMin.className='mod-step-btn';bMin.textContent='−';bMin.dataset.addonDec=a.id;
      const val=document.createElement('span');val.className='mod-step-val';val.textContent=String(qty);
      const bMax=document.createElement('button');bMax.type='button';bMax.className='mod-step-btn';bMax.textContent='+';bMax.dataset.addonInc=a.id;
      bMin.addEventListener('click',()=>{modAddonState[a.id]=Math.max(0,(modAddonState[a.id]||0)-1);renderModularAddons();});
      bMax.addEventListener('click',()=>{modAddonState[a.id]=Math.min(a.max,(modAddonState[a.id]||0)+1);renderModularAddons();});
      sw.append(bMin,val,bMax);
      ctrl.append(lbl,sw);
    }else{
      const lbl=document.createElement('span');lbl.style.fontSize='11px';lbl.style.color='#cbd5e1';lbl.textContent=qty?'Incluído no pacote':'Opcional';
      const bt=document.createElement('button');bt.type='button';bt.className='mod-toggle-btn'+(qty?' on':'');bt.textContent=qty?'✓ Ativado':'+ Adicionar';bt.dataset.addonToggle=a.id;
      bt.addEventListener('click',()=>{modAddonState[a.id]=qty?0:1;renderModularAddons();});
      ctrl.append(lbl,bt);
    }
    card.append(top,ctrl);
    return card;
  }));
  let monthlySum=0, onceSum=0;
  const picked=[];
  for(const a of MOD_ADDONS_CATALOG){
    const qty=modAddonState[a.id]||0;
    if(!qty) continue;
    const p=(a.prices[mkt]??a.prices.BR)*qty;
    if(a.unit==='avulso') onceSum+=p; else monthlySum+=p;
    picked.push(a.type==='count'?(qty+'× '+a.name):a.name);
  }
  const parts=[];
  if(monthlySum>0) parts.push(fmtMoney(monthlySum,mkt)+'/mês');
  if(onceSum>0) parts.push(fmtMoney(onceSum,mkt)+' avulso');
  $('modTotalVal').textContent=parts.length?parts.join(' + '):(fmtMoney(0,mkt)+' / mês');
  $('modSummaryTxt').textContent=picked.length?('Selecionados: '+picked.join(' · ')+' · Cada um é uma cobrança mensal própria. Cancelar o plano cancela todos.'):'Selecione um ou mais complementos acima para simular o valor (*modo seguro · pro-rata em planos anuais).';
}
if($('btnResetAddons')) $('btnResetAddons').addEventListener('click',()=>{
  Object.keys(modAddonState).forEach(k=>modAddonState[k]=0);
  renderModularAddons();
});
let addonWait=0;
// Depois de mostrar os links, olha a cada minuto (por 30 min) se o pagamento chegou.
async function waitAddons(links,note){
  const mine=++addonWait, count=inf=>Object.fromEntries((inf.addons||[]).map(a=>a.id).map(id=>[id,(inf.addons||[]).filter(a=>a.id===id).reduce((n,a)=>n+a.qty,0)]));
  let before; try{before=count(await api('plan/info'));}catch(_){return;}
  for(let i=0;i<30;i++){
    await new Promise(r=>setTimeout(r,61000));
    if(mine!==addonWait) return;
    try{
      const now=count(await api('plan/info')), done=links.filter(l=>(now[l.id]||0)>(before[l.id]||0));
      if(done.length){note.textContent='✓ Pagamento recebido. Liberado: '+done.map(l=>MOD_ADDONS_CATALOG.find(a=>a.id===l.id).name).join(' · ');return;}
    }catch(_){}
  }
}
if($('btnCheckoutAddons')) $('btnCheckoutAddons').addEventListener('click',()=>{
  const mkt=market||'BR';
  const picked=MOD_ADDONS_CATALOG.filter(a=>(modAddonState[a.id]||0)>0);
  if(!picked.length){
    $('modSummaryTxt').textContent='Marque ao menos 1 complemento acima antes de continuar.';
    return;
  }
  const note=$('modSummaryTxt');
  api('plan/checkout-addons',{addons:modAddonState}).then(r=>{
    const names=Object.fromEntries(MOD_ADDONS_CATALOG.map(a=>[a.id,a.name]));
    note.replaceChildren('Pague com o mesmo e-mail do plano ('+r.account+'). O app libera sozinho depois do pagamento. ',...r.links.flatMap(l=>{
      const a=document.createElement('a');a.href=l.url;a.target='_blank';a.rel='noopener';a.className='btn primary';a.style.cssText='text-decoration:none;display:inline-block;margin:4px 4px 4px 0';a.textContent='Pagar '+names[l.id]+' →';
      // Só o assento tem quantidade na página de pagamento; os outros são um pagamento por unidade.
      return [a,l.qty<2?' ':l.id==='extra_seat'?' (na página de pagamento, escolha a quantidade '+l.qty+') ':' (abra e pague '+l.qty+' vezes, uma por unidade) '];
    }));
    waitAddons(r.links,note);
  }).catch(e=>{note.textContent=e.message;});
});

function highlightCompareCol(col){
  document.querySelectorAll('#planCompareBox .plan-compare tr').forEach(tr=>{
    Array.from(tr.children).forEach((cell,i)=>{
      cell.classList.toggle('col-hi', col>0 && i===col);
    });
  });
}

async function refresh(){
  try{
    const d=await api('status');
    currentState=d;
    try{ if($('view-plans') && !$('view-plans').classList.contains('hidden')) renderPlans(); }catch(e){}
    allTools=d.tools||[];
    const st=d.status||{};
    const ok=!!st.read_authorized;
    const edLabels={owner_full:'Owner Full',local_free:'Free',essential:'Essencial',pro:'Pro',edu_student:'Estudante · Pro',edu_teacher:'Professor · Pro',edu_classroom_seat:'Turma · Pro',edu_federal_institution:'Univ. Federal · Prime',ultra:'Ultra',business_free:'Empresas Free',business:'Empresas Prime',business_platinum:'Empresas Platinum',business_black:'Empresas Black'};
    const _paid=!['local_free','owner_full',undefined,null,''].includes(st.edition);
    const edHuman=(edLabels[st.edition]||(st.edition||'Free'));
    if(String(st.edition||'').startsWith('edu_')||st.edition==='owner_full'||String(st.edition||'').startsWith('business')) setEduVisibility(true);
    if($('brandPlanBadge')) $('brandPlanBadge').textContent=edHuman;
    ['brandPlanBadge','planLabelChip','kEdition'].forEach(i=>{const e=$(i); if(e){e.classList.remove('plan-ic-crown','plan-ic-free'); e.classList.add(_paid||st.edition==='owner_full'?'plan-ic-crown':'plan-ic-free');}});
    const isTrulyOnline=ok && _lastSessionOnline;
    $('planLabelChip').textContent=isTrulyOnline?('Online · '+edHuman):('Offline · '+edHuman);
    if($('topOnlineDot')) $('topOnlineDot').className='presence-dot'+(isTrulyOnline?' on':'');
    if($('devOnlinePill')){
      $('devOnlinePill').textContent=isTrulyOnline?'● Online':'● Offline (Pausado)';
      $('devOnlinePill').style.color=isTrulyOnline?'#34d399':'#fca5a5';
    }
    $('verifiedTick').style.display=isTrulyOnline?'inline-flex':'none';
    $('kEdition').textContent=edHuman;
    $('kTools').textContent=(st.write_authorized?39:17)+' / 39';
    $('kScopes').textContent=(st.scopes||[]).join(', ')||'nenhum';
    $('kRoots').textContent=String(st.roots_count||0);
    $('kPersist').textContent=st.rolling_daily_hours?('Persistência '+st.rolling_daily_hours+'h'):'Consentimento local';
    const au=st.auto_update||{};
    const tsRef=au.last_applied_at||au.last_check_at||0;
    const tx=(typeof I18N_EXTRA!=='undefined' && I18N_EXTRA[currentLang])||null;
    const loc=tx?tx.loc:'pt-BR';
    const fmtDate=tsRef?new Date(tsRef*1000).toLocaleDateString(loc,{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}):(tx?tx.now:new Date().toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}));
    const fmtShort=tsRef?new Date(tsRef*1000).toLocaleDateString(loc,{day:'2-digit',month:'2-digit'}):(tx?tx.now:'hoje');
    $('kUpdate').textContent=tx?tx.autoOn:'Automático ON';
    $('kUpdateSub').textContent=(tx?tx.lastUpdate:'Última atualização')+': '+fmtShort;
    if($('autoSwitchLabel')) $('autoSwitchLabel').textContent='● '+(tx?tx.autoOn:'Ativo (Automático)');
    const updSummary=(tx?tx.lastUpdate:'Última atualização')+': '+fmtDate;
    $('updateDateLine').textContent=updSummary;
    if($('settingsUpdateDate')) $('settingsUpdateDate').textContent=updSummary;
    if(au.staged_version && au.staged_version!=='__VERSION__'){
      $('btnInstallUpdate').classList.remove('hidden');
      $('btnInstallUpdate').textContent='⬇ '+(tx?tx.installNow:'Instalar atualização agora')+' (v'+au.staged_version+')';
    }else{
      $('btnInstallUpdate').classList.add('hidden');
    }
    $('rootsNote').className='note'+(ok?' ok':'');
    $('rootsNote').textContent=ok?((tx?tx.authorized:'Autorizado')+' ('+st.roots_count+')'+(st.roots&&st.roots.length?': '+st.roots.join(' · '):'')):(tx?tx.noFolder:'Nenhuma pasta autorizada ainda.');
    if(d.device){
      $('devHostname').textContent=d.device.hostname||'Windows-PC';
      $('devOs').textContent=(d.device.os||'Windows')+' · '+(tx?tx.localConn:'Conector MCP Local');
    }
    const qObj=st.quota||{};
    const qUsed=Number(qObj.used!=null?qObj.used:(st.monthly_used||d.audit?.total_calls||0));
    const qLim=(qObj.limit!==undefined)?qObj.limit:st.monthly_limit;
    if(qLim===null||qLim===undefined){
      $('quotaPct').textContent=tx?tx.unlimited:'Ilimitado';
      $('quotaFill').style.width='100%';
      $('quotaSub').textContent=qUsed+' '+(tx?tx.sessionCalls:'chamadas nesta sessão')+' · '+edHuman;
    }else{
      const left=Math.max(0,Math.min(100,Math.round(((qLim-qUsed)/Math.max(1,qLim))*100)));
      $('quotaPct').textContent=left+'% restante';
      $('quotaFill').style.width=Math.max(3,left)+'%';
      $('quotaFill').style.background=left<=10?'linear-gradient(90deg,#ef4444,#f97316)':(left<=30?'linear-gradient(90deg,#f59e0b,#facc15)':'linear-gradient(90deg,#0ea5e9,#10b981)');
      $('quotaSub').textContent=qUsed.toLocaleString(loc)+' usadas de '+Number(qLim).toLocaleString(loc)+' ações · '+Number(Math.max(0,qLim-qUsed)).toLocaleString(loc)+' restantes';
    }
    if(au.whats_new){$('whatsNewBox').textContent='v'+(au.last_applied_version||'')+':\n'+au.whats_new}
    if(d.audit){$('auditNote').textContent=(tx?tx.sessionCalls:'Chamadas nesta sessão')+': '+d.audit.total_calls+' · '+d.audit.audit_log_bytes+' bytes'}
    renderTools($('toolFilter').value||'');
  }catch(e){
    $('rootsNote').className='note err';$('rootsNote').textContent=e.message;
  }
}

const on=(id,ev,fn)=>{const el=$(id);if(el)el.addEventListener(ev,fn);};
const PLAN_SESS={essential:2,pro:4,ultra:12,edu_student:4,edu_teacher:4,edu_classroom_seat:2,edu_federal_institution:16,business_free:2,business:12,business_platinum:24,business_black:48,local_free:1};
async function renderMyPlan(){
  try{
    const st=(currentState&&currentState.status)||(await api('status')).status; const inf=await api('plan/info');
    const ed=inf.has_license?inf.edition:(st.edition||'local_free');
    const lbl={owner_full:'Owner (desenvolvedor)',local_free:'Free',essential:'Essencial',pro:'Pro',ultra:'Ultra',edu_student:'Estudante · Pro',edu_teacher:'Professor · Pro',edu_classroom_seat:'Turma · Pro',edu_federal_institution:'Univ. Federal · Prime',business_free:'Empresas Free',business:'Empresas Prime',business_platinum:'Empresas Platinum',business_black:'Empresas Black'}[ed]||ed;
    const paid=!['local_free','owner_full'].includes(ed);
    $('myPlanIcon').className=(paid||ed==='owner_full')?'plan-ic-crown':'plan-ic-free';
    $('myPlanLine').textContent='Plano ativo: '+lbl;
    const dt=inf.expires_at?new Date(inf.expires_at*1000).toLocaleDateString('pt-BR'):'';
    let sub='Sessões simultâneas do plano: até '+(PLAN_SESS[ed]||1)+'.';
    if(inf.has_license){ sub=(inf.cancel_at_period_end?'Renovação CANCELADA — acesso até '+dt+', depois volta ao Free sem nova cobrança. ':'Renova/vence em '+dt+'. ')+sub; }
    else if(ed==='owner_full'){ sub='Conta de desenvolvedor: todos os recursos liberados. '+sub; }
    else if(!paid){ sub='Plano gratuito: nada a cancelar, sem cobrança. '+sub; }
    $('myPlanSub').textContent=sub;
    $('btnManagePlan').style.display=inf.has_license?'':'none';
    $('btnMgCancel').dataset.act=inf.cancel_at_period_end?'resume':'cancel';
    $('btnMgCancel').style.display=inf.recurring===false?'none':'';
    $('btnMgCancel').textContent=inf.cancel_at_period_end?'Voltar a renovar':'Cancelar renovação ao fim do período';
    if(inf.has_license&&!inf.authorized) $('myPlanSub').textContent='Este computador ainda não está autorizado neste plano, ou está sem internet há mais de 14 dias. Ative a licença de novo em Planos.';
    $('managePlanInfo').innerHTML='<strong>'+lbl+'</strong>'+(dt?' · válido até '+dt:'')+'<br>Ao cancelar, o plano continua ativo até o fim do período já pago e depois volta ao Free. O cancelamento é confirmado com a Stripe na hora. Pagamentos por Pix não renovam sozinhos.';
    renderMyAddons(inf.addons||[]);
  }catch(e){ if($('myPlanLine')) $('myPlanLine').textContent='Plano: '+e.message; }
}
function renderMyAddons(list){
  const box=$('mgAddons'); if(!box) return;
  box.classList.toggle('hidden',!list.length);
  const title=document.createElement('strong'); title.textContent='Complementos';
  box.replaceChildren(title,...list.map(a=>{
    const name=(MOD_ADDONS_CATALOG.find(c=>c.id===a.id)||{name:a.id}).name, dt=new Date((a.paid_until||0)*1000).toLocaleDateString('pt-BR');
    const row=document.createElement('div'); row.className='dev-row'; row.style.marginTop='4px';
    const left=document.createElement('div');
    left.textContent=(a.qty>1?a.qty+'× ':'')+name+(a.cancel_at_period_end?' · CANCELADO, vale até ':' · renova em ')+dt+(a.own?'':' · faz parte da cobrança do plano');
    row.append(left);
    if(a.own){
      const b=document.createElement('button'); b.type='button'; b.className='btn'; b.dataset.addonCancel=a.id; b.textContent=a.cancel_at_period_end?'Voltar a renovar':'Cancelar complemento';
      b.addEventListener('click',async()=>{
        const m=$('managePlanMsg'); m.classList.remove('hidden');
        if(!a.cancel_at_period_end&&!confirm('Cancelar "'+name+'"? Ele vale até '+dt+' e não será cobrado de novo.')) return;
        b.disabled=true; m.className='note'; m.textContent='Falando com a empresa de pagamento…';
        try{const r=await api('plan/'+(a.cancel_at_period_end?'resume':'cancel'),{addon:a.id}); m.className='note ok'; m.textContent=r.message;}
        catch(e){m.className='note err'; m.textContent=e.message;}
        renderMyPlan();
      });
      row.append(b);
    }
    return row;
  }));
}
async function loadPlanDevices(){
  const box=$('devListBox'); if(!box) return;
  try{
    const r=await api('plan/devices',{action:'list'});
    $('devCountTxt').textContent='('+r.count+' de '+r.limit+' em uso)';
    const isMain=r.main===r.this_device;
    $('btnMgAuth').classList.toggle('hidden',!isMain);
    box.replaceChildren(...(r.devices||[]).map(d=>{
      const row=document.createElement('div'); row.className='dev-row'; row.style.marginTop='4px';
      const left=document.createElement('div');
      left.textContent=(d.name||'PC')+(d.main?' · principal':'')+(d.id===r.this_device?' · este computador':'')+' · visto '+new Date((d.last_seen||0)*1000).toLocaleString('pt-BR');
      const b=document.createElement('button'); b.className='btn danger'; b.type='button'; b.textContent='Revogar';
      b.addEventListener('click',async()=>{
        if(!confirm('Revogar o computador "'+(d.name||'PC')+'"? Ele volta ao plano Free.')) return;
        try{await api('plan/devices',{action:'revoke',revoke_id:d.id}); loadPlanDevices();}catch(e){alert(e.message);}
      });
      row.append(left); if(isMain&&!d.main) row.append(b); return row;
    }));
  }catch(e){ box.textContent=e.message; }
}
let mgAuthTimer=0;
async function showAuthCode(){
  clearTimeout(mgAuthTimer);
  const box=$('mgAuthBox');
  if(box.classList.contains('hidden')) return;
  try{
    const r=await api('plan/devices',{action:'authcode'});
    box.textContent=r.auth?'Digite no outro computador: '+r.auth.slice(0,3)+' '+r.auth.slice(3)+'. Muda em '+r.seconds+' segundos e serve uma vez só. Não passe este número por telefone ou mensagem a quem você não conhece.':'O número deste minuto já foi usado. O próximo aparece em '+r.seconds+' segundos.';
    mgAuthTimer=setTimeout(showAuthCode,(r.auth?Math.min(r.seconds,10):r.seconds)*1000+500);
  }catch(e){ box.textContent=e.message; }
  loadPlanDevices();
}
$('btnMgAuth')?.addEventListener('click',()=>{ $('mgAuthBox').classList.toggle('hidden'); showAuthCode(); });
$('btnManagePlan')?.addEventListener('click',()=>{ $('managePlanPanel').classList.toggle('hidden'); loadPlanDevices(); });
$('btnMgCancel')?.addEventListener('click',async()=>{
  const m=$('managePlanMsg'); m.classList.remove('hidden');
  const act=$('btnMgCancel').dataset.act||'cancel';
  if(!confirm(act==='cancel'?'Cancelar a renovação deste plano ao fim do período pago?':'Voltar a renovar este plano, com cobrança automática?')) return;
  try{const r=await api('plan/'+act,{reason:'user_requested_end_of_period'}); m.className='note ok'; m.textContent=r.message||'Renovação cancelada.'; renderMyPlan();}
  catch(e){m.className='note err'; m.textContent=e.message;}
});
$('btnMgRemove')?.addEventListener('click',async()=>{
  const m=$('managePlanMsg'); m.classList.remove('hidden');
  if(!confirm('Remover a licença deste PC e voltar ao Free? (Isso NÃO cancela a cobrança; cancele a renovação antes se for o caso.)')) return;
  try{const r=await api('plan/remove-license',{}); m.className='note ok'; m.textContent=r.message||'Licença removida.'; renderMyPlan(); try{refresh()}catch(_){}}
  catch(e){m.className='note err'; m.textContent=e.message;}
});

const SEAL_VERSION='2026-12-20';
const SEAL_ITEMS=[
 'Todos os botões do painel clicados de verdade, com efeito comprovado e 0 erros de script.',
 'Cada plano testado: cotas, ferramentas, escopos, complementos permitidos e recusados, teste grátis, cancelamento e remoção da licença.',
 'Licença assinada digitalmente (Ed25519): a chave privada nunca vai dentro do aplicativo.',
 'Pagamento: Pix liberado só com confirmação humana na tela; entrega pós-pagamento testada.',
 'Educação: e-mail institucional verificado; pesquisadores com acesso por semestre (180 dias) e reverificação.',
 'Consumo transparente: barra de ações restantes que diminui conforme o uso.',
 'Textos e contagens da interface conferidos com o que o aplicativo realmente faz.',
 'Atualização automática com SHA-256, backup e retorno à versão anterior.',
 'Privacidade local: arquivos, telas, teclas e comandos não são enviados para nós.',
 'Toda entrega de agente de IA exige prova de execução real, não só leitura.'
];
(function(){
  const b=document.getElementById('btnNexusSeal'),m=document.getElementById('nexusSealModal');
  if(!b||!m) return;
  b.addEventListener('click',()=>{
    const isOwner=!!(currentState&&currentState.status&&currentState.status.edition==='owner_full');
    const appV=(currentState&&currentState.status&&currentState.status.version)||'';
    const _sl=sealL();
    document.getElementById('sealIntro').textContent=_sl[1]+' v'+SEAL_VERSION+' · '+_sl[2]+' v'+appV+' · '+_sl[3]+': 2026-12-20';
    const _ht=document.getElementById('sealTitle'); if(_ht) _ht.textContent='🛡️ '+_sl[0];
    const _nt=document.getElementById('sealNote'); if(_nt) _nt.textContent=_sl[4];
    const _cb=document.getElementById('btnSealClose'); if(_cb) _cb.textContent=_sl[5];
    document.getElementById('sealList').replaceChildren(...(isOwner?SEAL_ITEMS:[]).map(t=>{const li=document.createElement('li');li.textContent=t;return li;}));
    const note=document.getElementById('sealNote'); if(note) note.style.display='block';
    m.style.display='flex';
  });
  const close=()=>{m.style.display='none';};
  document.getElementById('btnSealClose').addEventListener('click',close);
  m.addEventListener('click',e=>{if(e.target===m)close();});
})();

document.querySelectorAll('[data-set-layout]').forEach(b=>b.addEventListener('click',()=>applyPrefs(document.documentElement.dataset.theme,b.dataset.setLayout)));
on('btnGoUpdatesFooter','click',()=>{showView('updates');const bt=$('btnToggleAuto');if(bt)bt.focus();});
on('themeSel','change',()=>applyPrefs($('themeSel').value,document.documentElement.dataset.layout));
on('dayNightBtn','click',()=>{
  const cur=document.documentElement.dataset.theme;
  applyPrefs(cur==='daylight'?'matte-dark':'daylight',document.documentElement.dataset.layout);
});
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.view)));
document.querySelectorAll('[data-jump]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.jump)));
function maskKey(k){k=String(k||'');return k.length===11?'•••.'+k.slice(3,6)+'.'+k.slice(6,9)+'-••':k;}
let _donMode='pix_unico', _donAmt=20;
document.querySelectorAll('[data-donate-mode]').forEach(b=>b.addEventListener('click',()=>{
  _donMode=b.dataset.donateMode;
  document.querySelectorAll('[data-donate-mode]').forEach(x=>x.classList.toggle('primary',x===b));
}));
document.querySelectorAll('[data-donate-amt]').forEach(b=>b.addEventListener('click',()=>{
  _donAmt=Number(b.dataset.donateAmt)||20;
  const inp=document.getElementById('donCustomAmt'); if(inp) inp.value='';
  document.querySelectorAll('[data-donate-amt]').forEach(x=>x.classList.toggle('primary',x===b));
}));
const _btnDon=document.getElementById('btnDonContinue');
if(_btnDon){
  _btnDon.addEventListener('click',async()=>{
    const custom=Number((document.getElementById('donCustomAmt')||{}).value||0);
    const val=custom>=1?custom:_donAmt;
    const valStr=val.toFixed(2).replace('.',',');
    const isPix=_donMode!=='mensal_fixo';
    const modeLbl=isPix?'Apoio Único via Pix':'Apoio Fixo Mensal (Cartão Stripe / Mercado Pago · sem fidelidade)';
    const box=document.getElementById('donCheckoutBox');
    if(!box) return;
    box.style.display='block';
    {
      box.textContent='Gerando QR Code Pix oficial (Bacen)…';
      try{
        const px=await api('pix/generate',{amount:val,tag:isPix?'APOIO':'MENSAL'});
        if(!px.ok||!px.payload){ box.textContent=px.error||'Erro ao gerar Pix.'; return; }
        const waText=encodeURIComponent('Pix Copia e Cola — Desktop Control Nexus (R$ '+px.amount_brl+' · '+px.merchant_name+'):\n\n'+px.payload);
        box.innerHTML='<div style="display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap">'+
          '<div style="background:#fff;padding:8px;border-radius:12px;line-height:0;flex-shrink:0;max-width:170px">'+px.qr_svg+'</div>'+
          '<div style="flex:1;min-width:220px"><strong>Resumo do seu apoio · '+(isPix?'⚡ Pix Direto':'🔁 Apoio mensal (1ª parcela via Pix)')+' — R$ '+px.amount_brl+'</strong><br/>'+(isPix?'':'<span style="font-size:12px;opacity:.9">Para manter o apoio mensal, repita o Pix todo mês (dá para agendar no app do seu banco). A cobrança automática no cartão ainda não está disponível.</span><br/>')+
          '<span style="opacity:.88;font-size:12px">Favorecido: <strong>'+px.merchant_name+'</strong> · Chave CPF: <code>'+maskKey(px.key)+'</code> · Escaneie o QR Code no app do seu banco ou copie o código abaixo:</span>'+
          '<input id="donPixCode" class="field" readonly value="'+px.payload.replace(/"/g,'&quot;')+'" style="margin:8px 0;font-family:monospace;font-size:11px" />'+
          '<div class="row" style="gap:8px;flex-wrap:wrap">'+
          '<button type="button" class="btn primary" id="btnCopyDonSum">Copiar Pix Copia e Cola</button>'+
          '<a class="btn" href="https://wa.me/?text='+waText+'" target="_blank" rel="noopener" style="text-decoration:none">Enviar Pix para meu celular (WhatsApp) →</a>'+
          '</div></div></div>';
        const cp=document.getElementById('btnCopyDonSum');
        if(cp) cp.addEventListener('click',()=>{ navigator.clipboard?.writeText(px.payload); cp.textContent='Pix Copiado ✓'; });
      }catch(e){ box.textContent='Erro ao gerar Pix: '+e.message; }
    }
  });
}

// Multi-language UI switcher (PT-BR / EN / ES / FR / DE / ZH — complete UI coverage)
const I18N={
  pt:{
    kicker:'PRIVACIDADE LOCAL · WINDOWS NATIVO · MCP · GLAMA B (39/39)',h2:'Controle preciso para suas IAs, no seu ritmo.',p:'39 ferramentas MCP com edição cirúrgica SHA-256, PowerShell UTF-8 seguro, atualizações automáticas verificadas e relato sanitizado direto para o Nexus.',search:'Filtrar ferramentas MCP ou ações rápidas (ex: edit_block, process, search, report)...',
    nav:{overview:'Painel',tools:'39 Ferramentas',education:'Educação & Equipe',updates:'Novidades',settings:'⚙️ Configurações',help:'Central de Ajuda',support:'Relatar Erro / Suporte',plans:'Planos'},
    topDonate:'♥ Apoiar',rate:'★ Avaliar',tour:'🧭 Iniciar Tour Guiado',
    sec:{local:'Controle Local',support:'Suporte & Planos',prefs:'Preferências',usage:'Uso mensal',upgrade:'Ver planos & upgrade'},
    kpi:['Edição Ativa','Ferramentas MCP','Pastas Autorizadas','Auto-Update'],
    kpiSub:['Privacidade local','Escopos ativos','Permissão local','SHA-256 verificado'],
    setH3:['🎨 Aparência & Tema','📐 Layout do Painel','🌐 Idioma / Language','🧭 Guia & Atualizações'],
    setP:['Escolha o tema visual do painel ou alterne rapidamente entre modo claro e escuro.','Ajuste a densidade e o formato de navegação do Desktop Control Nexus.','Altere o idioma da interface instantaneamente (salvo localmente).','Refaça o tour interativo ou acompanhe a data da última atualização verificada.'],
    themes:{'matte-dark':'Fosco Escuro','daylight':'Dia Claro','nexus-midnight':'Noite Nexus','matte-emerald':'Fosco Esmeralda'},
    layouts:{bento:'Bento',studio:'Estúdio',compact:'Enxuto',command:'Foco'},
    dayNight:'☀ / ☾ Alternar Dia / Noite',updLink:'Atualizações & Atalhos →',
    ovH3:['Autorização de Pasta & Escopos','Onde você utiliza (IAs & Clientes MCP)','Dispositivos Conectados','Atualização Automática Segura','Qualidade & Relato Rápido']
  },
  en:{
    kicker:'LOCAL PRIVACY · NATIVE WINDOWS · MCP',h2:'Precision desktop control for your AIs, at your pace.',p:'39 native MCP tools with SHA-256 surgical file edits, safe UTF-8 PowerShell, verified auto-updates, and privacy-sanitized issue reporting.',search:'Filter MCP tools or quick actions (e.g. edit_block, process, search, report)...',
    nav:{overview:'Dashboard',tools:'39 Tools',education:'Education & Team',updates:'Updates',settings:'⚙️ Settings',help:'Help Center',support:'Report Issue / Support',plans:'Plans'},
    topDonate:'♥ Support',rate:'★ Rate',tour:'🧭 Start Guided Tour',
    sec:{local:'Local Control',support:'Support & Plans',prefs:'Preferences',usage:'Monthly usage',upgrade:'View plans & upgrade'},
    kpi:['Active Edition','MCP Tools','Authorized Folders','Auto-Update'],
    kpiSub:['Local privacy','Active scopes','Local permission','SHA-256 verified'],
    setH3:['🎨 Appearance & Theme','📐 Dashboard Layout','🌐 Language','🧭 Guide & Updates'],
    setP:['Choose your visual theme or quickly switch between light and dark mode.','Adjust the density and navigation layout of Desktop Control Nexus.','Change the interface language instantly (saved locally).','Replay the interactive tour or check the latest verified update date.'],
    themes:{'matte-dark':'Matte Dark','daylight':'Daylight','nexus-midnight':'Nexus Midnight','matte-emerald':'Matte Emerald'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Compact',command:'Focus'},
    dayNight:'☀ / ☾ Toggle Day / Night',updLink:'Updates & Shortcuts →',
    ovH3:['Folder Authorization & Scopes','Where You Use It (AI Clients)','Connected Devices','Verified Auto-Update','Quality & Quick Report']
  },
  es:{
    kicker:'PRIVACIDAD LOCAL · WINDOWS NATIVO · MCP',h2:'Control preciso para tus IAs, a tu ritmo.',p:'39 herramientas MCP con edición quirúrgica SHA-256, PowerShell UTF-8 seguro, actualizaciones automáticas verificadas y soporte sanitizado.',search:'Filtrar herramientas MCP o acciones rápidas (ej: edit_block, process, search)...',
    nav:{overview:'Panel',tools:'39 Herramientas',education:'Educación y Equipo',updates:'Novedades',settings:'⚙️ Ajustes',help:'Centro de Ayuda',support:'Reportar Error / Soporte',plans:'Planes'},
    topDonate:'♥ Apoyar',rate:'★ Evaluar',tour:'🧭 Iniciar Tour Guiado',
    sec:{local:'Control Local',support:'Soporte y Planes',prefs:'Preferencias',usage:'Uso mensual',upgrade:'Ver planes y mejorar'},
    kpi:['Edición Activa','Herramientas MCP','Carpetas Autorizadas','Auto-Update'],
    kpiSub:['Privacidad local','Permisos activos','Permiso local','SHA-256 verificado'],
    setH3:['🎨 Apariencia y Tema','📐 Diseño del Panel','🌐 Idioma','🧭 Guía y Actualizaciones'],
    setP:['Elige el tema visual o cambia rápidamente entre modo claro y oscuro.','Ajusta la densidad y el diseño de navegación de Desktop Control Nexus.','Cambia el idioma de la interfaz al instante (guardado localmente).','Repite el tour interactivo o revisa la fecha de la última actualización.'],
    themes:{'matte-dark':'Oscuro Mate','daylight':'Día Claro','nexus-midnight':'Noche Nexus','matte-emerald':'Esmeralda Mate'},
    layouts:{bento:'Bento',studio:'Estudio',compact:'Compacto',command:'Enfoque'},
    dayNight:'☀ / ☾ Cambiar Día / Noche',updLink:'Actualizaciones y Accesos →',
    ovH3:['Autorización de Carpetas','Dónde lo utilizas (Clientes IA)','Dispositivos Conectados','Actualización Automática Segura','Calidad y Reporte Rápido']
  },
  fr:{
    kicker:'DONNÉES LOCALES · WINDOWS NATIF · MCP',h2:'Contrôle précis pour vos IAs, à votre rythme.',p:'39 outils MCP natifs avec édition chirurgicale SHA-256, PowerShell UTF-8 sécurisé, mises à jour automatiques vérifiées et support privé.',search:'Filtrer les outils MCP ou actions rapides (ex: edit_block, process, search)...',
    nav:{overview:'Tableau de bord',tools:'39 Outils',education:'Éducation & Équipe',updates:'Nouveautés',settings:'⚙️ Paramètres',help:'Centre d’Aide',support:'Signaler un Bug / Support',plans:'Offres'},
    topDonate:'♥ Soutenir',rate:'★ Noter',tour:'🧭 Démarrer la Visite',
    sec:{local:'Contrôle Local',support:'Support & Offres',prefs:'Préférences',usage:'Utilisation mensuelle',upgrade:'Voir les offres'},
    kpi:['Édition Active','Outils MCP','Dossiers Autorisés','Mise à jour auto'],
    kpiSub:['Données locales','Portées actives','Permission locale','Vérifié SHA-256'],
    setH3:['🎨 Apparence & Thème','📐 Mise en page','🌐 Langue','🧭 Guide & Mises à jour'],
    setP:['Choisissez le thème visuel ou basculez rapidement entre mode clair et sombre.','Ajustez la densité et le format de navigation de Desktop Control Nexus.','Changez la langue de l’interface instantanément (enregistré localement).','Relancez la visite guidée ou consultez la date de la dernière mise à jour.'],
    themes:{'matte-dark':'Sombre Mat','daylight':'Jour Clair','nexus-midnight':'Nuit Nexus','matte-emerald':'Émeraude Mat'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Compact',command:'Focus'},
    dayNight:'☀ / ☾ Basculer Jour / Nuit',updLink:'Mises à jour & Raccourcis →',
    ovH3:['Autorisation des Dossiers','Où vous l’utilisez (Clients IA)','Appareils Connectés','Mise à jour Automatique Sécurisée','Qualité & Signalement Rapide']
  },
  de:{
    kicker:'LOKALE DATEN · NATIVES WINDOWS · MCP',h2:'Präzise Steuerung für Ihre KIs, in Ihrem Tempo.',p:'39 native MCP-Tools mit SHA-256-Dateibearbeitung, sicherem UTF-8-PowerShell, verifizierten Auto-Updates und datenschutzfreundlichem Support.',search:'MCP-Tools oder Schnellaktionen filtern (z. B. edit_block, process, search)...',
    nav:{overview:'Übersicht',tools:'39 Tools',education:'Bildung & Team',updates:'Neuigkeiten',settings:'⚙️ Einstellungen',help:'Hilfecenter',support:'Fehler melden / Support',plans:'Tarife'},
    topDonate:'♥ Unterstützen',rate:'★ Bewerten',tour:'🧭 Tour starten',
    sec:{local:'Lokale Steuerung',support:'Support & Tarife',prefs:'Einstellungen',usage:'Monatliche Nutzung',upgrade:'Tarife ansehen'},
    kpi:['Aktive Edition','MCP-Tools','Autorisierte Ordner','Auto-Update'],
    kpiSub:['Lokale Daten','Aktive Bereiche','Lokale Freigabe','SHA-256 geprüft'],
    setH3:['🎨 Erscheinungsbild & Thema','📐 Dashboard-Layout','🌐 Sprache','🧭 Anleitung & Updates'],
    setP:['Wählen Sie das visuelle Thema oder wechseln Sie zwischen Hell und Dunkel.','Passen Sie Dichte und Navigationslayout von Desktop Control Nexus an.','Ändern Sie die Sprache sofort (lokal gespeichert).','Starten Sie die Tour erneut oder prüfen Sie das letzte Update-Datum.'],
    themes:{'matte-dark':'Matt Dunkel','daylight':'Tageslicht','nexus-midnight':'Nexus Mitternacht','matte-emerald':'Matt Smaragd'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Kompakt',command:'Fokus'},
    dayNight:'☀ / ☾ Tag / Nacht wechseln',updLink:'Updates & Verknüpfungen →',
    ovH3:['Ordner-Autorisierung','Wo Sie es nutzen (KI-Clients)','Verbundene Geräte','Sicheres Auto-Update','Qualität & Schnellmeldung']
  },
  zh:{
    kicker:'本地隐私 · 原生 WINDOWS · MCP',h2:'按你的节奏，精准掌控所有 AI 助手。',p:'内置 39 个原生 MCP 工具，支持 SHA-256 精确编辑、安全 UTF-8 PowerShell、签名自动更新与隐私脱敏反馈。',search:'筛选 MCP 工具或快捷操作（如 edit_block, process, search）...',
    nav:{overview:'主面板',tools:'39 个工具',education:'教育与团队',updates:'更新日志',settings:'⚙️ 设置',help:'帮助中心',support:'反馈与支持',plans:'方案与价格'},
    topDonate:'♥ 支持项目',rate:'★ 评分',tour:'🧭 开始引导',
    sec:{local:'本地控制',support:'支持与方案',prefs:'偏好设置',usage:'本月用量',upgrade:'查看方案与升级'},
    kpi:['当前版本','MCP 工具','已授权文件夹','自动更新'],
    kpiSub:['本地隐私','生效权限','本地授权','SHA-256 校验'],
    setH3:['🎨 外观与主题','📐 面板布局','🌐 语言 / Language','🧭 引导与更新'],
    setP:['选择界面主题或一键切换浅色/深色模式。','调整 Desktop Control Nexus 的导航与布局密度。','立即切换界面语言（本地保存）。','重新查看引导或检查最近一次已验证更新的时间。'],
    themes:{'matte-dark':'磨砂深灰','daylight':'明亮浅色','nexus-midnight':'暗夜 Nexus','matte-emerald':'磨砂翡翠'},
    layouts:{bento:'网格',studio:'工作台',compact:'精简',command:'专注'},
    dayNight:'☀ / ☾ 切换日间/夜间',updLink:'更新与快捷方式 →',
    ovH3:['文件夹授权与范围','支持的 AI 客户端 (MCP)','已连接设备','安全自动更新','质量与快速反馈']
  }
};
let currentLang='pt';
const I18N_EXTRA={
  pt:{loc:'pt-BR',now:new Date().toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}),autoOn:'Ativo (Automático)',autoOff:'Ativo (Automático)',updated:'Atualizado',checked:'Verif.',updatedToday:'Última atualização',lastUpdate:'Última atualização',installNow:'Instalar atualização agora',authorized:'Autorizado',noFolder:'Nenhuma pasta autorizada ainda.',localConn:'Conector MCP Local',unlimited:'Ilimitado',sessionCalls:'Chamadas nesta sessão',chooseFolder:'Autorizar área de trabalho',revoke:'Revogar acesso',checkNow:'Verificar agora',helpH3:'Central de Ajuda — Desktop Control Nexus',plansH3:'Planos — Preço Justo para Adoção em Massa',eduH3:'Programa Nexus Education (Global · BR, US, ES, FR)',donH3:'♥ Apoiar o Projeto Nexus IA by BeFree',supH3:'Relatar Erro ou Sugestão (Direto para Triagem Nexus)',updH3:'Novidades, Atalhos & Recuperação',fbH3:'Avaliar Aplicativo & Comentários',payBtn:'Ir para Pagamento →',hppPill:'⚡ OFERTA DE LANÇAMENTO · 7 DIAS PRO AUTOMÁTICOS NO CADASTRO',hppHeadline:'Turbine sua IA no Windows com <strong>ESSENCIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> ou <strong>EMPRESAS</strong>',hppSub:'39 ferramentas nativas, Modo Turbo UI Booster, cliques e preenchimento inteligente + <strong>atualizações automáticas seguras</strong>.',hppCta:'👑 Ver Planos →',plansSub:'Ao criar sua conta, o plano <strong>Free</strong> já inicia automaticamente com <strong>7 dias do Pro (30.000 ações)</strong> e depois segue gratuito permanente. Todas as cotas mostram o limite de <strong>ações executadas pela IA por mês</strong>, sem custos ocultos.',sgTitle:'Conta & Login (Modelo Desktop Commander)',sgSub:'Faça login simples com Google, GitHub ou seu e-mail para ativar o conector e iniciar automaticamente no plano Free (com 7 dias de Pro · 30.000 ações). Se usar e-mail institucional, o painel Educação & Equipe será liberado automaticamente.',loginG:'Entrar com Google',loginGH:'Entrar com GitHub',btnSaveLogin:'Entrar / Salvar',btnLogout:'Sair (Offline)',btnEduSet:'🎓 Verificar E-mail Institucional (Educação / Univ. Federal)',rollbackBtn:'Restaurar última versão anterior (máx. 1)',tourSteps:[['1/5 · Acesso Local','Autorize sua pasta de trabalho com proteção automática contra disco C:\\ inteiro e arquivos secretos (.env, chaves).'],['2/5 · Conectar às IAs (MCP)','Conecte em 1 clique com Antigravity, Codex, Copilot ou VS Code, ou copie o JSON MCP para Claude Desktop e Cursor.'],['3/5 · Educação & Instituições','Universidades Federais têm acesso institucional grátis (Empresas Prime) e professores de escolas públicas têm 50% OFF.'],['4/5 · Atualização Automática Segura','Atualizações sempre ativas e verificadas por SHA-256 em 2 camadas, com rollback seguro limitado à última versão anterior.'],['5/5 · Planos Transparentes','Plano Free já inicia com 7 dias de Pro (30.000 ações). Compare Pessoal e Empresas na aba Planos.']]},
  en:{loc:'en-US',now:new Date().toLocaleString('en-US',{month:'2-digit',day:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}),autoOn:'Active (Auto)',autoOff:'Active (Auto)',updated:'Updated',checked:'Checked',updatedToday:'Last update',lastUpdate:'Last update',installNow:'Install update now',authorized:'Authorized',noFolder:'No folder authorized yet.',localConn:'Local MCP Connector',unlimited:'Unlimited',sessionCalls:'Session calls',chooseFolder:'Authorize workspace',revoke:'Revoke access',checkNow:'Check now',helpH3:'Help Center — Desktop Control Nexus',plansH3:'Plans — Fair Pricing for Mass Adoption',eduH3:'Nexus Education Program (Global · BR, US, ES, FR)',donH3:'♥ Support Desktop Control Nexus',supH3:'Report Issue or Suggestion (Nexus Triage)',updH3:'Updates, Shortcuts & Recovery',fbH3:'Rate App & Feedback',payBtn:'Proceed to Checkout →',hppPill:'⚡ LAUNCH OFFER · 7-DAY AUTO PRO INCLUDED ON SIGN-UP',hppHeadline:'Supercharge your AI on Windows with <strong>ESSENTIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> or <strong>BUSINESS</strong>',hppSub:'39 native tools, UI Booster Turbo Mode, precision clicks & batch forms + <strong>verified auto-updates</strong>.',hppCta:'👑 View Plans →',plansSub:'When you sign in, the <strong>Free</strong> plan starts automatically with <strong>7 days of Pro (30,000 actions)</strong> and then continues free forever. All quotas show monthly <strong>AI actions</strong>, with no hidden fees.',sgTitle:'Account & Sign-In (Desktop Commander Model)',sgSub:'Sign in easily with Google, GitHub, or email to activate the connector and start automatically on Free (with 7-day Pro · 30,000 actions). Institutional emails automatically unlock the Education & Teams tab.',loginG:'Sign in with Google',loginGH:'Sign in with GitHub',btnSaveLogin:'Sign In / Save',btnLogout:'Sign Out (Offline)',btnEduSet:'🎓 Verify Institutional Email (Education / Federal Univ.)',rollbackBtn:'Restore previous version (max 1)',tourSteps:[['1/5 · Local Access','Authorize your working folder with automatic protection against full C:\\ exposure and secret files (.env, keys).'],['2/5 · Connect AI Clients (MCP)','Connect in 1 click to Antigravity, Codex, Copilot, or VS Code, or copy the MCP JSON for Claude Desktop and Cursor.'],['3/5 · Education & Institutions','Federal Universities receive free institutional access (Business Prime) and public school teachers get 50% OFF.'],['4/5 · Verified Auto-Update','Automatic security updates stay permanently active with 2-layer SHA-256 verification and 1-version safe rollback.'],['5/5 · Transparent Plans','Free starts automatically with 7 days of Pro (30,000 actions). Compare Personal and Business in the Plans tab.']]},
  es:{loc:'es-ES',now:new Date().toLocaleString('es-ES',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}),autoOn:'Activo (Automático)',autoOff:'Activo (Automático)',updated:'Actualizado',checked:'Verif.',updatedToday:'Última actualización',lastUpdate:'Última actualización',installNow:'Instalar actualización ahora',authorized:'Autorizado',noFolder:'Ninguna carpeta autorizada aún.',localConn:'Conector MCP Local',unlimited:'Ilimitado',sessionCalls:'Llamadas en esta sesión',chooseFolder:'Autorizar espacio de trabajo',revoke:'Revocar acceso',checkNow:'Verificar ahora',helpH3:'Centro de Ayuda — Desktop Control Nexus',plansH3:'Planes — Precio Justo para Adopción Masiva',eduH3:'Programa Nexus Education (Global · BR, US, ES, FR)',donH3:'♥ Apoyar Desktop Control Nexus',supH3:'Reportar Error o Sugerencia',updH3:'Novedades, Accesos y Recuperación',fbH3:'Evaluar Aplicación y Comentarios',payBtn:'Ir al Pago →',hppPill:'⚡ OFERTA DE LANZAMIENTO · 7 DÍAS PRO AUTOMÁTICOS AL REGISTRARTE',hppHeadline:'Potencia tu IA en Windows con <strong>ESENCIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> o <strong>EMPRESAS</strong>',hppSub:'39 herramientas nativas, Modo Turbo UI Booster, clics precisos y formularios en lote + <strong>actualizaciones automáticas seguras</strong>.',hppCta:'👑 Ver Planes →',plansSub:'Al iniciar sesión, el plan <strong>Free</strong> se activa automáticamente con <strong>7 días de Pro (30.000 acciones)</strong> y luego continúa gratis para siempre. Todas las cuotas muestran <strong>acciones de IA al mes</strong> sin costos ocultos.',sgTitle:'Cuenta e Inicio de Sesión (Modelo Desktop Commander)',sgSub:'Inicia sesión fácilmente con Google, GitHub o tu correo para activar el conector y empezar en Free (con 7 días Pro · 30.000 acciones). Los correos institucionales desbloquean Educación y Equipo automáticamente.',loginG:'Entrar con Google',loginGH:'Entrar con GitHub',btnSaveLogin:'Entrar / Guardar',btnLogout:'Salir (Offline)',btnEduSet:'🎓 Verificar Correo Institucional (Educación / Univ. Pública)',rollbackBtn:'Restaurar última versión anterior (máx. 1)',tourSteps:[['1/5 · Acceso Local','Autoriza tu carpeta de trabajo con protección automática contra disco C:\\ completo y archivos secretos (.env, claves).'],['2/5 · Conectar a tus IAs (MCP)','Conecta en 1 clic con Antigravity, Codex, Copilot o VS Code, o copia el JSON MCP para Claude Desktop y Cursor.'],['3/5 · Educación e Instituciones','Las Universidades Federales tienen acceso institucional gratis y los docentes de escuelas públicas reciben 50% OFF.'],['4/5 · Actualización Automática Segura','Actualizaciones siempre activas con verificación SHA-256 en 2 capas y restauración segura limitada a 1 versión anterior.'],['5/5 · Planes Transparentes','Free incluye 7 días automáticos de Pro (30.000 acciones). Compara Personal y Empresas en la pestaña Planes.']]},
  fr:{loc:'fr-FR',now:new Date().toLocaleString('fr-FR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}),autoOn:'Actif (Automatique)',autoOff:'Actif (Automatique)',updated:'Mis à jour',checked:'Vérifié',updatedToday:'Dernière mise à jour',lastUpdate:'Dernière mise à jour',installNow:'Installer la mise à jour',authorized:'Autorisé',noFolder:'Aucun dossier autorisé.',localConn:'Connecteur MCP Local',unlimited:'Illimité',sessionCalls:'Appels de session',chooseFolder:'Autoriser l’espace de travail',revoke:'Révoquer l’accès',checkNow:'Vérifier maintenant',helpH3:'Centre d’Aide — Desktop Control Nexus',plansH3:'Offres — Tarifs Justes pour Tous',eduH3:'Programme Nexus Education (Mondial · BR, US, ES, FR)',donH3:'♥ Soutenir Desktop Control Nexus',supH3:'Signaler un Bug ou une Suggestion',updH3:'Nouveautés, Raccourcis & Restauration',fbH3:'Noter l’Application & Avis',payBtn:'Aller au Paiement →',hppPill:'⚡ OFFRE DE LANCEMENT · 7 JOURS PRO AUTOMATIQUES À L’INSCRIPTION',hppHeadline:'Boostez votre IA sur Windows avec <strong>ESSENTIEL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> ou <strong>ENTREPRISES</strong>',hppSub:'39 outils natifs, Mode Turbo UI Booster, clics précis et formulaires en lot + <strong>mises à jour automatiques sécurisées</strong>.',hppCta:'👑 Voir les Offres →',plansSub:'Dès la connexion, l’offre <strong>Free</strong> démarre automatiquement avec <strong>7 jours de Pro (30 000 actions)</strong> puis reste gratuite à vie. Tous les quotas indiquent les <strong>actions IA par mois</strong> sans frais cachés.',sgTitle:'Compte & Connexion (Modèle Desktop Commander)',sgSub:'Connectez-vous simplement avec Google, GitHub ou votre e-mail pour activer le connecteur et démarrer sur Free (avec 7 jours Pro · 30 000 actions). Les e-mails institutionnels débloquent automatiquement Éducation & Équipe.',loginG:'Connexion avec Google',loginGH:'Connexion avec GitHub',btnSaveLogin:'Se connecter / Enregistrer',btnLogout:'Déconnexion (Hors ligne)',btnEduSet:'🎓 Vérifier un E-mail Institutionnel (Éducation / Université)',rollbackBtn:'Restaurer la version précédente (max 1)',tourSteps:[['1/5 · Accès Local','Autorisez votre dossier de travail avec protection automatique contre le disque C:\\ entier et les secrets (.env, clés).'],['2/5 · Connecter vos IAs (MCP)','Connectez en 1 clic à Antigravity, Codex, Copilot ou VS Code, ou copiez le JSON MCP pour Claude Desktop et Cursor.'],['3/5 · Éducation & Institutions','Les universités fédérales bénéficient d’un accès gratuit et les enseignants du public profitent de -50%.'],['4/5 · Mise à jour Automatique Sécurisée','Mises à jour toujours actives avec vérification SHA-256 en 2 couches et retour arrière limité à la dernière version.'],['5/5 · Offres Transparentes','Free inclut 7 jours automatiques de Pro (30 000 actions). Comparez Personnel et Entreprises dans l’onglet Offres.']]},
  de:{loc:'de-DE',now:'jetzt',autoOn:'Aktiv (Auto)',autoOff:'Aktiv (Auto)',updated:'Aktualisiert',checked:'Geprüft',updatedToday:'Letztes Update',lastUpdate:'Letztes Update',installNow:'Update jetzt installieren',authorized:'Autorisiert',noFolder:'Noch kein Ordner autorisiert.',localConn:'Lokaler MCP-Konnektor',unlimited:'Unbegrenzt',sessionCalls:'Sitzungsaufrufe',chooseFolder:'Arbeitsbereich autorisieren',revoke:'Zugriff widerrufen',checkNow:'Jetzt prüfen',helpH3:'Hilfecenter — Desktop Control Nexus',plansH3:'Tarife — Faire Preise',eduH3:'Nexus Education (Universitäten & Dozenten)',donH3:'♥ Desktop Control Nexus unterstützen',supH3:'Fehler oder Vorschlag melden',updH3:'Updates, Verknüpfungen & Wiederherstellung',fbH3:'App bewerten & Feedback',payBtn:'Zur Kasse →',hppPill:'⚡ STARTANGEBOT · 7 TAGE PRO AUTOMATISCH BEI ANMELDUNG',hppHeadline:'Stärken Sie Ihre KI mit <strong>ESSENTIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> oder <strong>BUSINESS</strong>',hppSub:'35 native Tools, UI Booster Turbo Mode + <strong>sichere Auto-Updates</strong>.',hppCta:'👑 Tarife ansehen →'},
  zh:{loc:'zh-CN',now:'刚刚',autoOn:'已启用（自动）',autoOff:'已启用（自动）',updated:'已更新',checked:'已检查',updatedToday:'上次更新',lastUpdate:'上次更新',installNow:'立即安装更新',authorized:'已授权',noFolder:'尚未授权文件夹。',localConn:'本地 MCP 连接器',unlimited:'无限制',sessionCalls:'本次会话调用',chooseFolder:'授权工作目录',revoke:'撤销权限',checkNow:'立即检查',helpH3:'帮助中心 — Desktop Control Nexus',plansH3:'方案与公平定价',eduH3:'Nexus 教育计划（高校与教师）',donH3:'♥ 支持 Desktop Control Nexus',supH3:'反馈问题或建议',updH3:'更新、快捷方式与恢复',fbH3:'评价应用与反馈',payBtn:'前往支付 →',hppPill:'⚡ 首发优惠 · 注册即自动享 7 天 Pro（30,000 次操作）',hppHeadline:'用 <strong>ESSENTIAL</strong>、<strong>PRO</strong>、<strong>ULTRA</strong> 或 <strong>BUSINESS</strong> 全面加速 Windows AI',hppSub:'39 个原生工具、UI Booster 极速模式 + <strong>安全自动更新</strong>。',hppCta:'👑 查看方案 →'}
};
const TXT_EN=__TXT_EN__;
const TXT_EN_RX=[
  [/^🎆 FELIZ (\d{4}) · 7 DIAS GRÁTIS NO PRO$/,'🎆 HAPPY $1 · 7 DAYS OF PRO FREE'],[/^Feliz (\d{4})$/,'Happy $1'],
  [/Desenvolvido por/g,'Developed by'],[/Interface 100% local/g,'100% local interface'],[/Privacidade local/g,'Local privacy'],
  [/^(\S+) usadas de (\S+) ações · (\S+) restantes$/,'$1 of $2 actions used · $3 left'],[/^Plano ativo:/,'Active plan:'],[/\/ ?mês\)?$/,m=>m.replace('mês','month')]
];
const TR_OLD=new WeakMap();  // node -> {pt, en}, so going back to Portuguese restores the original text
function trText(s){
  const k=s.replace(/\s+/g,' ').trim(); if(!k) return s;
  let v=Object.prototype.hasOwnProperty.call(TXT_EN,k)?TXT_EN[k]:k;
  if(v===k) TXT_EN_RX.forEach(([a,b])=>{v=v.replace(a,b)});
  return v===k?s:s.match(/^\s*/)[0]+v+s.match(/\s*$/)[0];
}
function trNode(n){
  const p=n.parentElement; if(!p||p.closest('script,style,#langSel,[data-raw]')) return;
  const o=TR_OLD.get(n), cur=n.nodeValue;
  if(currentLang==='pt'){ if(o&&cur===o.en) n.nodeValue=o.pt; TR_OLD.delete(n); return; }
  if(o&&cur===o.en) return;
  const v=trText(cur); if(v!==cur){ TR_OLD.set(n,{pt:cur,en:v}); n.nodeValue=v; }
}
function trAttrs(e){
  ['placeholder','title','aria-label'].forEach(k=>{
    const cur=e.getAttribute(k); if(!cur) return; const d='trPt'+k.replace('-','');
    if(currentLang==='pt'){ if(e.dataset[d]&&cur===trText(e.dataset[d])) e.setAttribute(k,e.dataset[d]); delete e.dataset[d]; return; }
    const v=trText(cur); if(v!==cur){ e.dataset[d]=cur; e.setAttribute(k,v); }
  });
}
function trPanel(root){
  root=root||document.body;
  if(root.nodeType===3){ trNode(root); return; }
  if(root.nodeType!==1) return;
  const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT), l=[]; while(w.nextNode()) l.push(w.currentNode); l.forEach(trNode);
  if(root.matches('[placeholder],[title],[aria-label]')) trAttrs(root);
  root.querySelectorAll('[placeholder],[title],[aria-label]').forEach(trAttrs);
}
new MutationObserver(ms=>{ if(currentLang==='pt') return; ms.forEach(m=>{ if(m.type==='characterData') trNode(m.target); else m.addedNodes.forEach(trPanel); }); })
  .observe(document.body,{subtree:true,childList:true,characterData:true});
function applyLang(code){
  currentLang=I18N[code]?code:'pt';
  const t=I18N[currentLang]||I18N.pt;
  const tx=I18N_EXTRA[currentLang]||I18N_EXTRA.pt;
  document.documentElement.lang=currentLang;
  const k=document.querySelector('.hero-kicker'); if(k) k.textContent=t.kicker;
  const h=document.querySelector('.hero h2'); if(h) h.textContent=t.h2;
  const p=document.querySelector('.hero p'); if(p) p.textContent=t.p;
  const s=document.getElementById('cmdSearch'); if(s) s.placeholder=t.search;
  const tr=document.getElementById('btnStartTour'); if(tr) tr.textContent=t.tour;
  const rt=document.getElementById('btnOpenFeedback'); if(rt) rt.textContent=t.rate;
  const dn=document.getElementById('btnTopDonate'); if(dn) dn.textContent=t.topDonate;
  if($('stLocal')) $('stLocal').textContent=t.sec.local;
  if($('stSupport')) $('stSupport').textContent=t.sec.support;
  if($('stPrefs')) $('stPrefs').textContent=t.sec.prefs;
  if($('lblMonthlyUsage')) $('lblMonthlyUsage').textContent=t.sec.usage;
  if($('btnQuotaUpgrade')) $('btnQuotaUpgrade').textContent=t.sec.upgrade;
  if($('btnChooseFolder')) $('btnChooseFolder').textContent=tx.chooseFolder;
  if($('btnRevoke')) $('btnRevoke').textContent=tx.revoke;
  if($('btnCheckUpdate')) $('btnCheckUpdate').textContent=tx.checkNow;
  if($('btnProceedCheckout')) $('btnProceedCheckout').textContent=tx.payBtn;
  if($('hppPill') && tx.hppPill) $('hppPill').textContent=tx.hppPill;
  if($('hppHeadline') && tx.hppHeadline) $('hppHeadline').innerHTML=tx.hppHeadline;
  if($('hppSub') && tx.hppSub) $('hppSub').innerHTML=tx.hppSub;
  if($('btnHomeOpenPlans') && tx.hppCta) $('btnHomeOpenPlans').textContent=tx.hppCta;
  if($('plansSub') && tx.plansSub) $('plansSub').innerHTML=tx.plansSub;
  if($('sgTitle') && tx.sgTitle) $('sgTitle').textContent=tx.sgTitle;
  if($('sgSub') && tx.sgSub) $('sgSub').textContent=tx.sgSub;
  if($('btnLoginGoogle') && tx.loginG) $('btnLoginGoogle').textContent=tx.loginG;
  if($('btnLoginGithub') && tx.loginGH) $('btnLoginGithub').textContent=tx.loginGH;
  if($('btnSgLogin') && tx.btnSaveLogin) $('btnSgLogin').textContent=tx.btnSaveLogin;
  if($('btnSgLogout') && tx.btnLogout) $('btnSgLogout').textContent=tx.btnLogout;
  if($('btnOpenEduFromSettings') && tx.btnEduSet) $('btnOpenEduFromSettings').textContent=tx.btnEduSet;
  if($('btnRollback') && tx.rollbackBtn) $('btnRollback').textContent=tx.rollbackBtn;
  if(!geoMarketLocked) market=detectAutoMarket(currentLang);
  renderPlans();
  const mapH3={
    '#view-help h3':tx.helpH3,'#view-plans h3':tx.plansH3,'#view-education h3':tx.eduH3,
    '#view-donate h3':tx.donH3,'#view-support h3':tx.supH3,'#view-updates h3':tx.updH3,'#feedbackModal h3':tx.fbH3
  };
  Object.entries(mapH3).forEach(([sel,val])=>{const el=document.querySelector(sel); if(el) el.textContent=val;});
  document.querySelectorAll('.topbar-nav .nav-btn[data-view], .sidebar .nav-btn[data-view]').forEach(b=>{
    const v=b.dataset.view; if(t.nav[v]) b.textContent=t.nav[v];
  });
  document.querySelectorAll('.kpis .kpi').forEach((el,i)=>{
    const sp=el.querySelector('span'); if(sp && t.kpi[i]) sp.textContent=t.kpi[i];
    const sm=el.querySelector('small'); if(sm && t.kpiSub[i] && i!==1) sm.textContent=t.kpiSub[i];
  });
  Array.from(document.querySelectorAll('#view-settings .card:not(#myPlanCard)')).filter(c=>!c.querySelector('#sgTitle')).forEach((card,i)=>{
    const ch=card.querySelector('h3');
    if(ch && t.setH3[i]){
      const cleanTxt=t.setH3[i].replace(/^[^\w\u00C0-\u024F\u4e00-\u9fff]+/,'').trim();
      const sp=ch.querySelector('.set-h3-txt');
      if(sp) sp.textContent=cleanTxt; else ch.textContent=cleanTxt;
    }
    const cp=card.querySelector('p.sub'); if(cp && t.setP[i]) cp.textContent=t.setP[i];
  });
  const ts=document.getElementById('themeSel');
  if(ts && t.themes){ Array.from(ts.options).forEach(opt=>{ if(t.themes[opt.value]) opt.textContent=t.themes[opt.value]; }); }
  document.querySelectorAll('[data-set-layout]').forEach(b=>{ if(t.layouts[b.dataset.setLayout]) b.textContent=t.layouts[b.dataset.setLayout]; });
  if($('dayNightBtn')) $('dayNightBtn').textContent=t.dayNight;
  const ul=document.querySelector('#view-settings [data-jump="updates"]'); if(ul) ul.textContent=t.updLink;
  // The class and remote-control cards have no title here: matching by position used to swap the titles and erase the class button.
  Array.from(document.querySelectorAll('#view-overview .card h3')).filter(ch=>!ch.closest('#studentClassroomModeCard')).forEach((ch,i)=>{ if(t.ovH3[i]) ch.textContent=t.ovH3[i]; });
  try{localStorage.setItem('dcn_lang',currentLang);}catch{}
  trPanel();
  try{RS.label();}catch{}
  if(currentState) refresh();
}
const _langSel=document.getElementById('langSel');
if(_langSel){
  const browserLang=(navigator.language||'pt').slice(0,2).toLowerCase();
  const autoLang=I18N[browserLang]?browserLang:'en';
  const savedLang=(()=>{try{return localStorage.getItem('dcn_lang')||autoLang;}catch{return autoLang;}})();
  _langSel.value=I18N[savedLang]?savedLang:'pt';
  applyLang(_langSel.value);
  _langSel.addEventListener('change',()=>applyLang(_langSel.value));
}
document.querySelectorAll('[data-plan-tab]').forEach(b=>b.addEventListener('click',()=>{planTab=b.dataset.planTab;renderPlans()}));
document.querySelectorAll('[data-plan-cycle]').forEach(b=>b.addEventListener('click',()=>{planCycle=b.dataset.planCycle;renderPlans()}));
$('toolFilter').addEventListener('input',()=>renderTools($('toolFilter').value));
$('cmdSearch').addEventListener('input',()=>{showView('tools');$('toolFilter').value=$('cmdSearch').value;renderTools($('cmdSearch').value)});

$('btnChooseFolder').addEventListener('click',async()=>{
  try{const r=await api('choose-folder',{confirmed:true});$('rootsNote').className='note ok';$('rootsNote').textContent='Pasta autorizada: '+r.root;refresh()}
  catch(e){$('rootsNote').className='note err';$('rootsNote').textContent=e.message}
});
$('btnRevoke').addEventListener('click',async()=>{
  if(!confirm('Revogar o acesso local das IAs agora?')) return;
  try{await api('revoke',{confirmed:true});refresh()}catch(e){$('rootsNote').className='note err';$('rootsNote').textContent=e.message}
});
document.querySelectorAll('[data-client]').forEach(b=>b.addEventListener('click',async()=>{
  try{
    await api('register',{client:b.dataset.client});
    b.classList.add('connected');
    if(!b.textContent.includes('✓')) b.textContent='✓ '+b.textContent;
    $('clientNote').className='note ok';
    $('clientNote').textContent='Conectado com sucesso em '+b.textContent.replace('✓ ','')+' como servidor MCP "desktop-control-nexus". Reinicie a IA se ela já estiver aberta.';
  }catch(e){$('clientNote').className='note err';$('clientNote').textContent=e.message}
}));
async function copyMcpJson(){
  const cfg=JSON.stringify({mcpServers:{'desktop-control-nexus':{command:'DesktopControlNexus.exe',args:['--mcp']}}},null,2);
  try{
    await navigator.clipboard.writeText(cfg);
    $('clientNote').className='note ok';
    $('clientNote').textContent='Código JSON MCP copiado! Cole nas configurações de MCP do Claude Desktop, Cursor, Windsurf ou outra IA.';
  }catch{
    $('clientNote').className='note ok';
    $('clientNote').textContent='JSON MCP: '+cfg;
  }
}
$('btnCopyMcpJson').addEventListener('click',copyMcpJson);
if($('btnCopyMcpJson2')) $('btnCopyMcpJson2').addEventListener('click',copyMcpJson);
if($('btnToggleSupportGroup')){
  $('btnToggleSupportGroup').addEventListener('click',()=>{
    const box=$('supportSubmenu');
    const open=box.style.display!=='none';
    box.style.display=open?'none':'flex';
    $('btnToggleSupportGroup').setAttribute('aria-expanded',String(!open));
    if($('supportGroupArrow')) $('supportGroupArrow').textContent=open?'▸':'▾';
  });
}
function showSubtleUpdateTransition(ver){
  const ov=$('updateOverlay');
  if(!ov) return;
  $('updOvTitle').textContent='Atualizando para v'+ver+'…';
  $('updOvSub').textContent='Validação SHA-256 concluída. Esta mesma aba reconectará automaticamente na nova versão.';
  ov.classList.remove('hidden');
  setTimeout(()=>{
    $('updOvTitle').textContent='🔄 Reconectando na v'+ver+'…';
    $('updOvSub').textContent='Aguardando reinício local — não feche esta aba.';
    startAutoReconnect();
  },1800);
}
async function runCheck(isAutoBg=false){
  if(!isAutoBg) $('updateNote').textContent='Verificando releases oficiais em 2 camadas com SHA-256…';
  try{
    const autoOn=(currentState?.status?.auto_update?.enabled!==false);
    const r=await api('check-update',{force:!isAutoBg,auto_apply:autoOn});
    if(r.auto_applying){
      $('updateNote').className='note ok';
      $('updateNote').textContent='✨ Atualizando suavemente para v'+r.release.version+'…';
      showSubtleUpdateTransition(r.release.version);
      return;
    }
    if(r.reason==='store_managed'){
      if(!isAutoBg){$('updateNote').className='note ok';$('updateNote').textContent='Instalado pela Microsoft Store: a loja atualiza o aplicativo sozinha.';}
      return;
    }
    if(r.update_available){
      const relDate=r.release.published_at?(' ('+new Date(r.release.published_at).toLocaleDateString('pt-BR')+')'):'';
      const msg='Nova versão v'+r.release.version+relDate+' pronta para instalar!\n'+(r.release.changelog||'').slice(0,500);
      $('updateNote').className='note ok';$('updateNote').textContent=msg;$('whatsNewBox').textContent=msg;
      $('btnInstallUpdate').classList.remove('hidden');
      $('btnInstallUpdate').textContent='⬇ Instalar atualização agora (v'+r.release.version+')';
    }else if(!isAutoBg){
      $('updateNote').className='note ok';$('updateNote').textContent='Você já está na versão mais recente (v__VERSION__).';
    }
    refresh();
  }catch(e){if(!isAutoBg){$('updateNote').className='note err';$('updateNote').textContent=e.message}}
}
$('btnCheckUpdate').addEventListener('click',()=>runCheck(false));
$('btnInstallUpdate').addEventListener('click',async()=>{
  try{
    $('updateNote').className='note ok';
    $('updateNote').textContent='Validando SHA-256 + --self-check e aplicando atualização suavemente…';
    const r=await api('apply-update',{relaunch:true});
    showSubtleUpdateTransition(r.applying_version);
  }catch(e){$('updateNote').className='note err';$('updateNote').textContent=e.message}
});
$('btnCreateShortcuts').addEventListener('click',async()=>{
  try{
    const r=await api('create-shortcuts',{start_menu:true,desktop:true});
    $('shortcutNote').className='note ok';
    $('shortcutNote').textContent='Atalhos criados no Menu Iniciar e Área de Trabalho ('+Object.keys(r.created||{}).join(', ')+').';
  }catch(e){$('shortcutNote').className='note err';$('shortcutNote').textContent=e.message}
});
// C4: Removed server-killing shutdown trigger so closing UI never drops local MCP port 47820.
let _oauthPollTimer=null;

async function refreshMeshDevices(){
  try{
    const r=await api('mesh/overview');
    const box=$('meshDeviceList');
    if(!box) return;
    const devs=r.devices||[];
    if(!devs.length){
      box.replaceChildren();
      return;
    }
    box.replaceChildren(...devs.map(dev=>{
      const row=document.createElement('div');row.className='dev-row';row.style.marginTop='6px';
      const left=document.createElement('div');
      const dot=document.createElement('span');dot.className='presence-dot';
      const title=document.createElement('strong');title.textContent=dev.name;
      const meta=document.createElement('div');meta.style.cssText='font-size:11px;color:var(--muted)';
      meta.textContent=(dev.os||'Windows')+' · '+dev.transport+' · cadastrado';
      const line1=document.createElement('div');line1.append(dot,title);
      left.append(line1,meta);
      const btn=document.createElement('button');btn.className='btn danger';btn.type='button';btn.textContent='Desconectar';
      btn.addEventListener('click',async()=>{
        if(!confirm('Desconectar e revogar o dispositivo "'+dev.name+'"?')) return;
        try{await api('mesh/revoke',{device_id:dev.device_id});refreshMeshDevices();}
        catch(e){alert(e.message);}
      });
      row.append(left,btn);
      return row;
    }));
  }catch{}
}

on('btnOpenPairWizard','click',()=>{
  const p=$('meshPairPanel'); if(p) p.classList.toggle('hidden');
});
on('btnClosePairPanel','click',()=>{
  const p=$('meshPairPanel'); if(p) p.classList.add('hidden');
});
// --- Interactive Live Remote Viewer (TeamViewer / RustDesk Web Style) ---
let _liveStreamTimer=null;
let _liveRealW=1920, _liveRealH=1080, _liveBusy=false;
let _liveRec=null, _liveRecChunks=[], _liveRecCanvas=null, _liveRegion=null;
async function refreshLiveWindows(){
  const sel=$('liveRemoteWin'); if(!sel) return;
  const cur=sel.value;
  try{
    const r=await fetch('./api/remote-view/windows',{cache:'no-store',headers:{'X-Nexus-Session':TOKEN}});
    const d=await r.json();
    sel.innerHTML='<option value="0">🖥 Tela inteira</option>'+((d&&d.windows)||[]).map(w=>'<option value="'+w.hwnd+'">🪟 '+String(w.title).replace(/[<>&"]/g,'')+'</option>').join('');
    if([...sel.options].some(o=>o.value===cur)) sel.value=cur;
  }catch(e){}
}
function setLiveButtons(running){
  const s=$('btnStartLiveStream'), p=$('btnStopLiveStream');
  if(s){s.textContent=running?'✅ Tela iniciada':'▶ Iniciar Tela';s.style.opacity=running?'.65':'1';}
  if(p){p.textContent=running?'🛑 Parar Controle':'⏸ Controle parado';p.style.opacity=running?'1':'.5';}
}
function liveDownload(href,name){const a=document.createElement('a');a.href=href;a.download=name;document.body.appendChild(a);a.click();a.remove();}
function liveStamp(){return new Date().toISOString().replace(/[:.]/g,'-').slice(0,19);}
function stopLiveRecording(){
  if(_liveRec && _liveRec.state!=='inactive'){_liveRec.stop();}
}
function stopLiveRemoteStream(msg){
  if(_liveStreamTimer){clearInterval(_liveStreamTimer);_liveStreamTimer=null;}
  if($('chkLiveMouseControl')) $('chkLiveMouseControl').checked=false;
  if($('liveRemoteStatus') && msg) $('liveRemoteStatus').textContent=msg;
  stopLiveRecording();
  setLiveButtons(false);
}
function liveFeedRecorder(im){
  if(!_liveRec || _liveRec.state==='inactive' || !im.naturalWidth) return;
  if(!_liveRecCanvas){_liveRecCanvas=document.createElement('canvas');}
  if(_liveRecCanvas.width!==im.naturalWidth){_liveRecCanvas.width=im.naturalWidth;_liveRecCanvas.height=im.naturalHeight;}
  _liveRecCanvas.getContext('2d').drawImage(im,0,0);
}
async function pullLiveRemoteFrame(){
  if(_liveBusy) return;
  _liveBusy=true;
  try{
    const hw=Number($('liveRemoteWin')?.value||0);
    const r=await fetch('./api/remote-view/frame'+(hw?('?hwnd='+hw):''),{cache:'no-store',headers:{'X-Nexus-Session':TOKEN}});
    const d=await r.json();
    if(d && d.ok && d.png_base64){
      _liveRegion=d.region||null;
      _liveRealW=d.width||1920; _liveRealH=d.height||1080;
      const im=$('liveRemoteImg');
      if(im){im.onload=()=>liveFeedRecorder(im);im.src='data:image/png;base64,'+d.png_base64;im.style.display='block';}
      if($('liveRemoteStatus')) $('liveRemoteStatus').textContent='● Ao vivo ('+_liveRealW+'×'+_liveRealH+') · '+new Date().toLocaleTimeString();
    }else{
      stopLiveRemoteStream('⚠ Não foi possível transmitir a tela: '+((d&&d.error)||('resposta HTTP '+r.status)));
    }
  }catch(e){
    stopLiveRemoteStream('Transmissão pausada: '+e.message);
  }finally{_liveBusy=false;}
}
$('btnToggleLiveRemote')?.addEventListener('click',()=>{
  const b=$('liveRemoteViewerBox');
  if(!b) return;
  b.classList.toggle('hidden');
  if(b.classList.contains('hidden')) stopLiveRemoteStream('Controle visual fechado.');
});
$('btnStartLiveStream')?.addEventListener('click',()=>{
  stopLiveRemoteStream('⏳ Conectando à tela…');
  const ms=Math.max(250, Number($('liveRemoteFps')?.value||500));
  setLiveButtons(true);
  pullLiveRemoteFrame();
  _liveStreamTimer=setInterval(pullLiveRemoteFrame, ms);
});
$('btnStopLiveStream')?.addEventListener('click',()=>stopLiveRemoteStream('🛑 Controle visual parado com segurança.'));
$('btnLiveWinRefresh')?.addEventListener('click',refreshLiveWindows);
$('btnToggleLiveRemote')?.addEventListener('click',refreshLiveWindows);
function clearLiveImage(){const im=$('liveRemoteImg');if(im){im.removeAttribute('src');im.onload=null;}}
$('btnLiveClear')?.addEventListener('click',()=>{clearLiveImage();if($('liveRemoteStatus'))$('liveRemoteStatus').textContent='🧹 Imagem apagada.';});
$('btnLiveClose')?.addEventListener('click',()=>{stopLiveRemoteStream('Controle visual fechado.');clearLiveImage();$('liveRemoteViewerBox')?.classList.add('hidden');});
$('btnLiveShot')?.addEventListener('click',()=>{
  const im=$('liveRemoteImg');
  if(!im || !im.src || !im.naturalWidth){if($('liveRemoteStatus'))$('liveRemoteStatus').textContent='Nada para salvar: inicie a tela primeiro.';return;}
  liveDownload(im.src,'nexus-tela-'+liveStamp()+'.png');
  if($('liveRemoteStatus'))$('liveRemoteStatus').textContent='📸 Print salvo (pasta de downloads do navegador; escolha o disco D: nas configurações de download do navegador).';
});
$('btnLiveRec')?.addEventListener('click',()=>{
  const st=$('liveRemoteStatus'), btn=$('btnLiveRec');
  if(_liveRec && _liveRec.state!=='inactive'){stopLiveRecording();return;}
  const im=$('liveRemoteImg');
  if(!_liveStreamTimer || !im || !im.naturalWidth){if(st)st.textContent='Inicie a tela antes de gravar.';return;}
  if(typeof MediaRecorder==='undefined'){if(st)st.textContent='Este navegador não suporta gravação.';return;}
  _liveRecCanvas=document.createElement('canvas');_liveRecCanvas.width=im.naturalWidth;_liveRecCanvas.height=im.naturalHeight;
  liveFeedRecorder(im);
  const stream=_liveRecCanvas.captureStream(8);
  _liveRecChunks=[];
  try{_liveRec=new MediaRecorder(stream,{mimeType:'video/webm'});}catch(e){_liveRec=new MediaRecorder(stream);}
  _liveRec.ondataavailable=ev=>{if(ev.data&&ev.data.size)_liveRecChunks.push(ev.data);};
  _liveRec.onstop=()=>{
    const blob=new Blob(_liveRecChunks,{type:'video/webm'});
    const url=URL.createObjectURL(blob);
    liveDownload(url,'nexus-gravacao-'+liveStamp()+'.webm');
    setTimeout(()=>URL.revokeObjectURL(url),10000);
    if(btn)btn.textContent='⏺ Gravar';
    if(st)st.textContent='🎬 Gravação salva ('+Math.round(blob.size/1024)+' KB).';
    _liveRec=null;
  };
  _liveRec.start(1000);
  if(btn)btn.textContent='⏹ Parar gravação';
  if(st)st.textContent='⏺ Gravando…';
});
$('liveRemoteImg')?.addEventListener('click',async(ev)=>{
  if(!$('chkLiveMouseControl')?.checked) return;
  const im=ev.currentTarget;
  if(!im.clientWidth || !im.clientHeight) return;
  const rg=_liveRegion||{x:0,y:0,width:_liveRealW,height:_liveRealH};
  const rx=Math.round(rg.x+(ev.offsetX/im.clientWidth)*rg.width);
  const ry=Math.round(rg.y+(ev.offsetY/im.clientHeight)*rg.height);
  try{
    await api('remote-view/input',{kind:'click',x:rx,y:ry,button:'left'});
    setTimeout(pullLiveRemoteFrame,120);
  }catch(e){if($('liveRemoteStatus')) $('liveRemoteStatus').textContent='Erro clique: '+e.message;}
});
$('btnLiveSendText')?.addEventListener('click',async()=>{
  const txt=$('liveRemoteTextInput')?.value||'';
  if(!txt) return;
  await api('remote-view/input',{kind:'type',text:txt});
  setTimeout(pullLiveRemoteFrame,120);
});
$('btnLiveSendEnter')?.addEventListener('click',async()=>{
  await api('remote-view/input',{kind:'hotkey',keys:['enter']});
  setTimeout(pullLiveRemoteFrame,120);
});
$('btnLiveAltTab')?.addEventListener('click',async()=>{
  await api('remote-view/input',{kind:'hotkey',keys:['alt','tab']});
  setTimeout(pullLiveRemoteFrame,180);
});
$('btnLiveClipboardGet')?.addEventListener('click',async()=>{
  const r=await api('remote-view/clipboard',{action:'get'});
  if($('liveRemoteTextInput')) $('liveRemoteTextInput').value=r.text||'';
  if($('liveRemoteStatus')) $('liveRemoteStatus').textContent='📋 Clipboard lido ('+(r.chars||0)+' caracteres).';
});
$('btnLiveClipboardSet')?.addEventListener('click',async()=>{
  const txt=$('liveRemoteTextInput')?.value||'';
  const r=await api('remote-view/clipboard',{action:'set',text:txt});
  if($('liveRemoteStatus')) $('liveRemoteStatus').textContent='📤 Enviado ao clipboard ('+(r.chars||0)+' caracteres).';
});

async function refreshSessionGuard(){
  try{
    const r=await api('session/status',{});
    const s=r.session||{};
    _lastSessionOnline=(!s.authenticated || !!s.online);
    if(currentState && typeof refresh==='function'){
      const ok=!!(currentState.status&&currentState.status.read_authorized);
      const isTrulyOnline=ok && _lastSessionOnline;
      const edHuman=$('brandPlanBadge')?.textContent||'Free';
      if($('planLabelChip')) $('planLabelChip').textContent=isTrulyOnline?('Online · '+edHuman):('Offline · '+edHuman);
      if($('topOnlineDot')) $('topOnlineDot').className='presence-dot'+(isTrulyOnline?' on':'');
      if($('verifiedTick')) $('verifiedTick').style.display=isTrulyOnline?'inline-flex':'none';
      if($('devOnlinePill')){
        $('devOnlinePill').textContent=isTrulyOnline?'● Online':'● Offline (Pausado)';
        $('devOnlinePill').style.color=isTrulyOnline?'#34d399':'#fca5a5';
      }
    }
    if(s.edu_verified) setEduVisibility(true);
    if(s.account_handle){
      window._lastSgHandle=s.account_handle;
      if($('sgHandle') && !$('sgHandle').value.trim()) $('sgHandle').value=s.account_handle;
    }
    if($('sgStatus')){
      if(s.authenticated){
        const mins=Math.ceil((s.idle_remaining_seconds||0)/60);
        const badge=s.verified_oauth ? '✓ OAuth Real Verificado' : '⚠ Modo Local (sem OAuth)';
        $('sgStatus').className=s.online?'note ok':'note err';
        $('sgStatus').textContent=s.online
          ? (badge+' ('+String(s.provider||'').toUpperCase()+': '+s.account_handle+') · Auto-Offline: '+mins+' min.')
          : ('🔒 Sessão pausada por inatividade ('+String(s.provider||'').toUpperCase()+': '+s.account_handle+'). Clique em Entrar / Reativar para voltar a ficar Online.');
      }else{
        $('sgStatus').className='note';
        $('sgStatus').textContent='Clique em "Entrar com GitHub (Real)" ou "Entrar com Google (Real)" para abrir o login oficial no navegador.';
      }
    }
  }catch{}
}
if($('statusChip')) $('statusChip').addEventListener('click',()=>{showView('settings');if($('sgHandle')) $('sgHandle').focus();});

function stopOauthPoll(){ if(_oauthPollTimer){clearInterval(_oauthPollTimer);_oauthPollTimer=null;} }

async function startRealOAuth(provider){
  stopOauthPoll();
  const box=$('oauthFlowBox');
  if(box){box.classList.remove('hidden');box.className='note';box.textContent='Iniciando autenticação real com '+provider.toUpperCase()+'…';}
  try{
    const r=await api('oauth/start',{provider,idle_timeout_minutes:Number($('sgIdleMin')?.value||30)});
    if(r.needs_oauth_setup){
      if(box){
        box.className='note err';
        box.innerHTML='<strong>⚠️ '+r.error+'</strong><div class="row" style="margin-top:8px;gap:8px"><a class="btn primary" href="'+r.setup_url+'" target="_blank" rel="noopener" style="text-decoration:none">Abrir painel oficial '+provider.toUpperCase()+' →</a></div>';
      }
      if($('oauthConfigBox')) $('oauthConfigBox').classList.remove('hidden');
      return;
    }
    if(r.mode==='device_flow'){
      window.open(r.verification_uri,'_blank','noopener');
      if(box){
        box.className='note ok';
        box.innerHTML='<strong>🔐 GitHub aberto no navegador!</strong><br/>Digite o código oficial abaixo em <a href="'+r.verification_uri+'" target="_blank" rel="noopener">'+r.verification_uri+'</a>:<br/><div class="row" style="margin:8px 0;gap:8px;align-items:center"><code style="font-size:18px;padding:4px 12px;border-radius:8px;background:rgba(56,189,248,.18);color:#38bdf8">'+r.user_code+'</code><button type="button" class="btn primary" id="btnCopyGhDevCode">Copiar Código</button></div><span style="font-size:12px">Aguardando sua confirmação real no GitHub…</span>';
        const cp=$('btnCopyGhDevCode');
        if(cp) cp.addEventListener('click',()=>{navigator.clipboard?.writeText(r.user_code);cp.textContent='Copiado ✓';});
      }
      const intervalMs=Math.max(4000,(Number(r.interval)||5)*1000);
      _oauthPollTimer=setInterval(async()=>{
        try{
          const pr=await api('oauth/poll',{flow_id:r.flow_id,idle_timeout_minutes:Number($('sgIdleMin')?.value||30)});
          if(pr.status==='authorized'){
            stopOauthPoll();
            if(box){box.className='note ok';box.textContent='✅ Conta GitHub verificada e conectada: '+(pr.user?.handle||'OK')+'!';}
            refreshSessionGuard();
          }else if(!pr.ok){
            stopOauthPoll();
            if(box){box.className='note err';box.textContent=pr.error||'Autorização cancelada.';}
          }
        }catch(pe){stopOauthPoll();if(box){box.className='note err';box.textContent=pe.message;}}
      },intervalMs);
      return;
    }
    if(r.mode==='loopback_pkce'){
      window.open(r.authorize_url,'_blank','noopener');
      if(box){
        box.className='note ok';
        box.innerHTML='<strong>🔐 Página oficial do '+provider.toUpperCase()+' aberta no navegador!</strong><br/>Conclua o acesso lá — assim que você autorizar, o navegador retornará automaticamente para este aplicativo.<div class="row" style="margin-top:8px"><a class="btn" href="'+r.authorize_url+'" target="_blank" rel="noopener" style="text-decoration:none">Reabrir tela de login →</a></div>';
      }
      _oauthPollTimer=setInterval(async()=>{
        try{
          const st=await api('session/status',{});
          if(st.session && st.session.authenticated && st.session.verified_oauth){
            stopOauthPoll();
            if(box){box.className='note ok';box.textContent='✅ Login real confirmado via '+provider.toUpperCase()+': '+st.session.account_handle;}
            refreshSessionGuard();
          }
        }catch{}
      },2500);
      return;
    }
    if(r.mode==='gh_cli_verified_confirm'){
      window.open(r.profile_url,'_blank','noopener');
      if(box){
        box.className='note ok';
        box.innerHTML='<strong>🔐 '+r.message+'</strong><div class="row" style="margin-top:8px;gap:8px"><button type="button" class="btn primary" id="btnConfirmGhCli">✓ Confirmar conta '+r.user.handle+'</button><a class="btn" href="'+r.profile_url+'" target="_blank" rel="noopener" style="text-decoration:none">Ver perfil no GitHub →</a></div>';
        const cf=$('btnConfirmGhCli');
        if(cf) cf.addEventListener('click',async()=>{
          try{
            const cr=await api('oauth/confirm-gh',{state:r.state,idle_timeout_minutes:Number($('sgIdleMin')?.value||30)});
            box.className='note ok';
            box.textContent='✅ Conta GitHub real vinculada e verificada: '+cr.user.handle;
            refreshSessionGuard();
          }catch(ce){box.className='note err';box.textContent=ce.message;}
        });
      }
    }
  }catch(e){
    if(box){box.className='note err';box.textContent=e.message;}
  }
}

document.querySelectorAll('[data-oauth-prov]').forEach(b=>b.addEventListener('click',()=>startRealOAuth(b.dataset.oauthProv)));
on('btnToggleOauthCfg','click',()=>{if($('oauthConfigBox')) $('oauthConfigBox').classList.toggle('hidden');});
on('btnSaveOauthCfg','click',async()=>{
  try{
    await api('oauth/config',{github_client_id:$('cfgGithubCid')?.value||'',google_client_id:$('cfgGoogleCid')?.value||''});
    if($('oauthFlowBox')){$('oauthFlowBox').classList.remove('hidden');$('oauthFlowBox').className='note ok';$('oauthFlowBox').textContent='✓ Client IDs salvos localmente! Agora clique em "Entrar com GitHub (Real)" ou "Entrar com Google (Real)".';}
  }catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnSgLogin')) $('btnSgLogin').addEventListener('click',async()=>{
  try{
    const h=($('sgHandle')?.value||window._lastSgHandle||'').trim();
    const r=await api('session/login',{provider:'email',account_handle:h,account_email:h.includes('@')?h:'',idle_timeout_minutes:Number($('sgIdleMin')?.value||30)});
    if(r.edu && r.edu.eligible) setEduVisibility(true);
    refreshSessionGuard();
  }catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnSgLogout')) $('btnSgLogout').addEventListener('click',async()=>{
  stopOauthPoll();
  try{await api('session/logout',{});refreshSessionGuard();}catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnOpenEduFromSettings')) $('btnOpenEduFromSettings').addEventListener('click',()=>{setEduVisibility(true);showView('education');});
refreshSessionGuard();
refreshMeshDevices();

const TOUR_VIEWS=['overview','overview','education','updates','plans'];
let tourIdx=0;
function renderTour(){
  const tx=I18N_EXTRA[currentLang]||I18N_EXTRA.pt;
  const steps=tx.tourSteps||I18N_EXTRA.pt.tourSteps;
  const pair=steps[tourIdx]||steps[0];
  const vw=TOUR_VIEWS[tourIdx]||'overview';
  if(vw==='education') setEduVisibility(true);
  showView(vw);
  $('tourTitle').textContent='🧭 '+pair[0];
  $('tourBody').textContent=pair[1];
  $('btnTourPrev').disabled=(tourIdx===0);
  $('btnTourNext').textContent=(tourIdx===steps.length-1)?'✓':'→';
}
$('btnStartTour').addEventListener('click',()=>{tourIdx=0;renderTour();$('tourModal').classList.remove('hidden')});
$('btnCloseTour').addEventListener('click',()=>$('tourModal').classList.add('hidden'));
$('btnTourPrev').addEventListener('click',()=>{if(tourIdx>0){tourIdx--;renderTour()}});
$('btnTourNext').addEventListener('click',()=>{const steps=(I18N_EXTRA[currentLang]||I18N_EXTRA.pt).tourSteps||I18N_EXTRA.pt.tourSteps;if(tourIdx<steps.length-1){tourIdx++;renderTour()}else{$('tourModal').classList.add('hidden')}});

$('btnCloseCheckout').addEventListener('click',()=>$('checkoutModal').classList.add('hidden'));
document.querySelectorAll('[data-chk-cycle]').forEach(b=>b.addEventListener('click',()=>{chkCycle=b.dataset.chkCycle;paintCheckout()}));
$('btnStartTrial').addEventListener('click',async()=>{
  try{
    const corpEmail=($('chkCorpEmail')?.value||'').trim();
    const corpCnpj=($('chkCorpCnpj')?.value||'').trim();
    const r=await api('plan/start-trial',{edition:chkPlan,market,cycle:chkCycle,corporate_email:corpEmail,cnpj:corpCnpj});
    $('chkResult').className='note ok';
    $('chkResult').textContent='✓ '+r.edition.toUpperCase()+' ativado ('+(r.trial?'7 dias':'Permanente')+')! Licença local assinada (HMAC '+r.signature_prefix+'…).';
  }catch(e){$('chkResult').className='note err';$('chkResult').textContent=e.message}
});
$('btnProceedCheckout').addEventListener('click',async()=>{
  try{
    const r=await api('plan/checkout',{edition:chkPlan,market,cycle:chkCycle,payment_method:$('chkPayMethod').value});
    $('chkResult').className='note ok';
    if(r.pix && r.pix.ok && r.pix.payload){
      const px=r.pix;
      const wa=encodeURIComponent('Pix Desktop Control Nexus — Pedido #'+r.order_ref+' (R$ '+px.amount_brl+'):\n\n'+px.payload);
      $('chkResult').innerHTML='<div style="display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap">'+
        '<div style="background:#fff;padding:6px;border-radius:10px;line-height:0;flex-shrink:0;max-width:148px">'+px.qr_svg+'</div>'+
        '<div style="flex:1;min-width:200px"><strong>⚡ Pix Direto Pronto · Pedido #'+r.order_ref+' — R$ '+px.amount_brl+'</strong><br/>'+
        '<span style="font-size:12px;opacity:.9">Favorecido: <strong>'+px.merchant_name+'</strong> · CPF: <code>'+maskKey(px.key)+'</code></span>'+
        '<input class="field" readonly value="'+px.payload.replace(/"/g,'&quot;')+'" style="margin:6px 0;font-family:monospace;font-size:11px" />'+
        '<div class="row" style="gap:8px;flex-wrap:wrap">'+
        '<div style="flex-basis:100%;font-size:12px">__PIX_CONTACT__ O código é liberado após a conferência, não é automático.</div>'+
        '<button type="button" class="btn primary" id="btnCopyPlanPix">Copiar Pix Copia e Cola</button>'+
        '<a class="btn" href="https://wa.me/?text='+wa+'" target="_blank" rel="noopener" style="text-decoration:none">Enviar p/ celular (WhatsApp) →</a>'+
        '</div></div></div>';
      const cp=$('btnCopyPlanPix');
      if(cp) cp.addEventListener('click',()=>{ navigator.clipboard?.writeText(px.payload); cp.textContent='Pix Copiado ✓'; });
    }else if(r.intl && r.intl.ok){
      const it=r.intl;
      let bankHtml='';
      if(it.rail==='sepa_epc_qr'){
        bankHtml='<div style="font-size:11.5px;margin:5px 0">IBAN: <code>'+it.iban+'</code> · BIC: <code>'+it.bic+'</code> · Holder: <strong>'+it.holder+'</strong><br/>Ref: <code>'+r.order_ref+'</code> · <em>'+it.fee_note+'</em></div>';
      }else if(it.rail==='wise_global'){
        bankHtml='<div style="font-size:11.5px;margin:5px 0">WiseTag: <code>'+it.wisetag+'</code> · Holder: <strong>'+it.holder+'</strong><br/>US ACH Routing: <code>'+it.routing_number+'</code> · Account: <code>'+it.account_number+'</code> · SWIFT: <code>'+it.swift_bic+'</code><br/>Ref: <code>'+r.order_ref+'</code> · <em>'+it.fee_note+'</em></div>';
      }else{
        bankHtml='<div style="font-size:11.5px;margin:5px 0">PayPal: <code>'+it.paypal_email+'</code> · Holder: <strong>'+it.holder+'</strong><br/><em>'+it.fee_note+'</em></div>';
      }
      $('chkResult').innerHTML='<div style="display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap">'+
        (it.qr_svg?('<div style="background:#fff;padding:6px;border-radius:10px;line-height:0;flex-shrink:0;max-width:148px">'+it.qr_svg+'</div>'):'')+
        '<div style="flex:1;min-width:210px"><strong>'+it.title+'</strong>'+bankHtml+
        '<div class="row" style="gap:8px;flex-wrap:wrap;margin-top:8px">'+
        (it.rail==='paypal_card'
          ? ('<a class="btn primary" href="'+it.paypal_url+'" target="_blank" rel="noopener" style="text-decoration:none">💳 Pay with Card / PayPal →</a>')
          : ('<a class="btn primary" href="'+it.wise_url+'" target="_blank" rel="noopener" style="text-decoration:none">⚡ Pay via Wise ('+it.wisetag+') →</a><a class="btn" href="'+it.paypal_url+'" target="_blank" rel="noopener" style="text-decoration:none">💳 Pay with Card / PayPal →</a>'))+
        '<button type="button" class="btn" id="btnCopyIntlPay">Copy Details</button>'+
        '</div></div></div>';
      const ci=$('btnCopyIntlPay');
      if(ci) ci.addEventListener('click',()=>{ navigator.clipboard?.writeText(it.copy_payload); ci.textContent='Copied ✓'; });
    }else if(r.checkout_url){
      $('chkResult').innerHTML=(r.note?'<strong>'+r.note+'</strong><br>':'')+'Checkout seguro pronto (Pedido #'+r.order_ref+'): <div style="margin:8px 0"><a class="btn primary" style="text-decoration:none" href="'+r.checkout_url+'" target="_blank" rel="noopener">Abrir página de pagamento →</a></div>'+(r.note?'':'Use um e-mail seu, que você abre: ele identifica a sua licença. ')+'Depois de pagar, a própria página mostra o código para ativar o app.';
    }else{
      $('chkResult').textContent=r.message+' (Pedido #'+r.order_ref+').';
    }
  }catch(e){$('chkResult').className='note err';$('chkResult').textContent=e.message}
});
$('btnRollback')?.addEventListener('click',()=>{
  $('rollbackReasonBox')?.classList.remove('hidden');
  $('rollbackReasonInput')?.focus();
});
$('btnCancelRollbackReason')?.addEventListener('click',()=>{
  $('rollbackReasonBox')?.classList.add('hidden');
});
$('btnConfirmRollbackReason')?.addEventListener('click',async()=>{
  const reason=($('rollbackReasonInput')?.value||'').trim();
  if(reason.length<10){
    $('whatsNewBox').className='note err';
    $('whatsNewBox').textContent='Informe o motivo da restauração com pelo menos 10 caracteres.';
    return;
  }
  try{
    const r=await api('rollback',{confirmed:true,reason});
    $('rollbackReasonBox')?.classList.add('hidden');
    $('rollbackReasonInput').value='';
    const expDate=r.pin_expires_at?new Date(r.pin_expires_at*1000).toLocaleDateString('pt-BR'):'7 dias';
    $('whatsNewBox').className='note ok';
    $('whatsNewBox').textContent='✓ Versão anterior restaurada (recibo '+r.receipt_sha256+'). Atualização automática retomará após '+expDate+'.';
  }catch(e){
    $('whatsNewBox').className='note err';
    $('whatsNewBox').textContent='Não restaurado: '+e.message;
  }
});
$('btnRemoveLicense')?.addEventListener('click',async()=>{
  const fb=$('activateLicFeedback'); if(!fb) return;
  if(!confirm('Remover a licença paga deste PC e voltar ao plano Free permanente?')) return;
  fb.classList.remove('hidden');
  try{const r=await api('plan/remove-license',{}); fb.className='note ok'; fb.textContent=r.message||'Licença removida.'; try{refresh()}catch(_){}}
  catch(e){fb.className='note err'; fb.textContent=e.message}
});
$('btnActivateLicense')?.addEventListener('click',async()=>{
  const fb=$('activateLicFeedback'); const code=($('licenseCodeInput')?.value||'').trim();
  if(!fb) return;
  fb.classList.remove('hidden');
  if(!code){fb.className='note err';fb.textContent='Cole o código de licença (NXL1.…) recebido após o pagamento.';return;}
  try{
    const au=$('licenseAuthInput');
    const r=await api('plan/activate',{code:code,auth:au.value.trim()});
    if(r.need_auth){au.classList.remove('hidden');au.focus();fb.className='note';fb.textContent=r.message;return;}
    au.value='';au.classList.add('hidden');
    const dt=new Date(r.expires_at*1000).toLocaleDateString('pt-BR');
    fb.className='note ok';
    fb.textContent='✓ Licença ativada: plano '+String(r.edition||'').toUpperCase()+' válido até '+dt+' ('+r.count+' de '+r.limit+' computadores).'+(r.main?' Este é o computador principal.':'')+(r.note||'');
    $('licenseCodeInput').value='';
  }catch(e){
    fb.className='note err';
    fb.textContent='Licença não ativada: '+e.message;
  }
});
$('btnCancelPaidPlan')?.addEventListener('click',async()=>{
  const fb=$('cancelPlanFeedback');
  if(!fb) return;
  fb.classList.remove('hidden');
  try{
    const r=await api('plan/cancel',{reason:'user_requested_end_of_period'});
    if(r.message){fb.className='note ok';fb.textContent=r.message;renderMyPlan();return;}
    const dt=new Date(r.active_until_ts*1000).toLocaleDateString('pt-BR');
    fb.className='note ok';
    fb.textContent='✓ Renovação cancelada sem nova cobrança. Seu plano '+String(r.edition_active_until_expiry||'').toUpperCase()+' segue ativo até '+dt+' e depois volta ao Free.';
  }catch(e){
    fb.className='note err';
    fb.textContent=e.message;
  }
});
$('btnSendReport').addEventListener('click',async()=>{
  try{
    const r=await api('report-issue',{category:$('repCat').value,title:$('repTitle').value,description:$('repDesc').value,steps:$('repSteps').value});
    $('repNote').className='note ok';
    $('repNote').innerHTML='Diagnóstico sanitizado salvo (recibo <code>'+r.receipt_id+'</code>). <a href="'+r.github_issue_url+'" target="_blank" rel="noopener">Abrir formulário pré-preenchido no GitHub →</a>';
    $('repTitle').value='';$('repDesc').value='';$('repSteps').value='';
  }catch(e){$('repNote').className='note err';$('repNote').textContent=e.message}
});

let fbRating=5, verifiedEduEmail='';
function paintStars(){
  document.querySelectorAll('#starRow .star-btn').forEach(b=>b.classList.toggle('on',Number(b.dataset.star)<=fbRating));
}
document.querySelectorAll('#starRow .star-btn').forEach(b=>b.addEventListener('click',()=>{fbRating=Number(b.dataset.star);paintStars()}));
$('btnOpenFeedback').addEventListener('click',()=>$('feedbackModal').classList.remove('hidden'));
$('btnCloseFeedback').addEventListener('click',()=>$('feedbackModal').classList.add('hidden'));
$('btnSaveFeedback').addEventListener('click',async()=>{
  try{
    const r=await api('feedback',{rating:fbRating,positives:$('fbPos').value,negatives:$('fbNeg').value});
    $('fbNote').className='note ok';
    $('fbNote').innerHTML='Avaliação '+r.rating+'/5 salva (recibo <code>'+r.receipt_id+'</code>). <a href="'+r.github_feedback_url+'" target="_blank" rel="noopener">Enviar feedback ao Nexus →</a>';
    $('fbPos').value='';$('fbNeg').value='';
  }catch(e){$('fbNote').className='note err';$('fbNote').textContent=e.message}
});

function renderClassroom(ov){
  if(!ov){return;}
  $('clsNote').className='note '+(ov.revoked?'err':'ok');
  $('clsNote').textContent=(ov.revoked?'[TURMA REVOGADA] ':'')+ov.classroom_name+' · Assentos: '+ov.active_seats+'/'+ov.max_seats+' · Online: '+ov.online_count+' · Offline: '+ov.offline_count+' · Trocas 24h: '+ov.churn_24h+'/'+ov.max_churn_24h+(ov.workspace_folder?' · Pasta: '+ov.workspace_folder:'');
  const box=$('clsMembers');
  if(!ov.members||!ov.members.length){box.textContent='';}else{
    box.replaceChildren(...ov.members.map(m=>{
      const row=document.createElement('div');row.className='member-row';
      const left=document.createElement('div');
      const dot=document.createElement('span');dot.className='presence-dot'+(m.online?' on':'');
      left.append(dot,document.createTextNode(m.display_label+' ('+(m.status==='active'?(m.online?'Online':'Offline'):m.status)+')'));
      row.append(left);
      if(m.status==='active'){
        const btn=document.createElement('button');btn.className='btn danger';btn.textContent='Revogar';
        btn.addEventListener('click',async()=>{
          try{await api('edu/classroom/revoke-student',{classroom_id:ov.classroom_id,student_id:m.student_id});await loadClassroom()}
          catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
        });
        row.append(btn);
      }
      return row;
    }));
  }
  const anns=ov.announcements||[];
  $('clsAnnList').textContent=anns.length?anns.map(a=>'['+a.author_label+'] '+a.message).join('\n'):'Nenhum aviso publicado ainda.';
}

async function loadClassroom(){
  const cid=$('clsId').value.trim();
  if(!cid) return;
  try{const ov=await api('edu/classroom/overview',{classroom_id:cid});renderClassroom(ov)}
  catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
}

$('btnEduVerify').addEventListener('click',async()=>{
  try{
    const email=$('eduEmail').value.trim();
    const r=await api('edu/verify',{email});
    if(r.eligible){
      verifiedEduEmail=email;
      setEduVisibility(true);
      const isT=(r.detected_role==='teacher'||r.is_public_school_teacher);
      const _rs=r.is_researcher?(' · Pesquisador: acesso por semestre ('+(r.access_term_days||180)+' dias), renovável com reverificação'):'';
      const badgeTxt=r.is_federal_institution
        ? ('✓ Instituição Federal Verificada · Empresas Prime Grátis ('+r.domain+')')
        : (r.is_public_school_teacher
            ? ('✓ Professor Rede Pública · Pro Grátis + 50% OFF ('+r.domain+')')
            : ('✓ E-mail Institucional Verificado · Plano Pro Grátis ('+r.domain+')'));
      $('eduBadgeWrap').innerHTML='<div class="verified-badge'+(isT||r.is_federal_institution?' teacher':'')+'">'+badgeTxt+'</div>';
      $('eduNote').className='note ok';
      $('eduNote').textContent='Elegível ('+r.institution_category+')! Renovação a cada '+r.max_renewal_days+' dias'+_rs+' · Hash local: '+r.email_sha256.slice(0,16)+'…';
    }else{
      $('eduBadgeWrap').innerHTML='';
      $('eduNote').className='note err';
      $('eduNote').textContent=r.reason||'Domínio não reconhecido.';
    }
  }catch(e){$('eduNote').className='note err';$('eduNote').textContent=e.message}
});

function parseInviteEmailList(){
  const raw=($('clsInviteEmails')?.value||'');
  return raw.split(/[\n,;]+/).map(x=>x.trim()).filter(Boolean);
}
function updateClsEmailCounter(){
  const list=parseInviteEmailList();
  const over=list.length>_planSeatLimit;
  if($('clsEmailCounter')){
    $('clsEmailCounter').textContent=list.length+' / '+_planSeatLimit+' e-mails do plano'+(over?' (LIMITE EXCEDIDO)':'');
    $('clsEmailCounter').style.color=over?'#fca5a5':'';
  }
  if($('btnClsSave')) $('btnClsSave').disabled=over;
}
if($('clsInviteEmails')) $('clsInviteEmails').addEventListener('input',updateClsEmailCounter);

async function refreshStudentClassroomMode(){
  try{
    const r=await api('edu/classroom/mode');
    if(r.plan_seat_limit){
      _planSeatLimit=Number(r.plan_seat_limit)||30;
      if($('clsPlanLimitBadge')) $('clsPlanLimitBadge').textContent='até '+_planSeatLimit+' alunos';
      updateClsEmailCounter();
    }
    const m=r.mode||{};
    const btn=$('btnToggleClassroomMode');
    if(btn){
      btn.textContent=m.active?'Modo Turma: ON':'Modo Turma: OFF';
      btn.className='btn'+(m.active?' primary':'');
    }
    if($('studentClsNote')){
      if(m.linked && m.active){
        $('studentClsNote').className='note ok';
        $('studentClsNote').textContent='🟢 Modo Turma ATIVO: '+m.classroom_name+' ('+m.invite_code+') · Política: '+(m.policy_mode==='read_write'?'Leitura & Edição (Anti-Destrutivo)':'Somente Leitura')+(m.workspace_folder?' · Pasta: '+m.workspace_folder:'')+'. Clique em "Modo Turma: ON" para pausar e usar seu PC normalmente.';
      }else if(m.linked){
        $('studentClsNote').className='note';
        $('studentClsNote').textContent='⏸️ Modo Turma PAUSADO ('+m.classroom_name+'). Você está usando o modo pessoal normal no seu computador. Clique em "Modo Turma: OFF" para reativar.';
      }
    }
    if($('studentClsAnns')){
      const anns=m.announcements||[];
      if(m.linked && anns.length){
        $('studentClsAnns').classList.remove('hidden');
        $('studentClsAnns').textContent='📢 Avisos da turma:\n'+anns.map(a=>'• ['+a.author_label+'] '+a.message).join('\n');
      }else{
        $('studentClsAnns').classList.add('hidden');
      }
    }
  }catch{}
}
if($('btnJoinClsCode')) $('btnJoinClsCode').addEventListener('click',async()=>{
  try{
    const code=($('joinClsCode')?.value||'').trim().toUpperCase();
    const handle=($('joinClsHandle')?.value||window._lastSgHandle||'Aluno Convidado').trim();
    await api('edu/classroom/join',{invite_code:code,student_handle:handle});
    await refreshStudentClassroomMode();
  }catch(e){if($('studentClsNote')){$('studentClsNote').className='note err';$('studentClsNote').textContent=e.message;}}
});
if($('btnToggleClassroomMode')) $('btnToggleClassroomMode').addEventListener('click',async()=>{
  try{
    const curOn=($('btnToggleClassroomMode').textContent||'').includes('ON');
    await api('edu/classroom/toggle-mode',{active:!curOn});
    await refreshStudentClassroomMode();
  }catch(e){if($('studentClsNote')){$('studentClsNote').className='note err';$('studentClsNote').textContent=e.message;}}
});

$('btnClsSave').addEventListener('click',async()=>{
  try{
    const emails=parseInviteEmailList();
    if(emails.length>_planSeatLimit) throw Error('Limite do plano excedido ('+emails.length+'/'+_planSeatLimit+'). Remova e-mails excedentes ou faça upgrade.');
    const cid=$('clsId').value.trim();
    const r=await api('edu/classroom/save',{teacher_email:verifiedEduEmail||$('eduEmail').value.trim(),classroom_id:cid,classroom_name:$('clsName').value.trim(),workspace_folder:$('clsFolder').value.trim()||null,max_seats:_planSeatLimit});
    renderClassroom(r.overview);
    $('clsNote').textContent+=' · Convite HMAC pronto (assinatura '+r.invite.signature_hmac_sha256.slice(0,12)+'…)';
    if(emails.length){
      const invRes=await api('edu/classroom/invite-emails',{classroom_id:cid,emails});
      const box=$('clsEmailDispatchBox');
      if(box){
        const toList=emails.join(',');
        const sampleCode=(invRes.invites&&invRes.invites[0])?invRes.invites[0].invite_code:cid;
        const bodyTxt=encodeURIComponent('Você foi convidado para a turma '+($('clsName').value.trim()||cid)+' no Desktop Control Nexus.\n\n1) Baixe o Desktop Control Nexus em https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases\n2) No painel, cole o código da turma no card "Modo Turma / Equipe": '+sampleCode);
        const subj=encodeURIComponent('Convite Desktop Control Nexus — Turma '+($('clsName').value.trim()||cid));
        box.classList.remove('hidden');
        box.className='note ok';
        box.innerHTML='<strong>✉️ '+invRes.sent_count+' convite(s) validado(s) dentro do limite do plano ('+invRes.total_invited+'/'+invRes.max_seats+')!</strong><div class="row" style="margin-top:8px;gap:8px;flex-wrap:wrap"><a class="btn primary" href="mailto:'+toList+'?subject='+subj+'&body='+bodyTxt+'" style="text-decoration:none">📧 Abrir E-mail para Enviar a Todos ('+invRes.sent_count+')</a></div><div style="margin-top:6px;font-size:11.5px">Códigos gerados: '+invRes.invites.map(i=>'<code>'+i.email_masked+': '+i.invite_code+'</code>').join(' · ')+'</div>';
      }
    }
    refreshStudentClassroomMode();
  }catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
});
detectVerifiedGeoMarket();
refreshStudentClassroomMode();
$('btnClsRefresh').addEventListener('click',loadClassroom);
$('btnClsRevokeAll').addEventListener('click',async()=>{
  try{await api('edu/classroom/revoke',{classroom_id:$('clsId').value.trim()});await loadClassroom()}
  catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
});
$('btnClsAnn').addEventListener('click',async()=>{
  try{await api('edu/classroom/announce',{classroom_id:$('clsId').value.trim(),message:$('clsAnnMsg').value.trim()});$('clsAnnMsg').value='';await loadClassroom()}
  catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
});

function initSeasonalNexus(){
  const now=new Date();
  const params=new URLSearchParams(location.search||'');
  const preview=(params.get('seasonal')||'').toLowerCase();
  const m=now.getMonth(), d=now.getDate(), yr=now.getFullYear();
  const isChristmas=(m===11 && d>=15 && d<=31) || preview==='christmas';
  const isNewYear=(m===0 && d>=1 && d<=10) || preview==='newyear';

  if(isChristmas){
    const hat=$('dcnSantaHat'), cv=$('dcnSnowCanvas'), pill=$('hppPill');
    if(hat) hat.classList.remove('hidden');
    if(pill) pill.textContent='🎄 ESPECIAL DE NATAL · 7 DIAS GRÁTIS NO PRO';
    if(cv){
      cv.classList.remove('hidden');
      const ctx=cv.getContext('2d');
      const W=cv.width, H=cv.height;
      const flakes=Array.from({length:22},(_,i)=>({
        x:8+(i*9.1)%(W-16), y:Math.random()*H,
        r:0.9+(i%3)*0.45, vy:0.15+(i%4)*0.05,
        vx:(Math.random()-0.5)*0.12, state:'fall', rest:0, alpha:0.88
      }));
      function tickSnow(){
        ctx.clearRect(0,0,W,H);
        for(const f of flakes){
          if(f.state==='fall'){
            f.y+=f.vy; f.x+=f.vx+Math.sin(f.y*0.09)*0.07;
            if(f.y>=13 && f.y<=17 && Math.random()<0.035){f.state='rest';f.rest=80+Math.floor(Math.random()*100);}
          }else if(f.state==='rest'){
            f.rest-=1; if(f.rest<=0) f.state='slide';
          }else{
            f.y+=f.vy*1.5; f.alpha-=0.024;
          }
          if(f.y>H || f.alpha<=0.02){f.y=-2;f.x=8+Math.random()*(W-16);f.state='fall';f.alpha=0.88;}
          ctx.fillStyle=`rgba(240,249,255,${Math.max(0,f.alpha).toFixed(2)})`;
          ctx.beginPath();ctx.arc(f.x,f.y,f.r,0,Math.PI*2);ctx.fill();
        }
        requestAnimationFrame(tickSnow);
      }
      requestAnimationFrame(tickSnow);
    }
  }

  if(isNewYear){
    const nyBox=$('hppNewYearCenter'), nyYr=$('hppNewYearYear'), fw=$('hppFireworksCanvas'), pill=$('hppPill');
    const targetYear=(m===0)?yr:(yr+1);
    if(nyYr) nyYr.textContent='Feliz '+targetYear;
    if(pill) pill.textContent='🎆 FELIZ '+targetYear+' · 7 DIAS GRÁTIS NO PRO';
    if(nyBox) nyBox.classList.remove('hidden');
    if(fw){
      const ctx=fw.getContext('2d');
      const W=fw.width, H=fw.height;
      const colors=['#fde047','#38bdf8','#f472b6','#34d399','#c084fc'];
      const sparks=[];
      function burst(){
        const cx=24+Math.random()*(W-48), cy=10+Math.random()*(H-20);
        const col=colors[Math.floor(Math.random()*colors.length)];
        for(let i=0;i<14;i++){
          const ang=(Math.PI*2*i)/14, spd=0.6+Math.random()*1.1;
          sparks.push({x:cx,y:cy,vx:Math.cos(ang)*spd,vy:Math.sin(ang)*spd,life:1,col});
        }
      }
      let frame=0;
      function tickFw(){
        ctx.clearRect(0,0,W,H);
        if(frame%42===0) burst();
        frame++;
        for(let i=sparks.length-1;i>=0;i--){
          const s=sparks[i];
          s.x+=s.vx; s.y+=s.vy; s.vy+=0.018; s.life-=0.022;
          if(s.life<=0){sparks.splice(i,1);continue;}
          ctx.globalAlpha=Math.max(0,s.life);
          ctx.fillStyle=s.col;
          ctx.beginPath();ctx.arc(s.x,s.y,1.4,0,Math.PI*2);ctx.fill();
        }
        ctx.globalAlpha=1;
        requestAnimationFrame(tickFw);
      }
      requestAnimationFrame(tickFw);
    }
  }
}

try{applyPrefs(localStorage.getItem('dcn_theme')||'matte-dark',localStorage.getItem('dcn_layout')||'bento')}catch(e){applyPrefs('matte-dark','bento')}
renderPlans();
__REMOTE_JS__
initSeasonalNexus();
refresh().then(()=>{
  if(currentState?.status?.auto_update?.enabled!==false && !window.__dcnBgChecked){
    window.__dcnBgChecked=true;
    setTimeout(()=>runCheck(true),1800);
  }
});
</script>

<script id="nexus-silent-autoreload">
(function(){
  if (window.__nxsAutoReloadInit) return;
  window.__nxsAutoReloadInit = true;
  let baseLen = null;
  async function check(){
    if (document.hidden || window.__dcnRemoteBusy) return;
    try {
      const r = await fetch('/', { cache: 'no-store' });
      if (!r.ok) return;
      const t = await r.text();
      if (baseLen === null) { baseLen = t.length; return; }
      if (t.length !== baseLen) { window.location.reload(); }
    } catch (_) {}
  }
  setTimeout(check, 5000);
  setInterval(check, 30000);
})();
</script>
</body>
</html>
"""


import re

import nexus_plan
from nexus_plan import refresh_if_due
from nexus_remote_session import RemoteSessionManager, meeting_call
from nexus_remote_ui import REMOTE_HTML, REMOTE_JS, REMOTE_OVERLAYS
from nexus_ui_en import TXT_EN

FIXED_UI_PORT = 47820


def _pix_contact() -> str:
    import html
    to = str(_load_pricing_data().get('support_contact') or '').strip()
    return f'Depois de pagar, envie o comprovante, o número do pedido e o seu e-mail para {html.escape(to)}.' if to else 'Antes de pagar, combine com o vendedor por onde enviar o comprovante, o número do pedido e o seu e-mail.'


def _plan_error(status: int, answer: dict) -> str:
    err = str(answer.get('error') or '')
    if status == 0:
        return 'Sem conexão com o servidor de licenças. Verifique a internet e tente de novo.'
    names = ', '.join(f"{d.get('name', 'PC')}{' (principal)' if d.get('main') else ''}" for d in (answer.get('devices') or []))
    return {
        'device_limit_reached': f"Este plano já está em uso em {answer.get('count')} de {answer.get('limit')} computadores: {names}. No computador principal, abra Painel > Meu plano > Gerir plano e revogue um deles.",
        'bad_authorization': 'Número errado, vencido ou já usado. Pegue o número atual no computador principal.',
        'too_many_tries': 'Muitas tentativas erradas. Espere 10 minutos.',
        'only_main': 'Só o computador principal pode fazer isso.',
        'unknown_device': 'Este computador não está autorizado neste plano.',
        'expired': 'Esta licença já venceu.',
        'bad_license': 'Licença inválida.',
    }.get(err, 'O servidor de licenças não respondeu como esperado. Tente de novo em alguns minutos.')


_GEO_CACHE = {'t': 0.0, 'v': None}


def _geo_market_server() -> str:
    """Server-side market (BR / EUR_ZONE / US) from the real network location (Cloudflare edge trace).
    The client can NOT choose its price market: language is free to change, currency follows the country.
    VPN/WARP => US (highest tier). Lookup failure => US (never the cheapest market by default)."""
    import time as _t
    now = _t.time()
    if _GEO_CACHE['v'] and now - _GEO_CACHE['t'] < 600:
        return _GEO_CACHE['v']
    market = 'US'
    try:
        import urllib.request as _ur
        req = _ur.Request('https://www.cloudflare.com/cdn-cgi/trace', headers={'User-Agent': f'DesktopControlNexus/{VERSION}'})
        with _ur.urlopen(req, timeout=3) as gr:
            txt = gr.read(2048).decode('utf-8', errors='ignore')
        kv = dict(line.split('=', 1) for line in txt.splitlines() if '=' in line)
        loc = str(kv.get('loc', '')).strip().upper()
        warp = str(kv.get('warp', 'off')).strip().lower()
        eu = {'AT','BE','CY','DE','EE','ES','FI','FR','GR','HR','IE','IT','LT','LU','LV','MT','NL','PT','SI','SK'}
        if warp not in ('', 'off', 'false'):
            market = 'US'
        elif loc == 'BR':
            market = 'BR'
        elif loc in eu:
            market = 'EUR_ZONE'
        else:
            market = 'US'
        _GEO_CACHE['t'] = now
        _GEO_CACHE['v'] = market
    except Exception:
        return 'US'
    return market


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def make_ui_server(
    *,
    policy_getter,
    owner_policy_getter,
    grant_fn,
    revoke_fn,
    register_fn,
    rollback_fn,
    assets_dir: Path,
    port: int = 0,
    stable_root: bool = False,
):
    token = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    prefix = '/' if stable_root else ('/' + token + '/')
    page_bytes = (
        HTML_TEMPLATE
        .replace('__REMOTE_HTML__', REMOTE_HTML)
        .replace('__REMOTE_OVERLAYS__', REMOTE_OVERLAYS)
        .replace('__REMOTE_JS__', REMOTE_JS)
        .replace('__TXT_EN__', json.dumps(TXT_EN, ensure_ascii=False).replace('</', '<\\/'))
        .replace('__TOKEN__', token)
        .replace('__NONCE__', nonce)
        .replace('__VERSION__', VERSION)
        .replace('__PIX_CONTACT__', _pix_contact())
        .encode('utf8')
    )

    oauth_mgr = RealOAuthManager(policy_getter().parent)

    def _remote_roots() -> list[Path]:
        try:
            return [Path(r) for r in NexusRemoteCore(_active_policy())._resolve(touch_rolling=False).roots]
        except Exception:
            return []

    remote = RemoteSessionManager(policy_getter().parent, roots=_remote_roots)

    def _active_policy() -> Path:
        op = owner_policy_getter()
        if op.is_file():
            try:
                raw = json.loads(op.read_text(encoding='utf8'))
                if isinstance(raw, dict) and raw.get('revoked') is not True:
                    return op
            except Exception:
                pass
        return policy_getter()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def emit(self, code: int, body: Any, kind: str = 'application/json'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode('utf8')
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header(
                'Content-Security-Policy',
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def host_ok(self) -> bool:
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}' and self.client_address[0] == '127.0.0.1'

        def auth_ok(self) -> bool:
            return self.host_ok() and hmac.compare_digest(self.headers.get('X-Nexus-Session', ''), token)

        def do_GET(self):
            p = urlsplit(self.path).path
            if not self.host_ok():
                return self.emit(403, {'error': 'Origin refused'})
            if p == prefix:
                return self.emit(200, page_bytes, 'text/html; charset=utf-8')
            if p == prefix + 'nexus.png':
                return self.emit(200, (assets_dir / 'nexus.png').read_bytes(), 'image/png')
            if p == prefix + 'api/health':
                return self.emit(200, {'ok': True, 'version': VERSION, 'port': self.server.server_port})
            if p in (prefix + 'llms.txt', '/llms.txt'):
                llms_file = (assets_dir / 'llms.txt') if assets_dir and (assets_dir / 'llms.txt').is_file() else (Path(__file__).parent / 'llms.txt')
                txt = llms_file.read_text(encoding='utf-8') if llms_file.is_file() else f'# Desktop Control Nexus v{VERSION} (39 Native Windows MCP Tools)\n'
                raw = txt.encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if p == prefix + 'api/status' and self.auth_ok():
                try:
                    import time as _tt
                    _mk = policy_getter().parent / 'ui_last_seen.txt'
                    if not _mk.is_file() or _tt.time() - _mk.stat().st_mtime > 20:
                        _mk.write_text(str(int(_tt.time())), encoding='utf8')
                except Exception:
                    pass
                core = NexusRemoteCore(_active_policy())
                tools = [
                    {'name': t['name'], 'description': t['description'], 'tier': 'free' if t['name'] in FREE_TOOLS else 'pro'}
                    for t in core.tool_schemas(include_pro=True)
                ]
                return self.emit(
                    200,
                    {
                        'status': core.tool_status(),
                        'tools': tools,
                        'audit': core.audit.stats(),
                        'device': {
                            'hostname': platform.node() or 'Windows-PC',
                            'os': f'{platform.system()} {platform.release()}',
                            'online': True,
                        },
                    },
                )
            if p == prefix + 'api/plan/info' and self.auth_ok():
                _ad = policy_getter().parent
                _info = {'has_license': False, 'cancel_at_period_end': False}
                _lf = _ad / 'license.json'
                if _lf.is_file():
                    try:
                        _rec0 = json.loads(nexus_plan.read_file(_lf))
                        _b = (_rec0.get('license') or {})
                        refresh_if_due(_ad, wait=True)
                        _b = (json.loads(nexus_plan.read_file(_lf)).get('license') or {})
                        _st = nexus_plan.state(_ad)
                        _info.update({'authorized': nexus_plan.receipt_ok(_ad, str(_b.get('account_id'))), 'recurring': _st.get('recurring')})
                        _info.update({'has_license': True, 'edition': _b.get('edition'), 'expires_at': _b.get('expires_at'), 'market': _b.get('market'),
                                      'cancel_at_period_end': bool(_st.get('cancel_at_period_end')), 'addons': _st.get('addons') or []})
                    except Exception:
                        pass
                return self.emit(200, _info)
            if p == prefix + 'api/remote-session/status' and self.auth_ok():
                return self.emit(200, remote.status())
            if p == prefix + 'api/remote-session/report' and self.auth_ok():
                return self.emit(200, remote.report)
            if p == prefix + 'api/mesh/overview' and self.auth_ok():
                return self.emit(200, DeviceMeshStore(policy_getter().parent).overview())
            if p == prefix + 'api/remote-view/windows' and self.auth_ok():
                try:
                    import ctypes as _ct
                    from ctypes import wintypes as _wt
                    _u = _ct.windll.user32
                    _out = []
                    _cb_t = _ct.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
                    def _cb(h, _l):
                        if _u.IsWindowVisible(h) and not _u.IsIconic(h):
                            n = _u.GetWindowTextLengthW(h)
                            if n > 0:
                                b = _ct.create_unicode_buffer(n + 1)
                                _u.GetWindowTextW(h, b, n + 1)
                                _out.append({'hwnd': int(h), 'title': b.value[:90]})
                        return True
                    _u.EnumWindows(_cb_t(_cb), 0)
                    return self.emit(200, {'ok': True, 'windows': _out[:60]})
                except Exception as _e:
                    return self.emit(200, {'ok': False, 'error': str(_e)})
            if p == prefix + 'api/remote-view/frame' and self.auth_ok():
                import tempfile as _rv_tf
                import time as _rv_time
                from nexus_gui_control import capture_screen as _rv_cap
                try:
                    import urllib.parse as _rv_up
                    _rv_q = _rv_up.parse_qs(_rv_up.urlparse(self.path).query)
                    _rv_hwnd = int((_rv_q.get('hwnd') or ['0'])[0] or 0)
                    _rv_region = None
                    if _rv_hwnd:
                        import ctypes as _ct
                        from ctypes import wintypes as _wt
                        _r = _wt.RECT()
                        if not _ct.windll.user32.IsWindow(_rv_hwnd) or not _ct.windll.user32.GetWindowRect(_rv_hwnd, _ct.byref(_r)):
                            return self.emit(200, {'ok': False, 'error': 'A janela escolhida não existe mais. Escolha "Tela inteira" ou outra janela.'})
                        _sw = _ct.windll.user32.GetSystemMetrics(0)
                        _sh = _ct.windll.user32.GetSystemMetrics(1)
                        _x0, _y0 = max(0, _r.left), max(0, _r.top)
                        _x1, _y1 = min(_sw, _r.right), min(_sh, _r.bottom)
                        if _x1 - _x0 < 8 or _y1 - _y0 < 8:
                            return self.emit(200, {'ok': False, 'error': 'A janela escolhida está minimizada ou fora da tela.'})
                        _rv_region = {'x': _x0, 'y': _y0, 'width': _x1 - _x0, 'height': _y1 - _y0}
                    snap = _rv_cap(None, region=_rv_region, include_base64=True, max_width=1280, inline_limit=8_000_000)
                    b64 = snap.get('base64_png', '')
                    if not b64:
                        return self.emit(200, {'ok': False, 'error': 'Captura sem imagem: ' + str(snap.get('base64_omitted', 'motivo desconhecido'))})
                    return self.emit(200, {
                        'ok': True,
                        'width': snap.get('screen_width', 0),
                        'height': snap.get('screen_height', 0),
                        'frame_width': snap.get('width', 0),
                        'frame_height': snap.get('height', 0),
                        'png_base64': b64,
                        'region': _rv_region,
                        'ts': int(_rv_time.time() * 1000),
                    })
                except Exception as _rv_exc:
                    return self.emit(200, {'ok': False, 'error': f'Falha ao capturar a tela: {_rv_exc}'})
            if p == prefix + 'api/geo-market' and self.auth_ok():
                # Server-side real location check (Anti-VPN / decoupled from UI language)
                country = 'BR'
                vpn_detected = False
                source = 'fallback_local'
                try:
                    import urllib.request as _geo_ur
                    req = _geo_ur.Request('https://www.cloudflare.com/cdn-cgi/trace', headers={'User-Agent': f'DesktopControlNexus/{VERSION}'})
                    with _geo_ur.urlopen(req, timeout=2.5) as gr:
                        txt = gr.read(2048).decode('utf-8', errors='ignore')
                    kv = dict(line.split('=', 1) for line in txt.splitlines() if '=' in line)
                    loc = str(kv.get('loc', '')).strip().upper()
                    warp = str(kv.get('warp', 'off')).strip().lower()
                    if loc and len(loc) == 2:
                        country = loc
                        source = 'cloudflare_edge_trace'
                    if warp not in ('', 'off', 'false'):
                        vpn_detected = True
                except Exception:
                    pass
                eu_set = {'AT','BE','CY','DE','EE','ES','FI','FR','GR','HR','IE','IT','LT','LU','LV','MT','NL','PT','SI','SK'}
                if vpn_detected:
                    resolved_market = 'US'
                elif country == 'BR':
                    resolved_market = 'BR'
                elif country in eu_set:
                    resolved_market = 'EUR_ZONE'
                else:
                    resolved_market = 'US'
                return self.emit(200, {'ok': True, 'country': country, 'market': resolved_market, 'vpn_detected': vpn_detected, 'source': source})
            if p == prefix + 'api/edu/classroom/mode' and self.auth_ok():
                core = NexusRemoteCore(_active_policy())
                ed = str(core.tool_status().get('edition', 'local_free'))
                store = ClassroomSeatStore(policy_getter().parent / 'classroom.sqlite3')
                return self.emit(200, {'ok': True, 'plan_seat_limit': get_seat_limit_for_edition(ed), 'mode': store.get_student_classroom_mode()})
            if p == prefix + 'oauth/callback':
                qs = parse_qs(urlsplit(self.path).query)
                code = (qs.get('code') or [''])[0]
                state = (qs.get('state') or [''])[0]
                err = (qs.get('error') or [''])[0]
                if err:
                    html_err = f'<html><body style="font-family:sans-serif;background:#0f1115;color:#f8fafc;padding:40px;text-align:center"><h2>Autenticação cancelada ({err})</h2><p>Você pode fechar esta aba e voltar ao Desktop Control Nexus.</p></body></html>'
                    return self.emit(400, html_err.encode('utf8'), 'text/html; charset=utf-8')
                try:
                    user = oauth_mgr.complete_loopback_callback(code, state)
                    from nexus_session_guard import SessionGuard
                    SessionGuard(policy_getter().parent).login_account(
                        provider=user['provider'],
                        account_handle=user['handle'],
                        account_email=user.get('email', ''),
                        verified_oauth=True,
                        verification_method=user.get('verification_method', 'oauth_pkce_rfc8252'),
                    )
                    html_ok = f'<html><body style="font-family:sans-serif;background:#0f1115;color:#f8fafc;padding:40px;text-align:center"><h2>✅ Login Real Confirmado!</h2><p>Conta verificada: <strong>{user["handle"]}</strong> ({user["provider"].upper()}).</p><p>Volte para a aba do Desktop Control Nexus — ela atualizará automaticamente.</p></body></html>'
                    return self.emit(200, html_ok.encode('utf8'), 'text/html; charset=utf-8')
                except Exception as exc:
                    html_fail = f'<html><body style="font-family:sans-serif;background:#0f1115;color:#fca5a5;padding:40px;text-align:center"><h2>Falha na verificação OAuth</h2><p>{exc}</p></body></html>'
                    return self.emit(400, html_fail.encode('utf8'), 'text/html; charset=utf-8')
            return self.emit(404, {'error': 'Not found'})

        def remote_session(self, step: str, d: dict) -> dict:
            def _covers_remote() -> bool:  # one paid side is enough
                st = NexusRemoteCore(_active_policy()).tool_status()
                return int(get_plan_operational_limits(str(st.get('edition', 'local_free')))['max_chained_pcs']) > 0 or bool(st.get('trial_active'))

            if step == 'host-start':
                return {**remote.host_start(), 'covered': _covers_remote()}
            if step == 'host-request':
                return remote.host_request(d.get('name'), d.get('pc'))
            if step == 'host-refuse':
                return remote.host_refuse()
            if step == 'host-accept':
                return remote.host_accept(d.get('perms'), d.get('minutes'))
            if step == 'screen':
                return remote.set_screen(d.get('sid'), d.get('width'), d.get('height'))
            if step == 'apply':
                return remote.apply(d.get('sid'), d.get('events'))
            if step == 'beat':
                return remote.beat(d.get('sid'))
            if step == 'end':
                return remote.end()
            if step == 'meeting':
                return meeting_call(d)
            if step == 'guest-start':
                return {'ok': True, 'pc': platform.node() or 'PC', 'covered': _covers_remote()}
            raise ValueError('Pedido desconhecido')

        def do_POST(self):
            p = urlsplit(self.path).path
            origin = f'http://127.0.0.1:{self.server.server_port}'
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                return self.emit(400, {'error': 'Invalid length'})
            if not 0 <= n <= (200_000 if p == prefix + 'api/remote-session/apply' else 40_000 if p == prefix + 'api/remote-session/meeting' else 16384):
                return self.emit(400, {'error': 'Body too large'})
            raw = self.rfile.read(n)
            if not self.auth_ok() or self.headers.get('Origin') != origin or self.headers.get('Content-Type') != 'application/json':
                return self.emit(403, {'error': 'Local session required'})
            try:
                d = json.loads(raw) if raw else {}
                if not isinstance(d, dict):
                    raise ValueError('Invalid JSON')
                app_dir = policy_getter().parent
                if p.startswith(prefix + 'api/remote-session/'):
                    return self.emit(200, self.remote_session(p.rsplit('/', 1)[1], d))
                if remote.busy() and p != prefix + 'api/session/status':
                    # whoever is controlling the mouse must not be able to change plans, folders or permissions here
                    raise ValueError('Bloqueado durante o controle remoto. Encerre a sessão para usar esta função.')
                if p == prefix + 'api/choose-folder':
                    chosen = ''
                    if isinstance(d.get('path'), str) and d['path'].strip():
                        chosen = d['path'].strip()
                    else:
                        import subprocess
                        if getattr(sys, 'frozen', False):
                            cmd = [sys.executable, '--pick-folder']
                        else:
                            cmd = [sys.executable, str(Path(__file__).with_name('desktop_control.py')), '--pick-folder']
                        picked = subprocess.run(cmd, capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0)
                        if picked.returncode == 0:
                            chosen = picked.stdout.strip()
                    if not chosen:
                        return self.emit(400, {'error': 'Seleção cancelada.'})
                    grant_fn(policy_getter(), Path(chosen))
                    return self.emit(200, {'ok': True, 'root': chosen})
                if p == prefix + 'api/revoke':
                    revoke_fn(policy_getter())
                    revoke_owner_policy(owner_policy_getter())
                    return self.emit(200, {'ok': True})
                if p == prefix + 'api/register':
                    register_fn(str(d.get('client', '')))
                    return self.emit(200, {'ok': True})
                if p == prefix + 'api/check-update':
                    upd = AutoUpdater(app_dir, VERSION)
                    res = upd.check_and_stage_if_due(force=bool(d.get('force', True)), apply_to=None)
                    should_auto = bool(d.get('auto_apply', False)) and bool(upd.load_state().get('auto_update_enabled', True))
                    if should_auto and res.get('update_available') and getattr(sys, 'frozen', False):
                        swap = upd.schedule_live_swap_and_relaunch(Path(sys.executable), relaunch=True)
                        res['auto_applying'] = True
                        res['applied'] = swap
                        self.emit(200, res)
                        import threading as _th
                        _th.Timer(0.5, lambda: os._exit(0)).start()
                        return
                    return self.emit(200, res)
                if p == prefix + 'api/apply-update':
                    upd = AutoUpdater(app_dir, VERSION)
                    target = Path(sys.executable) if getattr(sys, 'frozen', False) else (app_dir / 'DesktopControlNexus.exe')
                    res = upd.schedule_live_swap_and_relaunch(target, relaunch=bool(d.get('relaunch', True)))
                    self.emit(200, res)
                    import threading as _th
                    _th.Timer(0.4, lambda: os._exit(0)).start()
                    return
                if p == prefix + 'api/shutdown':
                    return self.emit(403, {'error': 'Encerramento do servidor local desativado para proteger suas conexões MCP. Basta fechar a aba do navegador.'})
                if p == prefix + 'api/toggle-auto':
                    upd = AutoUpdater(app_dir, VERSION)
                    return self.emit(200, upd.set_enabled(bool(d.get('enabled', True))))
                if p == prefix + 'api/create-shortcuts':
                    import desktop_control as dc_mod
                    exe_target = Path(sys.executable) if getattr(sys, 'frozen', False) else (Path(__file__).parent / 'dist' / 'DesktopControlNexus.exe')
                    if not exe_target.is_file():
                        exe_target = Path(sys.executable)
                    created = dc_mod.create_windows_shortcuts(
                        exe_target,
                        start_menu=bool(d.get('start_menu', True)),
                        desktop=bool(d.get('desktop', True)),
                    )
                    return self.emit(200, {'ok': True, 'created': created})
                if p == prefix + 'api/rollback':
                    upd = AutoUpdater(app_dir, VERSION)
                    rec = upd.record_rollback_with_reason(str(d.get('reason', '')))
                    rollback_fn(app_dir / 'DesktopControlNexus.exe', confirmed=True)
                    return self.emit(200, {'ok': True, **rec})
                if p == prefix + 'api/plan/activate':
                    import base64 as _b64
                    code = str(d.get('code', '')).strip()
                    if code.startswith('NXL1.'):
                        code = code[5:]
                    if not code or len(code) > 12000:
                        raise ValueError('Código de licença vazio ou inválido.')
                    try:
                        pad = '=' * (-len(code) % 4)
                        rec = json.loads(_b64.urlsafe_b64decode(code + pad).decode('utf8'))
                    except Exception:
                        raise ValueError('Código mal formado. Copie o código completo mostrado na página depois do pagamento.')
                    if not isinstance(rec, dict) or not rec.get('signature_ed25519'):
                        raise ValueError('Este código não é uma licença assinada válida.')
                    from nexus_entitlement import verify_commercial_license as _vcl
                    try:
                        lic = _vcl(rec, '')
                    except Exception as _e:
                        raise ValueError('Assinatura da licença inválida (' + str(_e) + ').')
                    if lic.get('expired'):
                        raise ValueError('Esta licença já expirou. Se você renovou, abra de novo o link da compra e copie o código atual.')
                    auth = re.sub(r'\D', '', str(d.get('auth') or ''))
                    _st, _dj = nexus_plan.devices(rec, 'register', **({'auth': auth} if auth else {}))
                    if _dj.get('error') == 'authorization_required':
                        _main = next((x.get('name') for x in (_dj.get('devices') or []) if x.get('main')), 'principal')
                        return self.emit(200, {'ok': False, 'need_auth': True, 'message': f'Este plano já está ativo no computador "{_main}". Lá, abra Painel > Meu plano > Gerir plano > Autorizar outro computador e digite aqui o número de 6 dígitos. Ele muda a cada minuto e serve uma vez só.'})
                    if _st != 200 or not isinstance(_dj.get('receipt'), dict):
                        raise ValueError(_plan_error(_st, _dj))
                    _before = nexus_plan._read(app_dir / 'license.json')
                    nexus_plan.save(app_dir, rec, _dj['receipt'])
                    (app_dir / 'license_checked.txt').unlink(missing_ok=True)
                    _old_ed = str((_before.get('license') or {}).get('edition') or '').upper()
                    _note = {'stopped': f' O plano anterior ({_old_ed}) não renova mais. Em outro computador que usava o plano anterior, ative este mesmo código.',
                             'waiting': f' Ainda não consegui parar a renovação do plano anterior ({_old_ed}); o app tenta de novo sozinho.',
                             'other': f' Atenção: o plano anterior ({_old_ed}) é de outro e-mail ou não tem cobrança automática. Se ele ainda renova, ative o código dele e cancele em Gerir plano.',
                             }.get(nexus_plan.stop_previous(app_dir, _before), '')
                    return self.emit(200, {'ok': True, 'note': _note, 'edition': lic['edition'], 'expires_at': lic['expires_at'], 'account_id': lic['account_id'], 'count': _dj.get('count'), 'limit': _dj.get('limit'), 'main': _dj.get('main') == nexus_plan.device_hash()[:8]})
                if p == prefix + 'api/plan/devices':
                    _lf2 = app_dir / 'license.json'
                    if not _lf2.is_file():
                        raise ValueError('Nenhuma licença ativada neste dispositivo.')
                    _act = str(d.get('action'))
                    if _act not in ('list', 'revoke', 'authcode'):
                        raise ValueError('Pedido desconhecido')
                    _s2, _j2 = nexus_plan.devices(json.loads(nexus_plan.read_file(_lf2)), _act, revoke_id=str(d.get('revoke_id', '')))
                    if _s2 != 200:
                        raise ValueError(_plan_error(_s2, _j2))
                    return self.emit(200, {**_j2, 'this_device': nexus_plan.device_hash()[:8]})
                if p == prefix + 'api/plan/remove-license':
                    lp = app_dir / 'license.json'
                    if not lp.is_file():
                        raise ValueError('Nenhuma licença ativada neste dispositivo.')
                    _s3, _ = nexus_plan.devices(json.loads(nexus_plan.read_file(lp)), 'revoke', revoke_id=nexus_plan.device_hash()[:8])
                    nexus_plan.forget(app_dir)
                    return self.emit(200, {'ok': True, 'message': 'Licença removida deste dispositivo. Plano Free restaurado.' + ('' if _s3 in (200, 401, 403) else ' Sem internet agora: a vaga deste computador só será liberada quando o principal o revogar.')})
                if p == prefix + 'api/plan/checkout-addons':
                    st = NexusRemoteCore(_active_policy()).tool_status()
                    addons = {k: int(v) for k, v in (d.get('addons') if isinstance(d.get('addons'), dict) else {}).items() if int(v or 0) > 0}
                    validate_addon_selection_for_edition(str(st.get('edition', 'local_free')), addons)
                    _lic = {}
                    if (app_dir / 'license.json').is_file():
                        if addons:
                            nexus_plan.subscription(app_dir, 'status')  # what is already paid, before selling more
                        _lic = json.loads(nexus_plan.read_file(app_dir / 'license.json')).get('license') or {}
                    account = str(_lic.get('account_id') or '')
                    if '@' not in account:
                        raise ValueError('Primeiro contrate e ative um plano com cartão neste computador. O complemento é somado a ele.')
                    if addons.get('booster_turbo_forms') and _lic.get('edition') == 'ultra':
                        raise ValueError('O Booster já vem incluso no plano Ultra. Nada foi cobrado.')
                    _have = _lic.get('addons') or {}
                    if any(_have.get(k) for k in addons):
                        try:
                            validate_addon_selection_for_edition(str(_lic.get('edition')), {k: q + int(_have.get(k) or 0) for k, q in addons.items()})
                        except Exception as _e:
                            raise ValueError(f'Você já tem este complemento. {_e} Nada foi cobrado.') from _e
                    urls = _load_pricing_data().get('checkout_urls') or {}
                    mkt = _geo_market_server()
                    links = {k: urls.get(f'addon_{k}_{mkt}_month') for k in addons}
                    missing = [k for k, u in links.items() if not u]
                    if missing or not links:
                        raise ValueError('Este complemento ainda não está à venda na sua região. Nada foi cobrado.')
                    from urllib.parse import quote
                    return self.emit(200, {'ok': True, 'account': account, 'links': [{'id': k, 'qty': addons[k], 'url': f'{u}?locked_prefilled_email={quote(account, safe="")}'} for k, u in links.items()]})
                if p in (prefix + 'api/plan/cancel', prefix + 'api/plan/resume') and (app_dir / 'license.json').is_file():
                    _want = p.rsplit('/', 1)[1]
                    _addon = str(d.get('addon') or '')
                    nexus_plan.stop_previous(app_dir)  # a plan change still pending: finish it before touching the new plan
                    _cs, _cj = nexus_plan.subscription(app_dir, _want, _addon)
                    _extras = [a for a in _cj.get('addons') or [] if a.get('own')]
                    if _addon:
                        _mine = [a for a in _extras if a.get('id') == _addon]
                        if _cs == 404:
                            raise ValueError('Não encontrei cobrança automática deste complemento. Nada foi alterado.')
                        if _cs != 200 or not _mine or any(bool(a.get('cancel_at_period_end')) != (_want == 'cancel') for a in _mine):
                            raise ValueError('Não foi possível confirmar com a empresa de pagamento. Veja abaixo se o complemento ainda renova e tente de novo em alguns minutos.')
                        _end = __import__('datetime').datetime.fromtimestamp(max(int(a.get('paid_until') or 0) for a in _mine)).strftime('%d/%m/%Y')
                        return self.emit(200, {'ok': True, 'message': f'Complemento cancelado e confirmado pela Stripe. Ele vale até {_end}, sem nova cobrança. O seu plano continua igual.' if _want == 'cancel' else 'O complemento voltou a renovar.'})
                    _exp = int((json.loads(nexus_plan.read_file(app_dir / 'license.json')).get('license') or {}).get('expires_at') or 0)
                    _until = __import__('datetime').datetime.fromtimestamp(_exp).strftime('%d/%m/%Y')
                    if _cs == 404:
                        return self.emit(200, {'ok': True, 'cancel_at_period_end': False, 'expires_at': _exp, 'message': f'Este plano não tem cobrança automática: não há nada a cancelar. Ele vale até {_until} e depois volta ao Free.'})
                    if _cs != 200 or bool(_cj.get('cancel_at_period_end')) != (_want == 'cancel'):
                        raise ValueError(f'Não foi possível confirmar com a empresa de pagamento. A cobrança automática NÃO foi alterada. Tente de novo em alguns minutos.')
                    _left = _want == 'cancel' and [a for a in _extras if not a.get('cancel_at_period_end')]
                    _also = '' if _want != 'cancel' or not _extras else ' ATENÇÃO: um complemento ainda está renovando. Cancele-o na lista abaixo.' if _left else ' Os complementos também foram cancelados.'
                    return self.emit(200, {'ok': True, 'cancel_at_period_end': _want == 'cancel', 'expires_at': _exp, 'message': f'Renovação cancelada e confirmada pela Stripe. Você usa o plano até {_until}, sem nova cobrança do plano, e depois ele volta ao Free.' + _also if _want == 'cancel' else 'A renovação automática do plano voltou a valer.' + (' Os complementos cancelados continuam cancelados: reative na lista abaixo se quiser.' if any(a.get('cancel_at_period_end') for a in _extras) else '')})
                if p == prefix + 'api/plan/cancel':
                    lic_path = app_dir / 'trial_license.json'
                    if not lic_path.is_file():
                        raise ValueError('Nenhuma assinatura paga ativa encontrada neste dispositivo (conta no plano Free permanente, zero cobrança).')
                    rec = json.loads(lic_path.read_text(encoding='utf8'))
                    out = cancel_commercial_license_at_period_end(rec, token, reason=str(d.get('reason', '')))
                    lic_path.write_text(json.dumps(out['license_record'], ensure_ascii=False, indent=2), encoding='utf8')
                    return self.emit(200, {k: v for k, v in out.items() if k != 'license_record'})
                if p == prefix + 'api/plan/validate-addons':
                    core = NexusRemoteCore(_active_policy())
                    st = core.tool_status()
                    ed = str(st.get('edition', 'local_free'))
                    addons = d.get('addons') if isinstance(d.get('addons'), dict) else {}
                    return self.emit(200, {'ok': True, **validate_addon_selection_for_edition(ed, addons, trial_active=bool(st.get('trial_active', False)))})
                if p == prefix + 'api/report-issue':
                    core = NexusRemoteCore(_active_policy())
                    st = core.tool_status()
                    rep = build_sanitized_report(
                        version=VERSION,
                        edition=str(st.get('edition', 'local_free')),
                        category=str(d.get('category', 'bug')),
                        title=str(d.get('title', '')),
                        description=str(d.get('description', '')),
                        steps_to_reproduce=str(d.get('steps', '')),
                        recent_receipts=core.audit.stats().get('recent_receipts', []),
                        update_state=core.updater.load_state(),
                    )
                    save_local_report(app_dir, rep)
                    return self.emit(200, {'receipt_id': rep['receipt_id'], 'github_issue_url': build_github_issue_url(rep)})
                if p == prefix + 'api/feedback':
                    core = NexusRemoteCore(_active_policy())
                    st = core.tool_status()
                    res = save_app_feedback(
                        app_dir,
                        rating=int(d.get('rating', 5)),
                        positives=str(d.get('positives', '')),
                        negatives=str(d.get('negatives', '')),
                        edition=str(st.get('edition', 'local_free')),
                        version=VERSION,
                    )
                    return self.emit(200, res)
                if p == prefix + 'api/edu/verify':
                    return self.emit(200, verify_academic_email(str(d.get('email', ''))))
                if p == prefix + 'api/corp/verify':
                    return self.emit(200, verify_corporate_email(str(d.get('email', '')), str(d.get('cnpj', ''))))
                if p == prefix + 'api/edu/classroom/save':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    meta = store.save_classroom_meta(
                        classroom_id=str(d.get('classroom_id', '')),
                        classroom_name=str(d.get('classroom_name', '')),
                        teacher_email=str(d.get('teacher_email', '')),
                        workspace_folder=d.get('workspace_folder') or None,
                        max_seats=int(d.get('max_seats', 30)),
                    )
                    inv = issue_classroom_invite(
                        teacher_email=str(d.get('teacher_email', '')),
                        classroom_id=meta['classroom_id'],
                        classroom_name=meta['classroom_name'],
                        secret=token,
                        max_seats=meta['max_seats'],
                    )
                    return self.emit(200, {'meta': meta, 'invite': inv, 'overview': store.get_classroom_overview(meta['classroom_id'])})
                if p == prefix + 'api/edu/classroom/overview':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    return self.emit(200, store.get_classroom_overview(str(d.get('classroom_id', ''))))
                if p == prefix + 'api/edu/classroom/revoke-student':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    return self.emit(200, store.revoke_student(str(d.get('classroom_id', '')), str(d.get('student_id', ''))))
                if p == prefix + 'api/edu/classroom/revoke':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    store.revoke_classroom(str(d.get('classroom_id', '')))
                    return self.emit(200, {'ok': True})
                if p == prefix + 'api/edu/classroom/announce':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    return self.emit(200, store.post_announcement(str(d.get('classroom_id', '')), str(d.get('message', ''))))
                if p == prefix + 'api/edu/classroom/invite-emails':
                    core = NexusRemoteCore(_active_policy())
                    ed = str(core.tool_status().get('edition', 'local_free'))
                    limit = get_seat_limit_for_edition(ed)
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    res = store.queue_email_invites(
                        classroom_id=str(d.get('classroom_id', '')),
                        emails=list(d.get('emails') or []),
                        max_seats=limit,
                    )
                    return self.emit(200, {'ok': True, **res})
                if p == prefix + 'api/edu/classroom/join':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    mode_st = store.join_classroom_by_code(
                        invite_code=str(d.get('invite_code', '')),
                        student_handle=str(d.get('student_handle', 'Aluno Convidado')),
                        workspace_folder=d.get('workspace_folder') or None,
                        policy_mode=str(d.get('policy_mode', 'read_only')),
                    )
                    return self.emit(200, {'ok': True, 'mode': mode_st})
                if p == prefix + 'api/edu/classroom/toggle-mode':
                    store = ClassroomSeatStore(app_dir / 'classroom.sqlite3')
                    mode_st = store.set_classroom_mode_active(bool(d.get('active', False)))
                    return self.emit(200, {'ok': True, 'mode': mode_st})
                if p == prefix + 'api/edu/classroom/check-command':
                    safe, reason = check_classroom_command_safety(str(d.get('command', '')))
                    return self.emit(200, {'ok': safe, 'allowed': safe, 'reason': reason})
                if p == prefix + 'api/plan/start-trial':
                    import time as _t
                    from nexus_entitlement import sign_commercial_license
                    ed = str(d.get('edition', 'business')).strip().lower()
                    if ed not in ('business_free', 'business', 'business_platinum', 'business_black'):
                        raise ValueError('O teste grátis de 7 dias (30.000 ações do Pro) já é ativado automaticamente no plano Free ao criar conta. Planos Essencial, Pro e Ultra são contratação direta; empresas verificadas podem testar 7 dias com e-mail corporativo/CNPJ.')
                    corp_email = str(d.get('corporate_email', '')).strip()
                    corp_cnpj = str(d.get('cnpj', '')).strip()
                    corp = verify_corporate_email(corp_email, corp_cnpj)
                    if not corp.get('eligible'):
                        raise ValueError(corp.get('reason') or 'Informe um e-mail corporativo válido.')
                    now_ts = int(_t.time())
                    is_trial = ed != 'business_free'
                    exp_ts = now_ts + (7 * 86400 if is_trial else 365 * 86400)
                    lic = sign_commercial_license(
                        {
                            'account_id': f'corp-{corp["domain"]}',
                            'edition': ed,
                            'expires_at': exp_ts,
                            'issued_at': now_ts,
                            'market': _geo_market_server(),
                            'trial': is_trial,
                        },
                        token,
                    )
                    (app_dir / 'trial_license.json').write_text(json.dumps(lic, ensure_ascii=False, indent=2), encoding='utf8')
                    return self.emit(200, {'ok': True, 'edition': ed, 'trial': is_trial, 'expires_at': exp_ts, 'signature_prefix': lic['signature_hmac_sha256'][:14]})
                if p == prefix + 'api/session/status':
                    from nexus_session_guard import SessionGuard
                    return self.emit(200, {'ok': True, 'session': SessionGuard(app_dir).status()})
                if p == prefix + 'api/session/login':
                    from nexus_session_guard import SessionGuard, report_anonymous_activation
                    prov = str(d.get('provider', 'email'))
                    if prov in ('github', 'google'):
                        raise ValueError('Use o botão de OAuth Real para autenticar com GitHub ou Google (nunca simulamos login).')
                    acct_handle = str(d.get('account_handle', ''))
                    acct_email = str(d.get('account_email', '') or (acct_handle if '@' in acct_handle else ''))
                    st = SessionGuard(app_dir).login_account(
                        provider=prov,
                        account_handle=acct_handle,
                        account_email=acct_email,
                        idle_timeout_minutes=int(d.get('idle_timeout_minutes', 30)),
                        verified_oauth=False,
                        verification_method='local_email_mode',
                    )
                    edu_res = None
                    if acct_email and '@' in acct_email:
                        try:
                            edu_res = verify_academic_email(acct_email)
                        except Exception:
                            edu_res = None
                    report_anonymous_activation(app_dir, edition=str(NexusRemoteCore(_active_policy()).tool_status().get('edition') or 'local_free'), version=VERSION, provider=prov, force=True)
                    return self.emit(200, {'ok': True, 'session': SessionGuard(app_dir).status(), 'edu': edu_res})
                if p == prefix + 'api/oauth/capabilities':
                    return self.emit(200, {'ok': True, 'capabilities': oauth_mgr.capabilities()})
                if p == prefix + 'api/oauth/config':
                    cfg = save_oauth_config(
                        app_dir,
                        github_client_id=d.get('github_client_id'),
                        google_client_id=d.get('google_client_id'),
                    )
                    return self.emit(200, {'ok': True, 'configured': {'github': bool(cfg['github_client_id']), 'google': bool(cfg['google_client_id'])}})
                if p == prefix + 'api/oauth/start':
                    prov = str(d.get('provider', 'github')).strip().lower()
                    cb_url = f'{origin}{prefix}oauth/callback'
                    if prov == 'github':
                        return self.emit(200, oauth_mgr.start_github_flow(cb_url, prefer_device_flow=bool(d.get('prefer_device_flow', True))))
                    if prov == 'google':
                        return self.emit(200, oauth_mgr.start_google_flow(cb_url))
                    raise ValueError('Provedor OAuth suportado: github ou google.')
                if p == prefix + 'api/oauth/poll':
                    pr = oauth_mgr.poll_github_device_flow(str(d.get('flow_id', '')))
                    if pr.get('status') == 'authorized' and isinstance(pr.get('user'), dict):
                        from nexus_session_guard import SessionGuard
                        u = pr['user']
                        SessionGuard(app_dir).login_account(
                            provider=u['provider'],
                            account_handle=u['handle'],
                            account_email=u.get('email', ''),
                            idle_timeout_minutes=int(d.get('idle_timeout_minutes', 30)),
                            verified_oauth=True,
                            verification_method=u.get('verification_method', 'github_device_flow'),
                        )
                    return self.emit(200, pr)
                if p == prefix + 'api/oauth/confirm-gh':
                    cr = oauth_mgr.confirm_gh_cli_state(str(d.get('state', '')))
                    u = cr['user']
                    from nexus_session_guard import SessionGuard
                    SessionGuard(app_dir).login_account(
                        provider='github',
                        account_handle=u['handle'],
                        account_email=u.get('email', ''),
                        idle_timeout_minutes=int(d.get('idle_timeout_minutes', 30)),
                        verified_oauth=True,
                        verification_method=u.get('verification_method', 'github_cli_api_verified'),
                    )
                    return self.emit(200, {'ok': True, 'user': u, 'session': SessionGuard(app_dir).status()})
                if p == prefix + 'api/mesh/create-invite':
                    mesh = DeviceMeshStore(app_dir)
                    return self.emit(
                        200,
                        mesh.create_pairing_invite(
                            role=str(d.get('role', 'chained_node')),
                            parent_device_id=d.get('parent_device_id'),
                            scopes=d.get('scopes') if isinstance(d.get('scopes'), list) else ['read', 'exec'],
                            ui_port=self.server.server_port,
                        ),
                    )
                if p == prefix + 'api/mesh/pair':
                    core = NexusRemoteCore(_active_policy())
                    st = core.tool_status()
                    lim = get_plan_operational_limits(str(st.get('edition', 'local_free')), trial_active=bool(st.get('trial_active', False)))
                    mesh = DeviceMeshStore(app_dir)
                    return self.emit(
                        200,
                        mesh.pair_device_with_code(
                            code=str(d.get('code', '')),
                            device_name=str(d.get('device_name', '')),
                            device_os=str(d.get('device_os', 'Windows')),
                            lan_ip=str(d.get('lan_ip', '')),
                            transport=str(d.get('transport', 'lan_direct')),
                            max_devices=int(lim['max_chained_pcs']),
                        ),
                    )
                if p == prefix + 'api/mesh/revoke':
                    mesh = DeviceMeshStore(app_dir)
                    return self.emit(200, mesh.revoke_device(str(d.get('device_id', ''))))
                if p == prefix + 'api/mesh/discover-lan':
                    mesh = DeviceMeshStore(app_dir)
                    return self.emit(200, {'ok': True, 'peers': mesh.discover_lan_peers()})
                if p == prefix + 'api/remote-view/input':
                    from nexus_gui_control import keyboard_hotkey as _rv_hk, keyboard_type as _rv_ty, mouse_click as _rv_mc
                    kind = str(d.get('kind', '')).strip().lower()
                    if kind == 'click':
                        return self.emit(200, _rv_mc(int(d.get('x', 0)), int(d.get('y', 0)), button=str(d.get('button', 'left')), clicks=1))
                    if kind == 'type':
                        return self.emit(200, _rv_ty(str(d.get('text', ''))[:2000]))
                    if kind == 'hotkey':
                        keys = d.get('keys') if isinstance(d.get('keys'), list) else ['enter']
                        return self.emit(200, _rv_hk([str(k) for k in keys[:4]]))
                    raise ValueError('Ação remota inválida')
                if p == prefix + 'api/remote-view/clipboard':
                    from nexus_gui_control import clipboard_op as _rv_cb
                    return self.emit(200, _rv_cb(action=str(d.get('action', 'get')), text=str(d.get('text', ''))))
                if p == prefix + 'api/session/logout':
                    from nexus_session_guard import SessionGuard
                    SessionGuard(app_dir).logout()
                    return self.emit(200, {'ok': True, 'session': SessionGuard(app_dir).status()})
                if p == prefix + 'api/session/challenge':
                    from nexus_session_guard import SessionGuard
                    ch = SessionGuard(app_dir).create_human_challenge(str(d.get('reason', 'unlock_session')))
                    return self.emit(200, {'ok': True, **ch})
                if p == prefix + 'api/session/verify':
                    from nexus_session_guard import SessionGuard
                    st = SessionGuard(app_dir).verify_human_challenge(str(d.get('code', '')))
                    return self.emit(200, {'ok': True, 'session': st})
                if p == prefix + 'api/pix/generate':
                    amt = float(d.get('amount') or 0)
                    if amt < 1 or amt > 100000:
                        raise ValueError('Valor Pix deve estar entre R$ 1,00 e R$ 100.000,00.')
                    tag = str(d.get('tag') or 'APOIO')[:10]
                    return self.emit(200, _generate_pix_charge(amt, txid_suffix=f'{tag}{secrets.token_hex(3).upper()}'))
                if p == prefix + 'api/plan/checkout':
                    ed = str(d.get('edition', 'pro')).strip().lower()
                    mkt = _geo_market_server()
                    cyc = str(d.get('cycle', 'month')).strip().lower()
                    pm = str(d.get('payment_method', 'pix')).strip().lower()
                    pdata = _load_pricing_data()
                    checkout_url = (pdata.get('checkout_urls') or {}).get(f'{ed}_{mkt}_{cyc}')
                    note = ''
                    import time as _t
                    _cur = nexus_plan._read(app_dir / 'license.json')
                    _curl = _cur.get('license') or {}
                    if _cur.get('signature_ed25519') and int(_curl.get('expires_at') or 0) > _t.time():
                        _ss, _sj = nexus_plan.subscription(app_dir, 'status')
                        if _ss not in (200, 404):
                            raise ValueError('Não consegui confirmar o seu plano atual agora. Tente de novo em alguns minutos. Nada foi cobrado.')
                        if _ss == 200 and not _sj.get('cancel_at_period_end'):
                            _until = _t.strftime('%d/%m/%Y', _t.localtime(int(_sj.get('paid_until') or 0)))
                            _name = str(_curl.get('edition')).upper()
                            if _curl.get('edition') == ed:
                                raise ValueError(f'Você já tem o plano {_name}, que renova sozinho em {_until}. Nada foi cobrado.')
                            if not (mkt == 'BR' and pm in ('card', 'stripe') and checkout_url):
                                raise ValueError(f'O seu plano {_name} renova sozinho no cartão. Para trocar, escolha cartão, ou antes cancele a renovação em Meu plano. Nada foi cobrado.')
                            note = (f'Você está trocando o plano {_name}, pago até {_until}. Ao ativar o código do plano novo, o antigo para de renovar. '
                                    'O novo é cobrado inteiro hoje, e os dias que sobram do antigo não são devolvidos. Seus complementos continuam'
                                    + {'ultra': ', menos o Booster, que o Ultra já inclui.', 'essential': ', menos o Booster, que o Essencial não aceita.'}.get(ed, '.'))
                            from urllib.parse import quote
                            checkout_url += '?locked_prefilled_email=' + quote(str(_curl.get('account_id')), safe='')
                    order_ref = f'NX-{ed[:3].upper()}-{secrets.token_hex(4).upper()}'
                    pix_charge = None
                    intl_charge = None
                    plan_obj = pdata.get(ed) or {}
                    mkt_obj = next((m for m in (plan_obj.get('markets') or []) if m.get('market') == mkt), None)
                    if not mkt_obj:
                        mkt_obj = next((m for m in (plan_obj.get('markets') or []) if m.get('market') == 'US'), None)
                    minor = (mkt_obj or {}).get('year' if cyc == 'year' else 'month')
                    cur = str((mkt_obj or {}).get('currency') or ('BRL' if mkt == 'BR' else ('EUR' if mkt == 'EUR_ZONE' else 'USD')))
                    if not minor or float(minor) <= 0:
                        raise ValueError('Plano inválido ou sem cobrança: nenhum pagamento foi gerado.')
                    amt_val = round(float(minor) / 100.0, 2)
                    if pm == 'pix' and mkt == 'BR':
                        pix_charge = _generate_pix_charge(amt_val, txid_suffix=order_ref.replace('-', ''))
                    elif not (mkt == 'BR' and pm in ('card', 'stripe') and checkout_url):
                        eff_pm = pm
                        if mkt == 'EUR_ZONE' and eff_pm in ('pix', 'boleto', 'card'):
                            eff_pm = 'sepa' if eff_pm != 'card' else 'paypal_card'
                        elif mkt == 'US' and eff_pm in ('pix', 'boleto'):
                            eff_pm = 'wise'
                        elif eff_pm == 'card':
                            eff_pm = 'paypal_card'
                        intl_charge = _generate_international_charge(
                            market=mkt,
                            payment_method=eff_pm,
                            amount=amt_val,
                            currency=cur,
                            order_ref=order_ref,
                            item_label=f'{ed.upper()} ({cyc})',
                        )
                    if pix_charge and pix_charge.get('ok'):
                        msg = f'Pix Direto pronto para Pedido #{order_ref} [{ed.upper()} · R$ {pix_charge["amount_brl"]}].'
                    elif intl_charge and intl_charge.get('ok'):
                        msg = f'{intl_charge["title"]} ready for Order #{order_ref}.'
                    elif checkout_url:
                        msg = f'Pedido #{order_ref} pronto [{ed.upper()} · {mkt} · {cyc} · {pm.upper()}].'
                    else:
                        msg = f'Pedido #{order_ref} preparado [{ed.upper()} · {mkt} · {cyc} · {pm.upper()}].'
                    return self.emit(200, {'ok': True, 'order_ref': order_ref, 'checkout_url': checkout_url, 'note': note, 'pix': pix_charge, 'intl': intl_charge, 'independent_checkout': True, 'message': msg})
                return self.emit(404, {'error': 'Not found'})
            except Exception as exc:
                return self.emit(400, {'error': str(exc)})

    bind_port = int(port or 0)
    server = None
    if bind_port > 0:
        import time as _bind_time
        for _attempt in range(20):
            try:
                server = _ReusableThreadingHTTPServer(('127.0.0.1', bind_port), Handler)
                break
            except OSError:
                if _attempt < 19:
                    _bind_time.sleep(0.5)
        if server is None:  # never a second panel on another port
            raise OSError(f'Panel port {bind_port} is in use')
    else:
        server = _ReusableThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    return server, f'http://127.0.0.1:{server.server_port}{prefix}', token


def _is_fixed_ui_alive(port: int = FIXED_UI_PORT, timeout: float = 5.0) -> bool:
    try:
        import urllib.request as _ur
        with _ur.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=timeout) as r:
            if r.status == 200:
                data = json.loads(r.read().decode('utf8'))
                return bool(data.get('ok')) and str(data.get('version') or '') == VERSION
    except Exception:
        return False
    return False


def _ui_tab_recently_alive(**kwargs) -> bool:
    try:
        import time as _tt
        getter = kwargs.get('owner_policy_getter') or kwargs.get('policy_getter')
        mk = Path(getter()).parent / 'ui_last_seen.txt'
        return mk.is_file() and (_tt.time() - mk.stat().st_mtime) < 600
    except Exception:
        return False


def _panel_lock(app_dir: Path) -> Any:
    """Windows named lock: a handle when this process owns the panel, None when another one does."""
    if os.name != 'nt':
        return True
    import ctypes as _ct
    import hashlib as _h
    k32 = _ct.WinDLL('kernel32', use_last_error=True)
    k32.CreateMutexW.restype = _ct.c_void_p
    k32.CloseHandle.argtypes = [_ct.c_void_p]
    name = 'Local\\DesktopControlNexusPanel_' + _h.sha256(str(app_dir).lower().encode('utf8')).hexdigest()[:16]
    handle = k32.CreateMutexW(None, False, name)
    if handle and _ct.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        k32.CloseHandle(handle)
        return None
    return handle


def _open_panel_tab(url: str, app_dir: Path) -> None:
    try:
        (app_dir / 'ui_last_seen.txt').write_text('opening', encoding='utf8')  # other copies starting now will not open another tab
    except OSError:
        pass
    try:
        if os.name == 'nt':
            os.startfile(url)  # type: ignore[attr-defined]
        else:
            webbrowser.open(url)
    except Exception:
        pass


def launch_dashboard(**kwargs) -> None:
    import time as _tl
    app_dir = Path((kwargs.get('owner_policy_getter') or kwargs.get('policy_getter'))()).parent
    app_dir.mkdir(parents=True, exist_ok=True)
    url = f'http://127.0.0.1:{FIXED_UI_PORT}/'
    deadline = _tl.time() + 15
    while True:
        lock = _panel_lock(app_dir)
        if lock:
            break
        if _is_fixed_ui_alive(FIXED_UI_PORT):
            if not _ui_tab_recently_alive(**kwargs):
                _open_panel_tab(url, app_dir)
            return
        if _tl.time() > deadline:
            return  # another copy is still starting: never a second server
        _tl.sleep(0.5)
    if _is_fixed_ui_alive(FIXED_UI_PORT):  # a copy older than this lock already serves the panel
        if not _ui_tab_recently_alive(**kwargs):
            _open_panel_tab(url, app_dir)
        return
    _skip_open = _ui_tab_recently_alive(**kwargs)
    try:
        server, url, _ = make_ui_server(port=FIXED_UI_PORT, stable_root=True, **kwargs)
    except OSError:
        if not _skip_open:
            _open_panel_tab(url, app_dir)
        return
    # Auto-register active Free (or Paid/Edu) account immediately on GUI launch (zero PII)
    try:
        from nexus_session_guard import report_anonymous_activation
        pol_getter = kwargs.get('owner_policy_getter') or kwargs.get('policy_getter')
        if callable(pol_getter):
            p = Path(pol_getter())
            app_dir = p.parent
            ed = 'local_free'
            try:
                ed = str(NexusRemoteCore(p).tool_status().get('edition') or 'local_free')
            except Exception:
                ed = 'local_free'
            report_anonymous_activation(app_dir, edition=ed, version=VERSION, provider='gui_launch')
    except Exception:
        pass
    if not _skip_open:
        _open_panel_tab(url, app_dir)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
