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
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from nexus_diagnostics import VALID_CATEGORIES, build_github_issue_url, build_sanitized_report, save_local_report
from nexus_entitlement import COMMERCIAL_PLANS, FREE_TOOLS, grant_owner_policy, revoke_owner_policy
from nexus_remote_core import NexusRemoteCore, VERSION
from nexus_updater import AutoUpdater

VALID_THEMES = ('matte-dark', 'daylight', 'nexus-midnight', 'matte-emerald')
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

.plans{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-top:14px}
.plan{background:var(--bg-soft);border:1px solid var(--edge);border-radius:14px;padding:18px;display:flex;flex-direction:column;gap:8px}
.plan.featured{border-color:var(--accent);box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 30%,transparent)}
.plan .price{font-size:24px;font-weight:800;font-variant-numeric:tabular-nums}
.plan .subprice{font-size:12px;color:var(--muted)}

.field{width:100%;padding:9px 12px;border-radius:9px;border:1px solid var(--edge-hi);background:var(--bg-soft);color:var(--text);margin-bottom:10px}
.hidden{display:none!important}
footer{text-align:center;color:var(--muted);font-size:11px;margin-top:26px;padding-top:14px;border-top:1px solid var(--edge)}

@media(max-width:920px){
  [data-layout="studio"] .shell{grid-template-columns:1fr}
  [data-layout="studio"] .sidebar{display:none}
  [data-layout="studio"] .topbar-nav{display:flex}
  .bento-grid,.tool-list,.plans,.kpis{grid-template-columns:1fr}
  .card.span2{grid-column:span 1}
  .clients{grid-template-columns:repeat(2,minmax(0,1fr))}
}
</style>
</head>
<body>
<header>
  <div class="brand">
    <img src="nexus.png" alt="Desktop Control Nexus">
    <div>
      <h1>Desktop Control Nexus</h1>
      <small>Nexus IA by BeFree · v__VERSION__ · Desenvolvido por Isaías Mariano</small>
    </div>
  </div>
  <div class="controls">
    <div class="pill-group" role="group" aria-label="Layout do painel">
      <button class="pill-btn" data-set-layout="bento">Bento</button>
      <button class="pill-btn" data-set-layout="studio">Estúdio</button>
      <button class="pill-btn" data-set-layout="compact">Enxuto</button>
      <button class="pill-btn" data-set-layout="command">Foco</button>
    </div>
    <select id="themeSel" class="sel" aria-label="Tema visual">
      <option value="matte-dark">Fosco Escuro</option>
      <option value="daylight">Dia Claro</option>
      <option value="nexus-midnight">Noite Nexus</option>
      <option value="matte-emerald">Fosco Esmeralda</option>
    </select>
    <button id="dayNightBtn" class="btn" title="Alternar Dia / Noite">☀ / ☾</button>
    <span id="statusChip" class="status-chip"><i class="dot"></i><span>Verificando…</span></span>
  </div>
</header>

<div class="wrap">
  <div class="cmd-bar">
    <span>⌘</span>
    <input id="cmdSearch" placeholder="Filtrar ferramentas MCP ou ações rápidas (ex: edit_block, process, search, report)...">
  </div>

  <div class="topbar-nav">
    <button class="nav-btn active" data-view="overview">Painel</button>
    <button class="nav-btn" data-view="tools">24 Ferramentas</button>
    <button class="nav-btn" data-view="updates">Atualizações</button>
    <button class="nav-btn" data-view="support">Relatar Erro</button>
    <button class="nav-btn" data-view="plans">Planos</button>
  </div>

  <div class="shell">
    <aside class="sidebar">
      <div class="side-title">Controle Local</div>
      <button class="nav-btn active" data-view="overview">Painel Principal</button>
      <button class="nav-btn" data-view="tools">Catálogo (24 Ferramentas)</button>
      <button class="nav-btn" data-view="updates">Atualizações &amp; Novidades</button>
      <div class="side-title">Qualidade &amp; Planos</div>
      <button class="nav-btn" data-view="support">Relatar Erro / Suporte</button>
      <button class="nav-btn" data-view="plans">Planos Free / Pro</button>
    </aside>

    <main>
      <section class="hero">
        <div>
          <div class="hero-kicker">ZERO TELEMETRIA · WINDOWS NATIVO · MCP</div>
          <h2>Controle preciso para suas IAs, no seu ritmo.</h2>
          <p>24 ferramentas MCP com edição cirúrgica SHA-256, PowerShell UTF-8 seguro, atualizações automáticas verificadas e relato sanitizado direto para o Nexus.</p>
        </div>
        <img class="hero-logo" src="nexus.png" alt="Logo Nexus">
      </section>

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
            <p class="sub">Somente pastas que você escolher explicitamente ficam acessíveis às IAs. Segredos (.env, chaves) são sempre bloqueados.</p>
            <div class="row">
              <button id="btnChooseFolder" class="btn primary">Escolher pasta e autorizar</button>
              <button id="btnRevoke" class="btn danger">Revogar acesso</button>
            </div>
            <div id="rootsNote" class="note">Verificando autorização local…</div>
          </div>

          <div class="card">
            <h3>Conectar aos Clientes de IA</h3>
            <p class="sub">Registro automático via MCP stdio local (sem porta pública, sem rastreamento).</p>
            <div class="clients">
              <button class="btn" data-client="agy">Antigravity</button>
              <button class="btn" data-client="codex">Codex</button>
              <button class="btn" data-client="copilot">Copilot</button>
              <button class="btn" data-client="code">VS Code</button>
            </div>
            <div id="clientNote" class="note">Clique no cliente instalado para registrar o Desktop Control Nexus.</div>
          </div>

          <div class="card">
            <h3>Atualização Automática Segura</h3>
            <p class="sub">Verifica novas versões no GitHub oficial, valida SHA-256 + <code>--self-check</code> e faz rollback automático se algo falhar.</p>
            <div class="row">
              <button id="btnCheckUpdate" class="btn primary">Verificar agora</button>
              <button id="btnToggleAuto" class="btn">Alternar automático</button>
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

      <!-- VIEW: UPDATES -->
      <section id="view-updates" class="view hidden">
        <div class="card">
          <h3>Central de Atualizações &amp; Novidades</h3>
          <p class="sub">Versão instalada: <strong>v__VERSION__</strong> · Repositório oficial verificado por SHA-256.</p>
          <div class="row" style="margin-bottom:12px">
            <button id="btnCheckUpdate2" class="btn primary">Verificar e preparar atualização</button>
            <button id="btnRollback" class="btn danger">Restaurar versão anterior</button>
          </div>
          <div id="whatsNewBox" class="note">Nenhuma atualização pendente. Quando uma nova versão for aplicada, o resumo das melhorias aparecerá aqui.</div>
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
          <div class="row" style="justify-content:space-between">
            <div>
              <h3>Planos Globais — Preço Justo para Adoção em Massa</h3>
              <p class="sub">4× mais barato que Desktop Commander Pro e 6× mais barato que AnyDesk Solo. Downgrade automático para Free garantido.</p>
            </div>
            <div class="pill-group">
              <button class="pill-btn active" data-market="BR">Brasil (BRL)</button>
              <button class="pill-btn" data-market="US">Global (USD)</button>
              <button class="pill-btn" data-market="EUR_ZONE">Europa (EUR)</button>
            </div>
          </div>
          <div id="planCards" class="plans"></div>
        </div>
      </section>

      <footer>Desktop Control Nexus v__VERSION__ · Nexus IA by BeFree · Desenvolvido por Isaías Mariano · Interface 100% local (127.0.0.1) · Zero telemetria</footer>
    </main>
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
  BR:{sym:'R$ ',proM:'14,90',proY:'119,00',proEq:'R$ 9,91/mês',bizM:'39,90',bizY:'349,00'},
  US:{sym:'US$ ',proM:'4.90',proY:'39.00',proEq:'US$ 3.25/mo',bizM:'14.90',bizY:'129.00'},
  EUR_ZONE:{sym:'€ ',proM:'4.50',proY:'36.00',proEq:'€ 3.00/mo',bizM:'13.90',bizY:'119.00'}
};

function renderPlans(){
  const m=PLAN_DATA[market]||PLAN_DATA.BR;
  const items=[
    {name:'Free Local',price:m.sym+'0',sub:'Permanente · Sem cartão',ops:'15.000 ops/mês · 14 ferramentas (leitura, regex, documentos, diagnóstico)',feat:false},
    {name:'Pro',price:m.sym+m.proM+'/mês',sub:'ou '+m.sym+m.proY+'/ano ('+m.proEq+' · 33% OFF)',ops:'100.000 ops/mês · 24 ferramentas completas + edição SHA-256 + processos + 7 dias grátis',feat:true},
    {name:'Business',price:m.sym+m.bizM+'/mês',sub:'ou '+m.sym+m.bizY+'/ano',ops:'300.000 ops/mês · 24 ferramentas + recibos multi-dispositivo + fila prioritária',feat:false}
  ];
  $('planCards').replaceChildren(...items.map(p=>{
    const card=document.createElement('div');card.className='plan'+(p.feat?' featured':'');
    card.innerHTML=`<strong>${p.name}</strong><div class="price">${p.price}</div><div class="subprice">${p.sub}</div><div class="sub">${p.ops}</div>`;
    return card;
  }));
  document.querySelectorAll('[data-market]').forEach(b=>b.classList.toggle('active',b.dataset.market===market));
}

async function refresh(){
  try{
    const d=await api('status');
    currentState=d;
    allTools=d.tools||[];
    const st=d.status||{};
    const ok=!!st.read_authorized;
    $('statusChip').className='status-chip'+(ok?' ok':'');
    $('statusChip').querySelector('span').textContent=ok?('Ativo · '+st.edition):'Aguardando pasta';
    $('kEdition').textContent=st.edition==='owner_full'?'Owner Full':st.edition==='local_free'?'Free Local':(st.edition||'Free');
    $('kTools').textContent=(st.write_authorized?24:14)+' / 24';
    $('kScopes').textContent=(st.scopes||[]).join(', ')||'nenhum';
    $('kRoots').textContent=String(st.roots_count||0);
    $('kPersist').textContent=st.rolling_daily_hours?('Persistência '+st.rolling_daily_hours+'h'):'Consentimento local';
    const au=st.auto_update||{};
    $('kUpdate').textContent=au.enabled?'Ativo':'Pausado';
    $('kUpdateSub').textContent=au.available_version?('v'+au.available_version+' disponível'):(au.last_result||'SHA-256 verificado');
    $('rootsNote').className='note'+(ok?' ok':'');
    $('rootsNote').textContent=ok?('Autorizado ('+st.roots_count+' pasta(s))'+(st.roots&&st.roots.length?': '+st.roots.join(' · '):'')):'Nenhuma pasta autorizada ainda. Clique em "Escolher pasta e autorizar".';
    if(au.whats_new){$('whatsNewBox').textContent='Novidades v'+(au.last_applied_version||'')+':\n'+au.whats_new}
    if(d.audit){$('auditNote').textContent='Chamadas nesta sessão: '+d.audit.total_calls+' · Log rotativo: '+d.audit.audit_log_bytes+' bytes · Zero telemetria'}
    renderTools($('toolFilter').value||'');
  }catch(e){
    $('rootsNote').className='note err';$('rootsNote').textContent=e.message;
  }
}

document.querySelectorAll('[data-set-layout]').forEach(b=>b.addEventListener('click',()=>applyPrefs(document.documentElement.dataset.theme,b.dataset.setLayout)));
$('themeSel').addEventListener('change',()=>applyPrefs($('themeSel').value,document.documentElement.dataset.layout));
$('dayNightBtn').addEventListener('click',()=>{
  const cur=document.documentElement.dataset.theme;
  applyPrefs(cur==='daylight'?'matte-dark':'daylight',document.documentElement.dataset.layout);
});
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.view)));
document.querySelectorAll('[data-jump]').forEach(b=>b.addEventListener('click',()=>showView(b.dataset.jump)));
document.querySelectorAll('[data-market]').forEach(b=>b.addEventListener('click',()=>{market=b.dataset.market;renderPlans()}));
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
  try{await api('register',{client:b.dataset.client});$('clientNote').className='note ok';$('clientNote').textContent='Registrado com sucesso em '+b.textContent+'. Reinicie o cliente se necessário.'}
  catch(e){$('clientNote').className='note err';$('clientNote').textContent=e.message}
}));
async function runCheck(){
  $('updateNote').textContent='Verificando releases oficiais com SHA-256…';
  try{
    const r=await api('check-update',{force:true});
    if(r.update_available){
      const msg='Nova versão v'+r.release.version+' encontrada!\n'+(r.release.changelog||'').slice(0,500);
      $('updateNote').className='note ok';$('updateNote').textContent=msg;$('whatsNewBox').textContent=msg;
    }else{$('updateNote').className='note ok';$('updateNote').textContent='Você já está na versão mais recente (v__VERSION__).'}
    refresh();
  }catch(e){$('updateNote').className='note err';$('updateNote').textContent=e.message}
}
$('btnCheckUpdate').addEventListener('click',runCheck);
$('btnCheckUpdate2').addEventListener('click',runCheck);
$('btnToggleAuto').addEventListener('click',async()=>{
  const next=!(currentState?.status?.auto_update?.enabled);
  await api('toggle-auto',{enabled:next});refresh();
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

try{applyPrefs(localStorage.getItem('dcn_theme')||'matte-dark',localStorage.getItem('dcn_layout')||'bento')}catch(e){applyPrefs('matte-dark','bento')}
renderPlans();
refresh();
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
                return self.emit(200, {'status': core.tool_status(), 'tools': tools, 'audit': core.audit.stats()})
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
                        picked = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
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
                    target = app_dir / 'DesktopControlNexus.exe' if getattr(sys, 'frozen', False) else None
                    return self.emit(200, upd.check_and_stage_if_due(force=True, apply_to=target))
                if p == prefix + 'api/toggle-auto':
                    upd = AutoUpdater(app_dir, VERSION)
                    return self.emit(200, upd.set_enabled(bool(d.get('enabled', True))))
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
                return self.emit(404, {'error': 'Not found'})
            except Exception as exc:
                return self.emit(400, {'error': str(exc)})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    return server, f'http://127.0.0.1:{server.server_port}{prefix}', token


def launch_dashboard(**kwargs) -> None:
    server, url, _ = make_ui_server(**kwargs)
    print('Desktop Control Nexus: painel local iniciado. Feche esta janela para encerrar.', flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
