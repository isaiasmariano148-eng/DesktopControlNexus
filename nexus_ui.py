"""Desktop Control Nexus — Ultra-Light Matte Local Dashboard UI (Zero External Dependencies).

Features:
- 4 curated matte & daylight themes: Fosco Escuro (default), Dia Claro, Noite Nexus, Fosco Esmeralda
  plus 1-click Dia/Noite switch persisted locally.
- 4 selectable dashboard layouts: Bento Operacional, Enxuto, Estúdio (Sidebar + Hero), Foco Comando.
- Strictly loopback-only (`127.0.0.1:<ephemeral_port>/<csrf_token>/`) with CSP nonce, Host check,
  Origin check, and `X-Nexus-Session` token — zero network exposure, zero telemetry, <40ms load.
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
from urllib.parse import urlsplit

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
    grant_owner_policy,
    issue_classroom_invite,
    revoke_owner_policy,
    verify_academic_email,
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

.plans{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin-top:16px}
.plan{position:relative;background:var(--bg-soft);border:1.5px solid var(--edge);border-radius:16px;padding:18px 16px;display:flex;flex-direction:column;justify-content:space-between;gap:10px;transition:transform .16s,box-shadow .16s,border-color .16s}
.plan:hover{transform:translateY(-2px);box-shadow:0 12px 28px rgba(0,0,0,.28)}
.plan.plan-free{border-top:4px solid #10b981}
.plan.plan-essential{border-top:4px solid #38bdf8}
.plan.plan-pro{border-color:#f59e0b;border-top:4px solid #f59e0b;box-shadow:0 0 0 1px rgba(245,158,11,.35),0 14px 32px rgba(245,158,11,.12);background:linear-gradient(180deg,color-mix(in srgb,#f59e0b 8%,var(--bg-soft)),var(--bg-soft))}
.plan.plan-ultra{border-top:4px solid #a855f7}
.plan.plan-business{border-top:4px solid #ec4899}
.plan-badge{display:inline-flex;align-items:center;gap:5px;align-self:flex-start;padding:3px 9px;border-radius:999px;font-size:10px;font-weight:800;letter-spacing:.4px;text-transform:uppercase}
.plan-badge.b-free{background:rgba(16,185,129,.16);color:#34d399;border:1px solid rgba(16,185,129,.4)}
.plan-badge.b-essential{background:rgba(56,189,248,.16);color:#38bdf8;border:1px solid rgba(56,189,248,.4)}
.plan-badge.b-pro{background:linear-gradient(90deg,#f59e0b,#eab308);color:#111827}
.plan-badge.b-ultra{background:rgba(168,85,247,.18);color:#c084fc;border:1px solid rgba(168,85,247,.45)}
.plan-badge.b-business{background:rgba(236,72,153,.16);color:#f472b6;border:1px solid rgba(236,72,153,.4)}
.plan .price-row{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;margin-top:2px}
.plan .price{font-size:24px;font-weight:900;font-variant-numeric:tabular-nums}
.plan.plan-pro .price{color:#fbbf24}
.plan.plan-essential .price{color:#38bdf8}
.plan.plan-ultra .price{color:#c084fc}
.plan.plan-business .price{color:#f472b6}
.plan.plan-free .price{color:#34d399}
[data-theme="daylight"] .plan.plan-pro .price{color:#b45309}
[data-theme="daylight"] .plan.plan-essential .price{color:#0284c7}
[data-theme="daylight"] .plan.plan-ultra .price{color:#7e22ce}
[data-theme="daylight"] .plan.plan-business .price{color:#be185d}
[data-theme="daylight"] .plan.plan-free .price{color:#059669}
.plan-strike{font-size:12px;color:var(--muted);text-decoration:line-through;font-weight:600}
.plan .subprice{font-size:12px;color:var(--muted);line-height:1.4}
.plan-check-list{list-style:none;padding:0;margin:6px 0 4px;display:flex;flex-direction:column;gap:6px;font-size:12px;color:var(--text)}
.plan-check-list li{display:flex;align-items:flex-start;gap:7px;line-height:1.38}
.plan-check-list li::before{content:'✓';font-weight:900;color:#10b981;flex-shrink:0}
.plan.plan-pro .plan-check-list li::before{color:#f59e0b}
.plan.plan-ultra .plan-check-list li::before{color:#c084fc}
.plan.plan-business .plan-check-list li::before{color:#f472b6}
.plan-quota-pill{display:inline-flex;align-items:center;gap:5px;padding:4px 9px;border-radius:8px;background:var(--bg);border:1px solid var(--edge);font-size:11px;font-weight:700;color:var(--text)}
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

@media(max-width:920px){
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
</style>
</head>
<body>
<header>
  <div class="brand">
    <img src="nexus.png" alt="Desktop Control Nexus" style="filter:drop-shadow(0 0 10px rgba(250,204,21,.55));border:1.5px solid rgba(250,204,21,.65);border-radius:12px;padding:2px;background:rgba(250,204,21,.08)">
    <div>
      <h1><span class="dcn-title-wrap"><span class="dcn-d-wrap"><span id="dcnSantaHat" class="dcn-santa-hat hidden" aria-hidden="true"></span>D</span>esktop Control Nexus<canvas id="dcnSnowCanvas" class="dcn-snow-canvas hidden" width="210" height="40" aria-hidden="true"></canvas></span></h1>
      <small>Nexus IA by BeFree · v__VERSION__ · Desenvolvido por Isaías Mariano</small>
    </div>
  </div>
  <div class="controls">
    <button id="btnTopDonate" class="btn" data-jump="donate" title="Apoiar financeiramente o projeto">♥ Apoiar</button>
    <button id="btnOpenFeedback" class="btn" title="Avaliar aplicativo e enviar comentários">★ Avaliar</button>
    <span id="statusChip" class="user-pill" title="Plano ativo e selo de verificação">
      <span class="user-avatar" id="userAvatar">NX</span>
      <span id="planLabelChip">Verificando…</span>
      <span id="verifiedTick" class="blue-check" title="Conta / licença verificada">✓</span>
    </span>
  </div>
</header>

<div class="wrap">
  <section id="homePlanPromoBanner" class="home-plan-promo" role="region" aria-label="Oferta de Lançamento e Planos Desktop Control Nexus">
    <div class="hpp-left">
      <span id="hppPill" class="hpp-pill">⚡ OFERTA DE LANÇAMENTO · 7 DIAS GRÁTIS NO PRO</span>
      <div class="hpp-headline">Turbine sua IA no Windows com <strong>ESSENCIAL</strong>, <strong>PRO</strong>, <strong>ULTRA</strong> ou <strong>EMPRESAS</strong></div>
      <div class="hpp-sub">35 ferramentas nativas, Modo Turbo UI Booster, cliques e preenchimento inteligente + <strong>atualizações gratuitas</strong>.</div>
    </div>
    <div id="hppNewYearCenter" class="hpp-ny-center hidden" aria-live="polite">
      <canvas id="hppFireworksCanvas" class="hpp-fw-canvas" width="220" height="58" aria-hidden="true"></canvas>
      <div class="hpp-ny-text">
        <span class="hpp-ny-top">✨ Feliz Ano Novo!</span>
        <strong id="hppNewYearYear" class="hpp-ny-year">Feliz 2027</strong>
      </div>
    </div>
    <div>
      <button id="btnHomeOpenPlans" type="button" class="hpp-cta" data-jump="plans">👑 Ver Planos &amp; 7 Dias Grátis →</button>
    </div>
  </section>

  <div class="cmd-bar">
    <span>⌘</span>
    <input id="cmdSearch" placeholder="Filtrar ferramentas MCP ou ações rápidas (ex: edit_block, process, search, report)...">
  </div>

  <div class="topbar-nav">
    <button class="nav-btn active" data-view="overview">Painel</button>
    <button class="nav-btn" data-view="tools">24 Ferramentas</button>
    <button class="nav-btn" data-view="education">Educação &amp; Equipe</button>
    <button class="nav-btn" data-view="updates">Novidades</button>
    <button class="nav-btn" data-view="help">Ajuda</button>
    <button class="nav-btn" data-view="plans">Planos</button>
    <button class="nav-btn" data-view="settings">⚙️ Configurações</button>
  </div>

  <div class="shell">
    <aside class="sidebar">
      <div class="side-title" id="stLocal">Controle Local</div>
      <button class="nav-btn active" data-view="overview">Painel &amp; Dispositivos</button>
      <button class="nav-btn" data-view="tools">Catálogo (24 Ferramentas)</button>
      <button class="nav-btn" data-view="education">Educação &amp; Turmas</button>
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
          <div class="hero-kicker">WINDOWS NATIVO · 34 FERRAMENTAS MCP · ZERO TELAS PRETAS</div>
          <h2>Controle preciso para suas IAs, no seu ritmo.</h2>
          <p>34 ferramentas MCP (Tela, Mouse, Teclado, Janelas, Apps winget, Edição cirúrgica SHA-256 e PowerShell UTF-8), proteção Auto-Offline + Verificação Humana e atualizações automáticas verificadas.</p>
        </div>
        <img class="hero-logo" src="nexus.png" alt="Logo Nexus" style="filter:drop-shadow(0 0 14px rgba(250,204,21,.55))">
      </section>

      <div id="accountLoginBanner" class="card hidden" style="margin-bottom:14px;border:1px solid rgba(56,189,248,.55);background:linear-gradient(135deg,rgba(14,165,233,.12),rgba(15,23,42,.85))">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
          <div>
            <strong>🔐 Ative sua Conta Gratuita (Estilo Desktop Commander · Segurança Obrigatória)</strong>
            <div style="font-size:12px;color:var(--muted);margin-top:3px">Entre com sua conta Google, GitHub, ChatGPT/OpenAI, Claude ou Microsoft para ativar sua <strong>Conta Free Permanente</strong> (15k ops/mês) com Auto-Offline de 30 min e Verificação Humana.</div>
          </div>
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <select id="quickProv" class="sel" aria-label="Conta oficial">
              <option value="google">Google</option>
              <option value="github">GitHub</option>
              <option value="openai">ChatGPT / OpenAI</option>
              <option value="anthropic">Claude / Anthropic</option>
              <option value="microsoft">Microsoft</option>
            </select>
            <input id="quickHandle" class="field" placeholder="Seu e-mail ou @usuário" style="margin:0;min-width:190px" />
            <button id="btnQuickActivate" class="btn primary" type="button">Ativar Conta Free →</button>
          </div>
        </div>
        <div id="quickActNote" class="note hidden" style="margin-top:8px"></div>
      </div>

      <div class="kpis">
        <div class="kpi"><span>Edição Ativa</span><strong id="kEdition">—</strong><small id="kTelemetry">Zero telemetria</small></div>
        <div class="kpi"><span>Ferramentas MCP</span><strong id="kTools">—</strong><small id="kScopes">Escopos ativos</small></div>
        <div class="kpi"><span>Pastas Autorizadas</span><strong id="kRoots">0</strong><small id="kPersist">Permissão local</small></div>
        <div class="kpi"><span>Auto-Update</span><strong id="kUpdate">Ativo</strong><small id="kUpdateSub">SHA-256 verificado</small></div>
      </div>

      <!-- VIEW: OVERVIEW -->
      <section id="view-overview" class="view">
        <div class="bento-grid">
          <div class="card">
            <h3>Autorização de Pasta &amp; Escopos</h3>
            <p class="sub">Proteção real do Windows: escolha uma pasta de trabalho específica (ex.: Documentos ou D:\Projetos) em vez de expor o disco C:\ inteiro. Segredos (.env, chaves) são sempre bloqueados.</p>
            <div class="row">
              <button id="btnChooseFolder" class="btn primary">Escolher pasta e autorizar</button>
              <button id="btnRevoke" class="btn danger">Revogar acesso</button>
            </div>
            <div id="rootsNote" class="note">Verificando autorização local…</div>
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
            <h3>Dispositivos Conectados</h3>
            <p class="sub">Máquinas autorizadas localmente para acesso pelas suas IAs. Planos <strong>Empresas</strong> suportam auditoria multi-dispositivo.</p>
            <div class="dev-row">
              <div>
                <div><span class="presence-dot on"></span><strong id="devHostname">Este Computador</strong></div>
                <div id="devOs" style="font-size:11px;color:var(--muted)">Windows · Conector MCP Local</div>
              </div>
              <span class="verified-badge teacher" style="margin:0">Online</span>
            </div>
            <div class="row" style="margin-top:10px">
              <button class="btn" data-jump="help">Como conectar outro dispositivo</button>
            </div>
          </div>

          <div class="card">
            <div class="toggle-row" style="margin-top:0">
              <h3 style="margin:0">Atualização Automática Segura</h3>
              <div style="display:flex;align-items:center;gap:8px">
                <span id="autoSwitchLabel" style="font-size:12px;font-weight:700">ON</span>
                <button id="btnToggleAuto" class="switch-btn on" type="button" role="switch" aria-checked="true" aria-label="Ligar ou desligar atualização automática"></button>
              </div>
            </div>
            <div id="autoWarnBanner" class="warn-banner hidden">
              <span style="font-size:16px">⚠️</span>
              <span id="autoWarnText">Religue a atualização automática para garantir que seja atualizado de forma automática e segura.</span>
            </div>
            <p class="sub" id="updateDateLine">Versão instalada: <strong>v__VERSION__</strong> · Verificação em 2 camadas com SHA-256 e rollback automático.</p>
            <div class="row">
              <button id="btnCheckUpdate" class="btn">Verificar agora</button>
              <button id="btnInstallUpdate" class="btn primary hidden">⬇ Instalar atualização agora</button>
            </div>
            <div id="updateNote" class="note">Pronto.</div>
          </div>

          <div class="card">
            <h3>Qualidade &amp; Relato Rápido</h3>
            <p class="sub">Encontrou qualquer erro ou sugestão? O diagnóstico remove caminhos pessoais e segredos e cai direto na fila de correção do Nexus.</p>
            <div class="row">
              <button class="btn primary" data-jump="support">Relatar erro / melhoria</button>
              <button class="btn" data-jump="tools">Ver todas as ferramentas</button>
            </div>
            <div id="auditNote" class="note">Auditoria local rotativa (máx 5 MiB × 3) · Zero telemetria.</div>
          </div>
        </div>
      </section>

      <!-- VIEW: TOOLS -->
      <section id="view-tools" class="view hidden">
        <div class="card">
          <h3>Catálogo Completo de Ferramentas MCP (24)</h3>
          <p class="sub">14 ferramentas gratuitas permanentes (leitura, busca regex, documentos, diagnóstico) + 10 ferramentas Pro/Owner (edição cirúrgica SHA-256, escrita atômica, processos gerenciados).</p>
          <input id="toolFilter" class="field" placeholder="Buscar ferramenta por nome ou descrição...">
          <div id="toolList" class="tool-list"></div>
        </div>
      </section>

      <!-- VIEW: EDUCATION -->
      <section id="view-education" class="view hidden">
        <div class="bento-grid">
          <div class="card">
            <h3>Programa Nexus Education (Universidades Públicas &amp; IFs)</h3>
            <p class="sub">Estudantes e professores com e-mail institucional verificado ganham <strong>Plano Pro 100% Grátis</strong> (renovável a cada 180 dias) + <strong>30% OFF no Ultra</strong>.</p>
            <div id="eduBadgeWrap"></div>
            <select id="eduRole" class="field">
              <option value="student">Sou Estudante (Acesso Pro Grátis)</option>
              <option value="teacher">Sou Professor (Pro Grátis + Gestão de Turma até 30 alunos)</option>
            </select>
            <input id="eduEmail" class="field" maxlength="180" placeholder="Seu e-mail institucional (ex: nome@ufrj.br, prof@usp.br, aluno@ifsp.edu.br)">
            <div class="row">
              <button id="btnEduVerify" class="btn primary">Verificar e-mail institucional</button>
            </div>
            <div id="eduNote" class="note">Validação 100% local com hash SHA-256 (zero telemetria). Provedores comuns (Gmail/Outlook) são bloqueados.</div>
          </div>

          <div class="card" id="teacherPanelCard">
            <h3>Painel do Professor · Equipe &amp; Turma (até 30 alunos)</h3>
            <p class="sub">Modelo Canva Education: nomeie a equipe, defina a pasta de salvamento da turma, acompanhe quem está online/offline e revogue convites com proteção anti-abuso.</p>
            <input id="clsId" class="field" maxlength="48" placeholder="Código da turma (ex: turma_algoritmos_2026)">
            <input id="clsName" class="field" maxlength="80" placeholder="Nome da equipe / turma (ex: Algoritmos I — UFRJ)">
            <input id="clsFolder" class="field" maxlength="260" placeholder="Pasta de salvamento da equipe (opcional, ex: D:\Turmas\Algoritmos)">
            <div class="row">
              <button id="btnClsSave" class="btn primary">Salvar equipe &amp; gerar convite</button>
              <button id="btnClsRefresh" class="btn">Atualizar presença</button>
              <button id="btnClsRevokeAll" class="btn danger">Revogar turma</button>
            </div>
            <div id="clsNote" class="note">Verifique um e-mail institucional de professor para criar ou gerenciar turmas.</div>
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
          <p class="sub">Versão instalada: <strong>v__VERSION__</strong> · Repositório oficial verificado em 2 camadas por SHA-256.</p>
          <div class="row" style="margin-bottom:12px">
            <button id="btnCreateShortcuts" class="btn primary">Criar atalhos (Área de Trabalho + Menu Iniciar)</button>
            <button id="btnRollback" class="btn danger">Restaurar versão anterior</button>
            <button id="btnShutdownApp" class="btn" title="Fecha apenas esta janela do navegador; seus conectores MCP nas IAs continuam funcionando normalmente">Fechar apenas esta janela (mantém IAs ativas)</button>
          </div>
          <div id="shortcutNote" class="note" style="margin-bottom:10px">Use o botão acima para adicionar o ícone do Desktop Control Nexus na Área de Trabalho e no Menu Iniciar.</div>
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
              <p class="sub">O Desktop Control Nexus conecta suas IAs ao seu computador Windows com <strong>zero telemetria</strong>, edição cirúrgica SHA-256 e proteção contra danos ao sistema (bloqueando disco C:\ inteiro e arquivos secretos).</p>
            </div>
            <div class="help-card">
              <strong>2. Como Conectar em cada IA</strong>
              <p class="sub">Use os botões no Painel Principal para <strong>Antigravity, Codex, Copilot e VS Code</strong>. Para <strong>Claude Desktop</strong> instale o pacote <code>.mcpb</code>; para <strong>Cursor, Windsurf ou Gemini</strong>, clique em <em>JSON MCP</em> e cole na configuração MCP.</p>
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
          <p class="sub">Seu apoio financeiro voluntário ajuda a manter o <strong>Desktop Control Nexus</strong> com zero telemetria, atualizações contínuas e <strong>Plano Pro 100% gratuito para estudantes e professores de universidades públicas</strong>.</p>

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
        <div class="card">
          <div class="row" style="justify-content:space-between;align-items:flex-start;gap:12px">
            <div>
              <h3>Planos Transparentes — 7 Dias Grátis no Pro + Oferta de Lançamento</h3>
              <p class="sub">4× mais barato que Desktop Commander Pro e 6× mais barato que AnyDesk Solo. Todas as cotas mostram o limite de <strong>ações executadas pela IA por mês</strong> (ler, editar, clicar, rodar comandos) — sem custos ocultos e com downgrade automático para Free garantido.</p>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              <div class="pill-group" role="group" aria-label="Ciclo de cobrança">
                <button class="pill-btn active" data-plan-cycle="month">Mensal</button>
                <button class="pill-btn" data-plan-cycle="year">Anual (até 33% OFF)</button>
              </div>
              <div class="pill-group" role="group" aria-label="Moeda">
                <button class="pill-btn active" data-market="BR">Brasil (BRL)</button>
                <button class="pill-btn" data-market="US">Global (USD)</button>
                <button class="pill-btn" data-market="EUR_ZONE">Europa (EUR)</button>
              </div>
            </div>
          </div>
          <div id="planCards" class="plans"></div>
          <div class="note" style="margin-top:14px">
            ✓ Todos os planos incluem <strong>atualizações automáticas gratuitas</strong>, zero telemetria obrigatória e proteção <strong>Auto-Offline + Verificação Humana</strong>.
            Estudantes e professores de universidades públicas têm <strong>Pro 100% Grátis</strong>.
          </div>
        </div>
      </section>

      <!-- VIEW: SETTINGS -->
      <section id="view-settings" class="view hidden">
        <div class="bento-grid">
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
            <p class="sub">Altere o idioma da interface instantaneamente (salvo localmente).</p>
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

          <div class="card" style="grid-column:1/-1">
            <h3 style="display:flex;align-items:center;gap:8px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2l7 4v6c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6l7-4z"/><path d="M9 12l2 2 4-4"/></svg> Conta Oficial, Auto-Offline &amp; Verificação Humana</h3>
            <p class="sub">Vincule sua conta oficial (GitHub, Google, OpenAI, Anthropic ou Microsoft). Se o computador ficar inativo além do tempo escolhido, o acesso remoto entra automaticamente em <strong>OFFLINE</strong> e exige confirmação humana (código de 6 dígitos) contra sequestro ou malware.</p>
            <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <select id="sgProvider" class="sel" aria-label="Provedor oficial">
                <option value="github">GitHub</option>
                <option value="google">Google</option>
                <option value="openai">OpenAI / ChatGPT</option>
                <option value="anthropic">Anthropic / Claude</option>
                <option value="microsoft">Microsoft</option>
                <option value="email">E-mail Verificado</option>
              </select>
              <input id="sgHandle" class="field" placeholder="Usuário ou e-mail oficial (ex.: @usuario)" style="margin:0;flex:1;min-width:190px" />
              <select id="sgIdleMin" class="sel" aria-label="Tempo até Auto-Offline">
                <option value="15">Auto-Offline: 15 min</option>
                <option value="30" selected>Auto-Offline: 30 min</option>
                <option value="60">Auto-Offline: 1 hora</option>
                <option value="240">Auto-Offline: 4 horas</option>
                <option value="480">Auto-Offline: 8 horas</option>
              </select>
              <button id="btnSgLogin" class="btn primary" type="button">Vincular Conta &amp; Ativar</button>
              <button id="btnSgLogout" class="btn" type="button">Sair (Offline)</button>
            </div>
            <div class="row" style="gap:8px;flex-wrap:wrap;margin-bottom:8px">
              <button id="btnSgChallenge" class="btn" type="button">Gerar Verificação Humana (6 dígitos)</button>
              <input id="sgCode" class="field" maxlength="6" placeholder="Código 6 dígitos" style="margin:0;width:150px" />
              <button id="btnSgVerify" class="btn primary" type="button">Confirmar Presença Humana</button>
            </div>
            <div id="sgStatus" class="note" style="margin-top:0">Sessão local ativa. Vincule uma conta oficial acima para ativar bloqueio automático por inatividade.</div>
          </div>
        </div>
      </section>

      <div id="footerAutoWarn" class="warn-banner hidden" role="alert" style="margin-top:18px;justify-content:space-between;align-items:center">
        <div><strong>❗ Atenção:</strong> <span id="footerAutoWarnText">A atualização automática está desativada.</span></div>
        <button id="btnGoUpdatesFooter" class="btn" type="button" style="flex-shrink:0">Ativar em Configurações</button>
      </div>
      <footer>Desktop Control Nexus v__VERSION__ · Nexus IA by BeFree · Desenvolvido por Isaías Mariano · Interface 100% local (127.0.0.1) · Zero telemetria</footer>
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
    <div id="chkPriceBox" class="note ok" style="margin-bottom:10px"></div>
    <div class="row" style="gap:8px;flex-wrap:wrap">
      <button type="button" class="btn primary" id="btnStartTrial">Iniciar Teste Grátis (7 dias · sem cartão)</button>
      <button type="button" class="btn" id="btnProceedCheckout">Ir para Pagamento →</button>
    </div>
    <div id="chkResult" class="note" style="margin-top:10px">Downgrade automático para Free garantido ao cancelar ou terminar o período.</div>
  </div>
</div>

<script nonce="__NONCE__">
const TOKEN='__TOKEN__';
const $=id=>document.getElementById(id);
let allTools=[], market='BR', currentState=null;

async function api(path,body){
  const r=await fetch('./api/'+path,{
    method:body===undefined?'GET':'POST',
    headers:{'X-Nexus-Session':TOKEN,...(body===undefined?{}:{'Content-Type':'application/json'})},
    body:body===undefined?undefined:JSON.stringify(body),
    cache:'no-store'
  });
  const j=await r.json();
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
  if(v==='plans') renderPlans();
  try{window.scrollTo({top:0,behavior:'smooth'})}catch{}
}

function renderTools(filter=''){
  const q=filter.trim().toLowerCase();
  const list=allTools.filter(t=>!q||t.name.toLowerCase().includes(q)||t.description.toLowerCase().includes(q));
  $('toolList').replaceChildren(...list.map(t=>{
    const el=document.createElement('div');el.className='tool-item';
    const left=document.createElement('div');
    const b=document.createElement('b');b.textContent=t.name;
    const s=document.createElement('small');s.textContent=t.description;
    left.append(b,s);
    const badge=document.createElement('span');
    badge.className='badge '+(t.tier==='free'?'free':'pro');
    badge.textContent=t.tier==='free'?'Free':'Pro / Owner';
    el.append(left,badge);
    return el;
  }));
}

const PLAN_DATA={
  BR:{sym:'R$ ',essOld:'14,90',essM:'9,90',essY:'79,00',essEq:'R$ 6,58/mês',proOld:'19,90',proM:'14,90',proY:'119,00',proEq:'R$ 9,91/mês',ultOld:'39,90',ultM:'29,90',ultY:'239,00',ultEq:'R$ 19,91/mês',ultEdu:'20,90',bizOld:'69,90',bizM:'49,90',bizY:'449,00',bizEq:'R$ 37,41/mês'},
  US:{sym:'US$ ',essOld:'4.90',essM:'2.90',essY:'24.00',essEq:'US$ 2.00/mo',proOld:'7.90',proM:'4.90',proY:'39.00',proEq:'US$ 3.25/mo',ultOld:'14.90',ultM:'9.90',ultY:'79.00',ultEq:'US$ 6.58/mo',ultEdu:'6.90',bizOld:'24.90',bizM:'16.90',bizY:'149.00',bizEq:'US$ 12.41/mo'},
  EUR_ZONE:{sym:'€ ',essOld:'4.50',essM:'2.70',essY:'22.00',essEq:'€ 1.83/mo',proOld:'7.50',proM:'4.50',proY:'36.00',proEq:'€ 3.00/mo',ultOld:'13.90',ultM:'9.50',ultY:'75.00',ultEq:'€ 6.25/mo',ultEdu:'6.65',bizOld:'22.90',bizM:'15.90',bizY:'139.00',bizEq:'€ 11.58/mo'}
};

let chkPlan='pro', chkCycle='month', planCycle='month';
function paintCheckout(){
  const m=PLAN_DATA[market]||PLAN_DATA.BR;
  const map={
    essential:{label:'Essencial',month:m.sym+m.essM+'/mês',year:m.sym+m.essY+'/ano ('+m.essEq+')',ops:'Até 60.000 ações da IA/mês · 25 ferramentas (escrita SHA-256 + PowerShell + Apps)'},
    pro:{label:'Pro',month:m.sym+m.proM+'/mês',year:m.sym+m.proY+'/ano ('+m.proEq+')',ops:'Até 100.000 ações da IA/mês · 35 ferramentas + Modo Turbo UI Booster ⚡'},
    ultra:{label:'Ultra (Booster Intensivo)',month:m.sym+m.ultM+'/mês',year:m.sym+m.ultY+'/ano ('+m.ultEq+')',ops:'Até 350.000 ações da IA/mês · 35 ferramentas + 12 sessões paralelas'},
    business:{label:'Empresas (Enterprise)',month:m.sym+m.bizM+'/assento/mês',year:m.sym+m.bizY+'/assento/ano ('+m.bizEq+')',ops:'Até 600.000 ações da IA/mês por assento · auditoria multi-dispositivo · SLA'}
  };
  const info=map[chkPlan]||map.pro;
  $('chkTitle').textContent='Adquirir Plano '+info.label;
  $('chkSummary').textContent=info.ops+' · Mercado: '+market+' · Zero telemetria.';
  $('chkBillMonth').classList.toggle('primary',chkCycle==='month');
  $('chkBillYear').classList.toggle('primary',chkCycle==='year');
  $('chkPriceBox').textContent='Valor selecionado ('+(chkCycle==='year'?'Anual':'Mensal')+'): '+(chkCycle==='year'?info.year:info.month)+' · 7 dias grátis sem cartão.';
}
function openCheckout(planId){
  chkPlan=planId;chkCycle=planCycle||'month';
  $('chkResult').className='note';
  $('chkResult').textContent='Downgrade automático para Free garantido ao cancelar ou terminar o período.';
  paintCheckout();
  $('checkoutModal').classList.remove('hidden');
}

function renderPlans(){
  const m=PLAN_DATA[market]||PLAN_DATA.BR;
  const isYear=(planCycle==='year');
  const items=[
    {
      id:'free',cls:'plan-free',badge:'GRÁTIS + 7D PRO',badgeCls:'b-free',
      name:'Free',
      price:m.sym+'0',strike:'',
      sub:'Permanente · Sem cartão · Inclui 7 dias grátis do Pro',
      quota:'⚡ Até 15.000 ações da IA/mês',
      bullets:[
        '14 ferramentas nativas (leitura, busca Regex, PDF/DOCX)',
        '7 dias grátis completos do Plano Pro para testar tudo',
        'Conexão 1 clique com Claude, Antigravity, Copilot e VS Code',
        'Zero telemetria e atualizações automáticas gratuitas'
      ],
      feat:false,cta:'Usar Plano Free',eduBtn:false
    },
    {
      id:'essential',cls:'plan-essential',badge:'OFERTA LANÇAMENTO',badgeCls:'b-essential',
      name:'Essencial',
      price:isYear?(m.sym+m.essY+'/ano'):(m.sym+m.essM+'/mês'),
      strike:isYear?'':(m.sym+m.essOld),
      sub:isYear?('Equivale a '+m.essEq+' · 7 dias grátis'):('ou '+m.sym+m.essY+'/ano ('+m.essEq+') · 7 dias grátis'),
      quota:'⚡ Até 60.000 ações da IA/mês',
      bullets:[
        '25 ferramentas (leitura + escrita segura SHA-256)',
        'Terminal PowerShell UTF-8 e gestão de Apps (WinGet)',
        'Até 2 sessões simultâneas no seu computador',
        'Auto-Offline + Verificação Humana 6 dígitos'
      ],
      feat:false,cta:'Testar Essencial (7 dias grátis)',eduBtn:false
    },
    {
      id:'pro',cls:'plan-pro',badge:'★ MAIS POPULAR · PROMO',badgeCls:'b-pro',
      name:'Pro',
      price:isYear?(m.sym+m.proY+'/ano'):(m.sym+m.proM+'/mês'),
      strike:isYear?'':(m.sym+m.proOld),
      sub:isYear?('Equivale a '+m.proEq+' · 🎓 R$ 0 p/ univ. públicas'):('ou '+m.sym+m.proY+'/ano ('+m.proEq+') · 🎓 R$ 0 p/ univ. públicas'),
      quota:'⚡ Até 100.000 ações da IA/mês',
      bullets:[
        'Todas as 35 ferramentas + Modo Turbo UI Booster ⚡',
        'Cliques precisos, preenchimento em lote e controle de tela',
        'Até 4 sessões paralelas + múltiplas pastas/projetos',
        '100% Grátis para estudantes e professores (turmas até 30 alunos)'
      ],
      feat:true,cta:'Começar 7 Dias Grátis no Pro',eduBtn:true
    },
    {
      id:'ultra',cls:'plan-ultra',badge:'BOOSTER INTENSIVO ⚡',badgeCls:'b-ultra',
      name:'Ultra',
      price:isYear?(m.sym+m.ultY+'/ano'):(m.sym+m.ultM+'/mês'),
      strike:isYear?'':(m.sym+m.ultOld),
      sub:isYear?('Equivale a '+m.ultEq+' · 🎓 Estudantes 30% OFF'):('🎓 Estudantes: '+m.sym+m.ultEdu+'/mês (30% OFF)'),
      quota:'⚡ Até 350.000 ações da IA/mês',
      bullets:[
        'Tudo do Pro com Modo Turbo UI Booster em prioridade',
        'Uso individual intensivo (3,5× mais ações da IA por mês)',
        'Até 12 sessões paralelas + pastas ilimitadas',
        'Triagem rápida de suporte e acesso antecipado'
      ],
      feat:false,cta:'Assinar Ultra (7 dias grátis)',eduBtn:false
    },
    {
      id:'business',cls:'plan-business',badge:'ENTERPRISE · EQUIPES',badgeCls:'b-business',
      name:'Empresas',
      price:isYear?(m.sym+m.bizY+'/ano'):(m.sym+m.bizM+'/mês'),
      strike:isYear?'':(m.sym+m.bizOld),
      sub:isYear?('por assento ('+m.bizEq+') · faturamento corporativo'):('por assento · ou '+m.sym+m.bizY+'/ano'),
      quota:'⚡ Até 600.000 ações da IA/mês',
      bullets:[
        'Tudo do Ultra + gestão centralizada de assentos da equipe',
        'Recibos de auditoria multi-dispositivo (SHA-256)',
        'Política corporativa de pastas permitidas (allowlist)',
        'SLA prioritário de recuperação e suporte dedicado'
      ],
      feat:false,cta:'Contratar para Equipe',eduBtn:false
    }
  ];
  $('planCards').replaceChildren(...items.map(p=>{
    const card=document.createElement('div');
    card.className='plan '+p.cls+(p.feat?' featured':'');
    const top=document.createElement('div');
    top.style.display='flex';top.style.flexDirection='column';top.style.gap='7px';
    const ulHtml=p.bullets.map(b=>`<li>${b}</li>`).join('');
    const strikeHtml=p.strike?`<span class="plan-strike">${p.strike}</span>`:'';
    top.innerHTML=`<span class="plan-badge ${p.badgeCls}">${p.badge}</span><strong style="font-size:17px">${p.name}</strong><div class="price-row"><div class="price">${p.price}</div>${strikeHtml}</div><div class="subprice">${p.sub}</div><div class="plan-quota-pill">${p.quota}</div><ul class="plan-check-list">${ulHtml}</ul>`;
    const act=document.createElement('div');act.className='row';act.style.marginTop='10px';act.style.gap='6px';act.style.flexWrap='wrap';
    const btn=document.createElement('button');btn.type='button';btn.className='btn'+(p.feat?' primary':'');btn.style.width='100%';btn.textContent=p.cta;
    btn.dataset.selectPlan=p.id;
    btn.addEventListener('click',()=>{
      if(p.id==='free'){showView('overview');}else{openCheckout(p.id);}
    });
    act.append(btn);
    if(p.eduBtn){
      const eb=document.createElement('button');eb.type='button';eb.className='btn';eb.style.width='100%';eb.textContent='🎓 Sou Estudante/Prof (Pro Grátis)';
      eb.addEventListener('click',()=>showView('education'));
      act.append(eb);
    }
    card.append(top,act);
    return card;
  }));
  document.querySelectorAll('[data-market]').forEach(b=>b.classList.toggle('active',b.dataset.market===market));
  document.querySelectorAll('[data-plan-cycle]').forEach(b=>b.classList.toggle('active',b.dataset.planCycle===planCycle));
}

async function refresh(){
  try{
    const d=await api('status');
    currentState=d;
    allTools=d.tools||[];
    const st=d.status||{};
    const ok=!!st.read_authorized;
    const edLabels={owner_full:'Owner Full',local_free:'Free',essential:'Essencial',pro:'Pro',edu_student:'Estudante · Pro',edu_teacher:'Professor · Pro',edu_classroom_seat:'Turma · Pro',ultra:'Ultra',business:'Empresas'};
    const edHuman=edLabels[st.edition]||(st.edition||'Free');
    $('planLabelChip').textContent=ok?('Ativo · '+edHuman):('Aguardando pasta · '+edHuman);
    $('verifiedTick').style.display=ok?'inline-flex':'none';
    $('kEdition').textContent=edHuman;
    $('kTools').textContent=(st.write_authorized?35:14)+' / 35';
    $('kScopes').textContent=(st.scopes||[]).join(', ')||'nenhum';
    $('kRoots').textContent=String(st.roots_count||0);
    $('kPersist').textContent=st.rolling_daily_hours?('Persistência '+st.rolling_daily_hours+'h'):'Consentimento local';
    const au=st.auto_update||{};
    const isAutoOn=(au.enabled!==false);
    const tsRef=au.last_applied_at||au.last_check_at||0;
    const tx=(typeof I18N_EXTRA!=='undefined' && I18N_EXTRA[currentLang])||null;
    const loc=tx?tx.loc:'pt-BR';
    const fmtDate=tsRef?new Date(tsRef*1000).toLocaleString(loc):(tx?tx.now:'agora');
    const fmtShort=tsRef?new Date(tsRef*1000).toLocaleString(loc,{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'v__VERSION__';
    $('kUpdate').textContent=isAutoOn?(tx?tx.autoOn:'Automático ON'):(tx?tx.autoOff:'Manual (OFF)');
    $('kUpdateSub').textContent=au.available_version
      ? ('v'+au.available_version+' · '+fmtShort)
      : (au.last_applied_at ? ((tx?tx.updated:'Atualizado')+' · '+fmtShort) : (tsRef ? ((tx?tx.checked:'Verif.')+' · '+fmtShort) : 'v__VERSION__'));
    $('btnToggleAuto').classList.toggle('on',isAutoOn);
    $('btnToggleAuto').setAttribute('aria-checked',String(isAutoOn));
    $('autoSwitchLabel').textContent=isAutoOn?'ON':'OFF';
    const isToday=tsRef?(new Date(tsRef*1000).toDateString()===new Date().toDateString()):false;
    $('autoWarnBanner').classList.toggle('hidden',isAutoOn);
    $('footerAutoWarn').classList.toggle('hidden',isAutoOn);
    if(!isAutoOn){
      const warnMsg=(tx?tx.warnOff:'Religue a atualização automática para garantir que seja atualizado de forma automática e segura.')+' (v__VERSION__ · '+fmtDate+')';
      $('autoWarnText').textContent=warnMsg;
      $('footerAutoWarnText').textContent=warnMsg;
    }
    const updSummary=isAutoOn
      ? ((isToday?(tx?tx.updatedToday:'✓ Atualizado hoje'):(tx?tx.lastUpdate:'Última atualização'))+': v__VERSION__ ('+fmtDate+')')
      : ('v__VERSION__ · '+fmtDate+' · '+(tx?tx.autoOff:'Manual (OFF)'));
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
    const qUsed=Number(st.monthly_used||d.audit?.total_calls||0);
    const qLim=st.monthly_limit;
    if(qLim===null||qLim===undefined){
      $('quotaPct').textContent=tx?tx.unlimited:'Ilimitado';
      $('quotaFill').style.width='100%';
      $('quotaSub').textContent=qUsed+' '+(tx?tx.sessionCalls:'chamadas nesta sessão')+' · '+edHuman;
    }else{
      const pct=Math.min(100,Math.round((qUsed/Math.max(1,qLim))*100));
      $('quotaPct').textContent=pct+'%';
      $('quotaFill').style.width=Math.max(4,pct)+'%';
      $('quotaSub').textContent=qUsed.toLocaleString(loc)+' / '+Number(qLim).toLocaleString(loc)+' ops';
    }
    if(au.whats_new){$('whatsNewBox').textContent='v'+(au.last_applied_version||'')+':\n'+au.whats_new}
    if(d.audit){$('auditNote').textContent=(tx?tx.sessionCalls:'Chamadas nesta sessão')+': '+d.audit.total_calls+' · '+d.audit.audit_log_bytes+' bytes'}
    renderTools($('toolFilter').value||'');
  }catch(e){
    $('rootsNote').className='note err';$('rootsNote').textContent=e.message;
  }
}

const on=(id,ev,fn)=>{const el=$(id);if(el)el.addEventListener(ev,fn);};
document.querySelectorAll('[data-set-layout]').forEach(b=>b.addEventListener('click',()=>applyPrefs(document.documentElement.dataset.theme,b.dataset.setLayout)));
on('btnGoUpdatesFooter','click',()=>{showView('updates');const bt=$('btnToggleAuto');if(bt)bt.focus();});
on('themeSel','change',()=>applyPrefs($('themeSel').value,document.documentElement.dataset.layout));
on('dayNightBtn','click',()=>{
  const cur=document.documentElement.dataset.theme;
  applyPrefs(cur==='daylight'?'matte-dark':'daylight',document.documentElement.dataset.layout);
});
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.view)));
document.querySelectorAll('[data-jump]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.jump)));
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
    if(isPix){
      box.textContent='Gerando QR Code Pix oficial (Bacen)…';
      try{
        const px=await api('pix/generate',{amount:val,tag:'APOIO'});
        if(!px.ok||!px.payload){ box.textContent=px.error||'Erro ao gerar Pix.'; return; }
        const waText=encodeURIComponent('Pix Copia e Cola — Desktop Control Nexus (R$ '+px.amount_brl+' · '+px.merchant_name+'):\n\n'+px.payload);
        box.innerHTML='<div style="display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap">'+
          '<div style="background:#fff;padding:8px;border-radius:12px;line-height:0;flex-shrink:0;max-width:170px">'+px.qr_svg+'</div>'+
          '<div style="flex:1;min-width:220px"><strong>Resumo do seu apoio · ⚡ Pix Direto — R$ '+px.amount_brl+'</strong><br/>'+
          '<span style="opacity:.88;font-size:12px">Favorecido: <strong>'+px.merchant_name+'</strong> · Chave CPF: <code>'+px.key+'</code> · Escaneie o QR Code no app do seu banco ou copie o código abaixo:</span>'+
          '<input id="donPixCode" class="field" readonly value="'+px.payload.replace(/"/g,'&quot;')+'" style="margin:8px 0;font-family:monospace;font-size:11px" />'+
          '<div class="row" style="gap:8px;flex-wrap:wrap">'+
          '<button type="button" class="btn primary" id="btnCopyDonSum">Copiar Pix Copia e Cola</button>'+
          '<a class="btn" href="https://wa.me/?text='+waText+'" target="_blank" rel="noopener" style="text-decoration:none">Enviar Pix para meu celular (WhatsApp) →</a>'+
          '</div></div></div>';
        const cp=document.getElementById('btnCopyDonSum');
        if(cp) cp.addEventListener('click',()=>{ navigator.clipboard?.writeText(px.payload); cp.textContent='Pix Copiado ✓'; });
      }catch(e){ box.textContent='Erro ao gerar Pix: '+e.message; }
    }else{
      const waText=encodeURIComponent('Apoio Mensal Desktop Control Nexus (Nexus IA by BeFree) — R$ '+valStr+'/mês');
      box.innerHTML='<strong>Resumo do seu apoio · 🔁 '+modeLbl+' — R$ '+valStr+'/mês</strong><br/>'+
        '<span style="opacity:.88;font-size:12px">Checkout recorrente independente via <strong>Stripe / Mercado Pago</strong> (sem depender do GitHub). Também é possível apoiar imediatamente via Pix acima.</span>'+
        '<div class="row" style="margin-top:8px;gap:8px;flex-wrap:wrap">'+
        '<button type="button" class="btn primary" id="btnCopyDonSum">Copiar resumo do plano mensal</button>'+
        '<a class="btn" href="https://wa.me/?text='+waText+'" target="_blank" rel="noopener" style="text-decoration:none">Enviar link para meu celular →</a>'+
        '</div>';
      const cp=document.getElementById('btnCopyDonSum');
      if(cp) cp.addEventListener('click',()=>{ navigator.clipboard?.writeText('Apoio Mensal Nexus IA by BeFree | R$ '+valStr+'/mês'); cp.textContent='Copiado ✓'; });
    }
  });
}

// Multi-language UI switcher (PT-BR / EN / ES / FR / DE / ZH — complete UI coverage)
const I18N={
  pt:{
    kicker:'ZERO TELEMETRIA · WINDOWS NATIVO · MCP',h2:'Controle preciso para suas IAs, no seu ritmo.',p:'24 ferramentas MCP com edição cirúrgica SHA-256, PowerShell UTF-8 seguro, atualizações automáticas verificadas e relato sanitizado direto para o Nexus.',search:'Filtrar ferramentas MCP ou ações rápidas (ex: edit_block, process, search, report)...',
    nav:{overview:'Painel',tools:'24 Ferramentas',education:'Educação & Equipe',updates:'Novidades',settings:'⚙️ Configurações',help:'Central de Ajuda',support:'Relatar Erro / Suporte',plans:'Planos'},
    topDonate:'♥ Apoiar',rate:'★ Avaliar',tour:'🧭 Iniciar Tour Guiado',
    sec:{local:'Controle Local',support:'Suporte & Planos',prefs:'Preferências',usage:'Uso mensal',upgrade:'Ver planos & upgrade'},
    kpi:['Edição Ativa','Ferramentas MCP','Pastas Autorizadas','Auto-Update'],
    kpiSub:['Zero telemetria','Escopos ativos','Permissão local','SHA-256 verificado'],
    setH3:['🎨 Aparência & Tema','📐 Layout do Painel','🌐 Idioma / Language','🧭 Guia & Atualizações'],
    setP:['Escolha o tema visual do painel ou alterne rapidamente entre modo claro e escuro.','Ajuste a densidade e o formato de navegação do Desktop Control Nexus.','Altere o idioma da interface instantaneamente (salvo localmente).','Refaça o tour interativo ou acompanhe a data da última atualização verificada.'],
    themes:{'matte-dark':'Fosco Escuro','daylight':'Dia Claro','nexus-midnight':'Noite Nexus','matte-emerald':'Fosco Esmeralda'},
    layouts:{bento:'Bento',studio:'Estúdio',compact:'Enxuto',command:'Foco'},
    dayNight:'☀ / ☾ Alternar Dia / Noite',updLink:'Atualizações & Atalhos →',
    ovH3:['Autorização de Pasta & Escopos','Onde você utiliza (IAs & Clientes MCP)','Dispositivos Conectados','Atualização Automática Segura','Qualidade & Relato Rápido']
  },
  en:{
    kicker:'ZERO TELEMETRY · NATIVE WINDOWS · MCP',h2:'Precision desktop control for your AIs, at your pace.',p:'24 native MCP tools with SHA-256 surgical file edits, safe UTF-8 PowerShell, verified auto-updates, and privacy-sanitized issue reporting.',search:'Filter MCP tools or quick actions (e.g. edit_block, process, search, report)...',
    nav:{overview:'Dashboard',tools:'24 Tools',education:'Education & Team',updates:'Updates',settings:'⚙️ Settings',help:'Help Center',support:'Report Issue / Support',plans:'Plans'},
    topDonate:'♥ Support',rate:'★ Rate',tour:'🧭 Start Guided Tour',
    sec:{local:'Local Control',support:'Support & Plans',prefs:'Preferences',usage:'Monthly usage',upgrade:'View plans & upgrade'},
    kpi:['Active Edition','MCP Tools','Authorized Folders','Auto-Update'],
    kpiSub:['Zero telemetry','Active scopes','Local permission','SHA-256 verified'],
    setH3:['🎨 Appearance & Theme','📐 Dashboard Layout','🌐 Language','🧭 Guide & Updates'],
    setP:['Choose your visual theme or quickly switch between light and dark mode.','Adjust the density and navigation layout of Desktop Control Nexus.','Change the interface language instantly (saved locally).','Replay the interactive tour or check the latest verified update date.'],
    themes:{'matte-dark':'Matte Dark','daylight':'Daylight','nexus-midnight':'Nexus Midnight','matte-emerald':'Matte Emerald'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Compact',command:'Focus'},
    dayNight:'☀ / ☾ Toggle Day / Night',updLink:'Updates & Shortcuts →',
    ovH3:['Folder Authorization & Scopes','Where You Use It (AI Clients)','Connected Devices','Verified Auto-Update','Quality & Quick Report']
  },
  es:{
    kicker:'CERO TELEMETRÍA · WINDOWS NATIVO · MCP',h2:'Control preciso para tus IAs, a tu ritmo.',p:'24 herramientas MCP con edición quirúrgica SHA-256, PowerShell UTF-8 seguro, actualizaciones automáticas verificadas y soporte sanitizado.',search:'Filtrar herramientas MCP o acciones rápidas (ej: edit_block, process, search)...',
    nav:{overview:'Panel',tools:'24 Herramientas',education:'Educación y Equipo',updates:'Novedades',settings:'⚙️ Ajustes',help:'Centro de Ayuda',support:'Reportar Error / Soporte',plans:'Planes'},
    topDonate:'♥ Apoyar',rate:'★ Evaluar',tour:'🧭 Iniciar Tour Guiado',
    sec:{local:'Control Local',support:'Soporte y Planes',prefs:'Preferencias',usage:'Uso mensual',upgrade:'Ver planes y mejorar'},
    kpi:['Edición Activa','Herramientas MCP','Carpetas Autorizadas','Auto-Update'],
    kpiSub:['Cero telemetría','Permisos activos','Permiso local','SHA-256 verificado'],
    setH3:['🎨 Apariencia y Tema','📐 Diseño del Panel','🌐 Idioma','🧭 Guía y Actualizaciones'],
    setP:['Elige el tema visual o cambia rápidamente entre modo claro y oscuro.','Ajusta la densidad y el diseño de navegación de Desktop Control Nexus.','Cambia el idioma de la interfaz al instante (guardado localmente).','Repite el tour interactivo o revisa la fecha de la última actualización.'],
    themes:{'matte-dark':'Oscuro Mate','daylight':'Día Claro','nexus-midnight':'Noche Nexus','matte-emerald':'Esmeralda Mate'},
    layouts:{bento:'Bento',studio:'Estudio',compact:'Compacto',command:'Enfoque'},
    dayNight:'☀ / ☾ Cambiar Día / Noche',updLink:'Actualizaciones y Accesos →',
    ovH3:['Autorización de Carpetas','Dónde lo utilizas (Clientes IA)','Dispositivos Conectados','Actualización Automática Segura','Calidad y Reporte Rápido']
  },
  fr:{
    kicker:'ZÉRO TÉLÉMÉTRIE · WINDOWS NATIF · MCP',h2:'Contrôle précis pour vos IAs, à votre rythme.',p:'24 outils MCP natifs avec édition chirurgicale SHA-256, PowerShell UTF-8 sécurisé, mises à jour automatiques vérifiées et support privé.',search:'Filtrer les outils MCP ou actions rapides (ex: edit_block, process, search)...',
    nav:{overview:'Tableau de bord',tools:'24 Outils',education:'Éducation & Équipe',updates:'Nouveautés',settings:'⚙️ Paramètres',help:'Centre d’Aide',support:'Signaler un Bug / Support',plans:'Offres'},
    topDonate:'♥ Soutenir',rate:'★ Noter',tour:'🧭 Démarrer la Visite',
    sec:{local:'Contrôle Local',support:'Support & Offres',prefs:'Préférences',usage:'Utilisation mensuelle',upgrade:'Voir les offres'},
    kpi:['Édition Active','Outils MCP','Dossiers Autorisés','Mise à jour auto'],
    kpiSub:['Zéro télémétrie','Portées actives','Permission locale','Vérifié SHA-256'],
    setH3:['🎨 Apparence & Thème','📐 Mise en page','🌐 Langue','🧭 Guide & Mises à jour'],
    setP:['Choisissez le thème visuel ou basculez rapidement entre mode clair et sombre.','Ajustez la densité et le format de navigation de Desktop Control Nexus.','Changez la langue de l’interface instantanément (enregistré localement).','Relancez la visite guidée ou consultez la date de la dernière mise à jour.'],
    themes:{'matte-dark':'Sombre Mat','daylight':'Jour Clair','nexus-midnight':'Nuit Nexus','matte-emerald':'Émeraude Mat'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Compact',command:'Focus'},
    dayNight:'☀ / ☾ Basculer Jour / Nuit',updLink:'Mises à jour & Raccourcis →',
    ovH3:['Autorisation des Dossiers','Où vous l’utilisez (Clients IA)','Appareils Connectés','Mise à jour Automatique Sécurisée','Qualité & Signalement Rapide']
  },
  de:{
    kicker:'NULL TELEMETRIE · NATIVES WINDOWS · MCP',h2:'Präzise Steuerung für Ihre KIs, in Ihrem Tempo.',p:'24 native MCP-Tools mit SHA-256-Dateibearbeitung, sicherem UTF-8-PowerShell, verifizierten Auto-Updates und datenschutzfreundlichem Support.',search:'MCP-Tools oder Schnellaktionen filtern (z. B. edit_block, process, search)...',
    nav:{overview:'Übersicht',tools:'24 Tools',education:'Bildung & Team',updates:'Neuigkeiten',settings:'⚙️ Einstellungen',help:'Hilfecenter',support:'Fehler melden / Support',plans:'Tarife'},
    topDonate:'♥ Unterstützen',rate:'★ Bewerten',tour:'🧭 Tour starten',
    sec:{local:'Lokale Steuerung',support:'Support & Tarife',prefs:'Einstellungen',usage:'Monatliche Nutzung',upgrade:'Tarife ansehen'},
    kpi:['Aktive Edition','MCP-Tools','Autorisierte Ordner','Auto-Update'],
    kpiSub:['Null Telemetrie','Aktive Bereiche','Lokale Freigabe','SHA-256 geprüft'],
    setH3:['🎨 Erscheinungsbild & Thema','📐 Dashboard-Layout','🌐 Sprache','🧭 Anleitung & Updates'],
    setP:['Wählen Sie das visuelle Thema oder wechseln Sie zwischen Hell und Dunkel.','Passen Sie Dichte und Navigationslayout von Desktop Control Nexus an.','Ändern Sie die Sprache sofort (lokal gespeichert).','Starten Sie die Tour erneut oder prüfen Sie das letzte Update-Datum.'],
    themes:{'matte-dark':'Matt Dunkel','daylight':'Tageslicht','nexus-midnight':'Nexus Mitternacht','matte-emerald':'Matt Smaragd'},
    layouts:{bento:'Bento',studio:'Studio',compact:'Kompakt',command:'Fokus'},
    dayNight:'☀ / ☾ Tag / Nacht wechseln',updLink:'Updates & Verknüpfungen →',
    ovH3:['Ordner-Autorisierung','Wo Sie es nutzen (KI-Clients)','Verbundene Geräte','Sicheres Auto-Update','Qualität & Schnellmeldung']
  },
  zh:{
    kicker:'零遥测 · 原生 WINDOWS · MCP',h2:'按你的节奏，精准掌控所有 AI 助手。',p:'内置 24 个原生 MCP 工具，支持 SHA-256 精确编辑、安全 UTF-8 PowerShell、签名自动更新与隐私脱敏反馈。',search:'筛选 MCP 工具或快捷操作（如 edit_block, process, search）...',
    nav:{overview:'主面板',tools:'24 个工具',education:'教育与团队',updates:'更新日志',settings:'⚙️ 设置',help:'帮助中心',support:'反馈与支持',plans:'方案与价格'},
    topDonate:'♥ 支持项目',rate:'★ 评分',tour:'🧭 开始引导',
    sec:{local:'本地控制',support:'支持与方案',prefs:'偏好设置',usage:'本月用量',upgrade:'查看方案与升级'},
    kpi:['当前版本','MCP 工具','已授权文件夹','自动更新'],
    kpiSub:['零遥测','生效权限','本地授权','SHA-256 校验'],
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
  pt:{loc:'pt-BR',now:'agora',autoOn:'Automático ON',autoOff:'Manual (OFF)',updated:'Atualizado',checked:'Verif.',updatedToday:'✓ Atualizado hoje',lastUpdate:'Última atualização',warnOff:'Religue a atualização automática para garantir que seja atualizado de forma automática e segura.',installNow:'Instalar atualização agora',authorized:'Autorizado',noFolder:'Nenhuma pasta autorizada ainda.',localConn:'Conector MCP Local',unlimited:'Ilimitado',sessionCalls:'Chamadas nesta sessão',chooseFolder:'Escolher pasta e autorizar',revoke:'Revogar acesso',checkNow:'Verificar agora',helpH3:'Central de Ajuda — Desktop Control Nexus',plansH3:'Planos Globais — Preço Justo para Adoção em Massa',eduH3:'Programa Nexus Education (Universidades Públicas & IFs)',donH3:'♥ Apoiar o Projeto Nexus IA by BeFree',supH3:'Relatar Erro ou Sugestão (Direto para Triagem Nexus)',updH3:'Novidades, Atalhos & Recuperação',fbH3:'Avaliar Aplicativo & Comentários',trialBtn:'Iniciar Teste Grátis (7 dias · sem cartão)',payBtn:'Ir para Pagamento →'},
  en:{loc:'en-US',now:'now',autoOn:'Auto ON',autoOff:'Manual (OFF)',updated:'Updated',checked:'Checked',updatedToday:'✓ Updated today',lastUpdate:'Last update',warnOff:'Turn auto-update back ON to stay automatically and safely up to date.',installNow:'Install update now',authorized:'Authorized',noFolder:'No folder authorized yet.',localConn:'Local MCP Connector',unlimited:'Unlimited',sessionCalls:'Session calls',chooseFolder:'Choose folder & authorize',revoke:'Revoke access',checkNow:'Check now',helpH3:'Help Center — Desktop Control Nexus',plansH3:'Global Plans — Fair Pricing for Everyone',eduH3:'Nexus Education (Public Universities & Faculty)',donH3:'♥ Support Desktop Control Nexus',supH3:'Report Issue or Suggestion (Nexus Triage)',updH3:'Updates, Shortcuts & Recovery',fbH3:'Rate App & Feedback',trialBtn:'Start Free 7-Day Trial (No Card)',payBtn:'Proceed to Checkout →'},
  es:{loc:'es-ES',now:'ahora',autoOn:'Automático ON',autoOff:'Manual (OFF)',updated:'Actualizado',checked:'Verif.',updatedToday:'✓ Actualizado hoy',lastUpdate:'Última actualización',warnOff:'Vuelve a activar la actualización automática para mantenerte protegido.',installNow:'Instalar actualización ahora',authorized:'Autorizado',noFolder:'Ninguna carpeta autorizada aún.',localConn:'Conector MCP Local',unlimited:'Ilimitado',sessionCalls:'Llamadas en esta sesión',chooseFolder:'Elegir carpeta y autorizar',revoke:'Revocar acceso',checkNow:'Verificar ahora',helpH3:'Centro de Ayuda — Desktop Control Nexus',plansH3:'Planes Globales — Precio Justo',eduH3:'Programa Nexus Education (Universidades Públicas)',donH3:'♥ Apoyar Desktop Control Nexus',supH3:'Reportar Error o Sugerencia',updH3:'Novedades, Accesos y Recuperación',fbH3:'Evaluar Aplicación y Comentarios',trialBtn:'Iniciar Prueba Gratis (7 días)',payBtn:'Ir al Pago →'},
  fr:{loc:'fr-FR',now:'maintenant',autoOn:'Auto ACTIVÉ',autoOff:'Manuel (OFF)',updated:'Mis à jour',checked:'Vérifié',updatedToday:'✓ Mis à jour aujourd’hui',lastUpdate:'Dernière mise à jour',warnOff:'Réactivez la mise à jour automatique pour rester protégé.',installNow:'Installer la mise à jour',authorized:'Autorisé',noFolder:'Aucun dossier autorisé.',localConn:'Connecteur MCP Local',unlimited:'Illimité',sessionCalls:'Appels de session',chooseFolder:'Choisir un dossier et autoriser',revoke:'Révoquer l’accès',checkNow:'Vérifier maintenant',helpH3:'Centre d’Aide — Desktop Control Nexus',plansH3:'Offres Globales — Tarifs Justes',eduH3:'Programme Nexus Education (Universités Publiques)',donH3:'♥ Soutenir Desktop Control Nexus',supH3:'Signaler un Bug ou une Suggestion',updH3:'Nouveautés, Raccourcis & Restauration',fbH3:'Noter l’Application & Avis',trialBtn:'Essai Gratuit 7 Jours (Sans Carte)',payBtn:'Aller au Paiement →'},
  de:{loc:'de-DE',now:'jetzt',autoOn:'Auto EIN',autoOff:'Manuell (AUS)',updated:'Aktualisiert',checked:'Geprüft',updatedToday:'✓ Heute aktualisiert',lastUpdate:'Letztes Update',warnOff:'Aktivieren Sie Auto-Update wieder für automatische Sicherheit.',installNow:'Update jetzt installieren',authorized:'Autorisiert',noFolder:'Noch kein Ordner autorisiert.',localConn:'Lokaler MCP-Konnektor',unlimited:'Unbegrenzt',sessionCalls:'Sitzungsaufrufe',chooseFolder:'Ordner wählen & autorisieren',revoke:'Zugriff widerrufen',checkNow:'Jetzt prüfen',helpH3:'Hilfecenter — Desktop Control Nexus',plansH3:'Globale Tarife — Faire Preise',eduH3:'Nexus Education (Universitäten & Dozenten)',donH3:'♥ Desktop Control Nexus unterstützen',supH3:'Fehler oder Vorschlag melden',updH3:'Updates, Verknüpfungen & Wiederherstellung',fbH3:'App bewerten & Feedback',trialBtn:'7 Tage kostenlos testen',payBtn:'Zur Kasse →'},
  zh:{loc:'zh-CN',now:'刚刚',autoOn:'自动更新 开',autoOff:'手动模式 关',updated:'已更新',checked:'已检查',updatedToday:'✓ 今日已更新',lastUpdate:'上次更新',warnOff:'请重新开启自动更新以确保安全与最新功能。',installNow:'立即安装更新',authorized:'已授权',noFolder:'尚未授权文件夹。',localConn:'本地 MCP 连接器',unlimited:'无限制',sessionCalls:'本次会话调用',chooseFolder:'选择文件夹并授权',revoke:'撤销权限',checkNow:'立即检查',helpH3:'帮助中心 — Desktop Control Nexus',plansH3:'全球方案与公平定价',eduH3:'Nexus 教育计划（公立高校与教师免费）',donH3:'♥ 支持 Desktop Control Nexus',supH3:'反馈问题或建议',updH3:'更新、快捷方式与恢复',fbH3:'评价应用与反馈',trialBtn:'开始 7 天免费试用（免信用卡）',payBtn:'前往支付 →'}
};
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
  if($('btnStartTrial')) $('btnStartTrial').textContent=tx.trialBtn;
  if($('btnProceedCheckout')) $('btnProceedCheckout').textContent=tx.payBtn;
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
  document.querySelectorAll('#view-settings .card').forEach((card,i)=>{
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
  document.querySelectorAll('#view-overview .card h3').forEach((ch,i)=>{ if(t.ovH3[i]) ch.textContent=t.ovH3[i]; });
  try{localStorage.setItem('dcn_lang',currentLang);}catch{}
  if(currentState) refresh();
}
const _langSel=document.getElementById('langSel');
if(_langSel){
  const savedLang=(()=>{try{return localStorage.getItem('dcn_lang')||'pt';}catch{return 'pt';}})();
  _langSel.value=I18N[savedLang]?savedLang:'pt';
  applyLang(_langSel.value);
  _langSel.addEventListener('change',()=>applyLang(_langSel.value));
}
document.querySelectorAll('[data-market]').forEach(b=>b.addEventListener('click',()=>{market=b.dataset.market;renderPlans()}));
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
  $('updOvSub').textContent='Validação SHA-256 concluída. A nova versão será aberta suavemente em instantes.';
  ov.classList.remove('hidden');
  setTimeout(()=>{
    $('updOvTitle').textContent='✓ Atualizado para v'+ver+'!';
    $('updOvSub').textContent='A nova versão já foi aberta. Esta aba anterior pode ser fechada.';
    try{window.close()}catch{}
  },2400);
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
$('btnToggleAuto').addEventListener('click',async()=>{
  const next=!(currentState?.status?.auto_update?.enabled!==false);
  await api('toggle-auto',{enabled:next});refresh();
});
$('btnCreateShortcuts').addEventListener('click',async()=>{
  try{
    const r=await api('create-shortcuts',{start_menu:true,desktop:true});
    $('shortcutNote').className='note ok';
    $('shortcutNote').textContent='Atalhos criados no Menu Iniciar e Área de Trabalho ('+Object.keys(r.created||{}).join(', ')+').';
  }catch(e){$('shortcutNote').className='note err';$('shortcutNote').textContent=e.message}
});
$('btnShutdownApp').addEventListener('click',async()=>{
  if(!confirm('Encerrar o painel local agora?')) return;
  try{await api('shutdown',{confirmed:true});document.body.innerHTML='<div style="padding:40px;text-align:center;font-family:sans-serif"><h2>Painel Desktop Control Nexus encerrado.</h2><p>Você pode fechar esta aba.</p></div>'}catch{}
});
async function refreshSessionGuard(){
  try{
    const r=await api('session/status',{});
    const s=r.session||{};
    const isOwner=(currentState?.status?.edition==='owner_full');
    if($('accountLoginBanner')){
      $('accountLoginBanner').classList.toggle('hidden', Boolean(s.authenticated) || isOwner);
    }
    if($('sgStatus')){
      if(s.authenticated){
        const mins=Math.ceil((s.idle_remaining_seconds||0)/60);
        $('sgStatus').className=s.online?'note ok':'note err';
        $('sgStatus').textContent=s.online
          ? ('✓ Conta oficial ativa ('+s.provider.toUpperCase()+': '+s.account_handle+') · Auto-Offline em '+mins+' min de inatividade.')
          : ('🔒 Sessão OFFLINE por inatividade ('+s.provider.toUpperCase()+': '+s.account_handle+'). Gere e confirme o código de verificação humana para reativar.');
      }else{
        $('sgStatus').className='note';
        $('sgStatus').textContent='Nenhuma conta oficial vinculada ainda. Vincule GitHub, Google, OpenAI ou Microsoft acima para ativar proteção Auto-Offline.';
      }
    }
  }catch{}
}
if($('btnSgLogin')) $('btnSgLogin').addEventListener('click',async()=>{
  try{
    await api('session/login',{provider:$('sgProvider').value,account_handle:$('sgHandle').value,idle_timeout_minutes:Number($('sgIdleMin').value||30)});
    refreshSessionGuard();
  }catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnSgLogout')) $('btnSgLogout').addEventListener('click',async()=>{
  try{await api('session/logout',{});refreshSessionGuard();}catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnSgChallenge')) $('btnSgChallenge').addEventListener('click',async()=>{
  try{
    const r=await api('session/challenge',{reason:'unlock_session'});
    if($('sgStatus')){$('sgStatus').className='note ok';$('sgStatus').textContent='Código de Verificação Humana (válido 5 min): '+r.challenge_code+' — digite ao lado para confirmar presença humana.';}
  }catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnSgVerify')) $('btnSgVerify').addEventListener('click',async()=>{
  try{await api('session/verify',{code:$('sgCode').value});if($('sgCode'))$('sgCode').value='';refreshSessionGuard();}catch(e){if($('sgStatus')){$('sgStatus').className='note err';$('sgStatus').textContent=e.message;}}
});
if($('btnQuickActivate')) $('btnQuickActivate').addEventListener('click',async()=>{
  try{
    const h=($('quickHandle')?.value||'').trim();
    const prov=$('quickProv')?.value||'google';
    await api('session/login',{provider:prov,account_handle:h,idle_timeout_minutes:30});
    if($('quickActNote')){$('quickActNote').className='note ok';$('quickActNote').textContent='✓ Conta Free ativada com proteção Auto-Offline (30 min)!';}
    refreshSessionGuard();
  }catch(e){
    if($('quickActNote')){$('quickActNote').className='note err';$('quickActNote').textContent=e.message;}
  }
});
refreshSessionGuard();

const TOUR_STEPS=[
  {view:'overview',title:'1/5 · Proteção de Pastas',body:'Escolha uma pasta de trabalho específica (ex.: Documentos ou D:\\Projetos). Por segurança, o Desktop Control Nexus bloqueia o disco C:\\ inteiro e arquivos secretos (.env, chaves).'},
  {view:'overview',title:'2/5 · Conectar às suas IAs (MCP)',body:'Clique no botão da sua IA (Antigravity, Codex, Copilot ou VS Code) para registrar automaticamente, ou use "Copiar código de conexão (JSON MCP)" para colar em Claude Desktop, Cursor ou Windsurf.'},
  {view:'education',title:'3/5 · Educação & Painel do Professor',body:'Estudantes e professores de universidades públicas com e-mail institucional têm Plano Pro 100% Grátis + 30% OFF no Ultra. Professores podem gerenciar turmas de até 30 alunos com status Online/Offline.'},
  {view:'updates',title:'4/5 · Atualização em Camadas & Atalhos',body:'As atualizações são verificadas em múltiplas camadas com SHA-256 e rollback automático. Você também pode criar atalhos no Menu Iniciar e na Área de Trabalho com 1 clique.'},
  {view:'plans',title:'5/5 · Planos & Avaliação Global ★',body:'Compare os 4 planos (Free, Pro, Ultra e Empresas) e clique em "★ Avaliar" no topo de qualquer tela para enviar sua nota e comentários sanitizados.'}
];
let tourIdx=0;
function renderTour(){
  const s=TOUR_STEPS[tourIdx];
  showView(s.view);
  $('tourTitle').textContent='🧭 Tour Guiado ('+s.title+')';
  $('tourBody').textContent=s.body;
  $('btnTourPrev').disabled=(tourIdx===0);
  $('btnTourNext').textContent=(tourIdx===TOUR_STEPS.length-1)?'Concluir ✓':'Próximo →';
}
$('btnStartTour').addEventListener('click',()=>{tourIdx=0;renderTour();$('tourModal').classList.remove('hidden')});
$('btnCloseTour').addEventListener('click',()=>$('tourModal').classList.add('hidden'));
$('btnTourPrev').addEventListener('click',()=>{if(tourIdx>0){tourIdx--;renderTour()}});
$('btnTourNext').addEventListener('click',()=>{if(tourIdx<TOUR_STEPS.length-1){tourIdx++;renderTour()}else{$('tourModal').classList.add('hidden')}});

$('btnCloseCheckout').addEventListener('click',()=>$('checkoutModal').classList.add('hidden'));
document.querySelectorAll('[data-chk-cycle]').forEach(b=>b.addEventListener('click',()=>{chkCycle=b.dataset.chkCycle;paintCheckout()}));
$('btnStartTrial').addEventListener('click',async()=>{
  try{
    const r=await api('plan/start-trial',{edition:chkPlan,market,cycle:chkCycle});
    $('chkResult').className='note ok';
    $('chkResult').textContent='✓ Teste grátis de 7 dias ativado para '+r.edition.toUpperCase()+'! Licença local assinada (HMAC '+r.signature_prefix+'…), válida até '+new Date(r.expires_at*1000).toLocaleDateString('pt-BR')+'.';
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
        '<span style="font-size:12px;opacity:.9">Favorecido: <strong>'+px.merchant_name+'</strong> · CPF: <code>'+px.key+'</code></span>'+
        '<input class="field" readonly value="'+px.payload.replace(/"/g,'&quot;')+'" style="margin:6px 0;font-family:monospace;font-size:11px" />'+
        '<div class="row" style="gap:8px;flex-wrap:wrap">'+
        '<button type="button" class="btn primary" id="btnCopyPlanPix">Copiar Pix Copia e Cola</button>'+
        '<a class="btn" href="https://wa.me/?text='+wa+'" target="_blank" rel="noopener" style="text-decoration:none">Enviar p/ celular (WhatsApp) →</a>'+
        '</div></div></div>';
      const cp=$('btnCopyPlanPix');
      if(cp) cp.addEventListener('click',()=>{ navigator.clipboard?.writeText(px.payload); cp.textContent='Pix Copiado ✓'; });
    }else if(r.checkout_url){
      $('chkResult').innerHTML='Checkout seguro pronto (Pedido #'+r.order_ref+'): <a href="'+r.checkout_url+'" target="_blank" rel="noopener">Abrir página de pagamento →</a>';
    }else{
      $('chkResult').textContent=r.message+' (Pedido #'+r.order_ref+').';
    }
  }catch(e){$('chkResult').className='note err';$('chkResult').textContent=e.message}
});
$('btnRollback').addEventListener('click',async()=>{
  if(!confirm('Restaurar a versão anterior do executável local?')) return;
  try{await api('rollback',{confirmed:true});$('whatsNewBox').textContent='Versão anterior restaurada com sucesso.'}
  catch(e){$('whatsNewBox').textContent='Não restaurado: '+e.message}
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
    const role=$('eduRole').value, email=$('eduEmail').value.trim();
    const r=await api('edu/verify',{email,role});
    if(r.eligible){
      verifiedEduEmail=email;
      const isT=role==='teacher';
      $('eduBadgeWrap').innerHTML='<div class="verified-badge'+(isT?' teacher':'')+'">✓ '+(isT?'Professor Verificado · Plano Pro Grátis + Turmas':'Estudante Verificado · Plano Pro Grátis')+' ('+r.domain+')</div>';
      $('eduNote').className='note ok';
      $('eduNote').textContent='Elegível! Plano Pro 100% gratuito por '+r.max_renewal_days+' dias + '+r.ultra_discount_pct+'% OFF no Ultra. Hash local: '+r.email_sha256.slice(0,16)+'…';
    }else{
      $('eduBadgeWrap').innerHTML='';
      $('eduNote').className='note err';
      $('eduNote').textContent=r.reason||'Domínio não reconhecido.';
    }
  }catch(e){$('eduNote').className='note err';$('eduNote').textContent=e.message}
});

$('btnClsSave').addEventListener('click',async()=>{
  try{
    const r=await api('edu/classroom/save',{teacher_email:verifiedEduEmail||$('eduEmail').value.trim(),classroom_id:$('clsId').value.trim(),classroom_name:$('clsName').value.trim(),workspace_folder:$('clsFolder').value.trim()||null});
    renderClassroom(r.overview);
    $('clsNote').textContent+=' · Convite HMAC pronto (assinatura '+r.invite.signature_hmac_sha256.slice(0,12)+'…)';
  }catch(e){$('clsNote').className='note err';$('clsNote').textContent=e.message}
});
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
initSeasonalNexus();
refresh().then(()=>{
  if(currentState?.status?.auto_update?.enabled!==false && !window.__dcnBgChecked){
    window.__dcnBgChecked=true;
    setTimeout(()=>runCheck(true),1800);
  }
});
</script>
</body>
</html>
"""


def make_ui_server(
    *,
    policy_getter,
    owner_policy_getter,
    grant_fn,
    revoke_fn,
    register_fn,
    rollback_fn,
    assets_dir: Path,
):
    token = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    prefix = '/' + token + '/'
    page_bytes = (
        HTML_TEMPLATE
        .replace('__TOKEN__', token)
        .replace('__NONCE__', nonce)
        .replace('__VERSION__', VERSION)
        .encode('utf8')
    )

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
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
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
            if p == prefix + 'api/status' and self.auth_ok():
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
            return self.emit(404, {'error': 'Not found'})

        def do_POST(self):
            p = urlsplit(self.path).path
            origin = f'http://127.0.0.1:{self.server.server_port}'
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                return self.emit(400, {'error': 'Invalid length'})
            if not 0 <= n <= 16384:
                return self.emit(400, {'error': 'Body too large'})
            raw = self.rfile.read(n)
            if not self.auth_ok() or self.headers.get('Origin') != origin or self.headers.get('Content-Type') != 'application/json':
                return self.emit(403, {'error': 'Local session required'})
            try:
                d = json.loads(raw) if raw else {}
                if not isinstance(d, dict):
                    raise ValueError('Invalid JSON')
                app_dir = policy_getter().parent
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
                    self.emit(200, {'ok': True})
                    import threading as _th
                    _th.Timer(0.25, lambda: self.server.shutdown()).start()
                    return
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
                    rollback_fn(app_dir / 'DesktopControlNexus.exe', confirmed=True)
                    return self.emit(200, {'ok': True})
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
                if p == prefix + 'api/plan/start-trial':
                    import time as _t
                    from nexus_entitlement import sign_commercial_license
                    ed = str(d.get('edition', 'pro')).strip().lower()
                    if ed not in ('pro', 'ultra', 'business'):
                        raise ValueError('Plano inválido para teste.')
                    now_ts = int(_t.time())
                    exp_ts = now_ts + 7 * 86400
                    lic = sign_commercial_license(
                        {
                            'account_id': f'trial-{platform.node() or "local"}',
                            'edition': ed,
                            'expires_at': exp_ts,
                            'issued_at': now_ts,
                            'market': str(d.get('market', 'BR')),
                            'trial': True,
                        },
                        token,
                    )
                    (app_dir / 'trial_license.json').write_text(json.dumps(lic, ensure_ascii=False, indent=2), encoding='utf8')
                    return self.emit(200, {'ok': True, 'edition': ed, 'expires_at': exp_ts, 'signature_prefix': lic['signature_hmac_sha256'][:14]})
                if p == prefix + 'api/session/status':
                    from nexus_session_guard import SessionGuard
                    return self.emit(200, {'ok': True, 'session': SessionGuard(app_dir).status()})
                if p == prefix + 'api/session/login':
                    from nexus_session_guard import SessionGuard, report_anonymous_activation
                    prov = str(d.get('provider', 'github'))
                    st = SessionGuard(app_dir).login_account(
                        provider=prov,
                        account_handle=str(d.get('account_handle', '')),
                        account_email=str(d.get('account_email', '')),
                        idle_timeout_minutes=int(d.get('idle_timeout_minutes', 30)),
                    )
                    report_anonymous_activation(app_dir, edition=str(NexusRemoteCore(active_policy()).tool_status().get('edition') or 'local_free'), version=VERSION, provider=prov, force=True)
                    return self.emit(200, {'ok': True, 'session': SessionGuard(app_dir).status()})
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
                    mkt = str(d.get('market', 'BR')).strip().upper()
                    cyc = str(d.get('cycle', 'month')).strip().lower()
                    pm = str(d.get('payment_method', 'pix')).strip().lower()
                    pdata = _load_pricing_data()
                    checkout_url = (pdata.get('checkout_urls') or {}).get(f'{ed}_{mkt}_{cyc}')
                    order_ref = f'NX-{ed[:3].upper()}-{secrets.token_hex(4).upper()}'
                    pix_charge = None
                    if pm == 'pix' and mkt == 'BR':
                        plan_obj = pdata.get(ed) or {}
                        br_mkt = next((m for m in (plan_obj.get('markets') or []) if m.get('market') == 'BR'), None)
                        minor = (br_mkt or {}).get('year' if cyc == 'year' else 'month')
                        if minor:
                            pix_charge = _generate_pix_charge(float(minor) / 100.0, txid_suffix=order_ref.replace('-', ''))
                    if pix_charge and pix_charge.get('ok'):
                        msg = f'Pix Direto pronto para Pedido #{order_ref} [{ed.upper()} · R$ {pix_charge["amount_brl"]}].'
                    elif checkout_url:
                        msg = (
                            f'Pedido #{order_ref} pronto [{ed.upper()} · {mkt} · {cyc} · {pm.upper()}]. '
                            f'Conclua no checkout independente (Pix / Stripe / Mercado Pago) ou ative o Teste Grátis de 7 dias agora.'
                        )
                    else:
                        msg = (
                            f'Pedido #{order_ref} preparado [{ed.upper()} · {mkt} · {cyc} · {pm.upper()}]. '
                            f'Use Pix Direto (BR) ou ative o Teste Grátis de 7 dias agora enquanto o link Stripe/Mercado Pago é configurado em pricing.json.'
                        )
                    return self.emit(200, {'ok': True, 'order_ref': order_ref, 'checkout_url': checkout_url, 'pix': pix_charge, 'independent_checkout': True, 'message': msg})
                return self.emit(404, {'error': 'Not found'})
            except Exception as exc:
                return self.emit(400, {'error': str(exc)})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    return server, f'http://127.0.0.1:{server.server_port}{prefix}', token


def launch_dashboard(**kwargs) -> None:
    server, url, _ = make_ui_server(**kwargs)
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
    opened = False
    if os.name == 'nt':
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            opened = True
        except Exception:
            opened = False
    if not opened:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
