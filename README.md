<p align="center">
  <img src="docs/media/cover.png" width="760" alt="Desktop Control Nexus — Privacy-First Windows MCP Server">
</p>

<h1 align="center">Desktop Control Nexus — Privacy-First Windows MCP Server (39 Tools: Screen Reading, Remote Desktop &amp; Ultra-Fast Form-Fill Booster)</h1>

<p align="center">
  <strong>English</strong> | <a href="README.pt-BR.md">Português (BR)</a> | <a href="https://isaiasmariano148-eng.github.io/DesktopControlNexus/">Website</a> | <a href="https://isaiasmariano148-eng.github.io/DesktopControlNexus/guides/control-windows-pc-with-ai.html">Setup guide</a> | <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/discussions">Questions</a>
</p>

<p align="center">
  Native Windows <strong>Desktop Commander &amp; TeamViewer Web alternative</strong> · <strong>v1.6.7</strong> · <strong>39 MCP Tools</strong> (Screen Reading, Live Remote Viewer, <strong>Ultra-Fast Semantic Form-Fill Booster</strong>, Clipboard, Mouse/Keyboard, Win32 UIA, <code>winget</code> Apps, SHA-256 File Edits &amp; UTF-8 PowerShell) · <strong>Remote Desktop MCP (HTTPS + OAuth 2.1)</strong> · <strong>Local privacy</strong> · Works with <strong>Claude Desktop, ChatGPT, VS Code, Cursor, Windsurf, Antigravity &amp; Codex</strong> · AI Discovery Index: <a href="llms.txt"><code>llms.txt</code></a>
</p>

<p align="center">
  <a href="https://www.npmjs.com/package/desktop-control-nexus"><img src="https://img.shields.io/badge/npm-npx_desktop--control--nexus-cb3837?style=for-the-badge&logo=npm" alt="npm"></a>
  <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/latest"><img src="https://img.shields.io/badge/Download-Windows_.exe_%2F_.mcpb-0f766e?style=for-the-badge" alt="Download Windows"></a>
  <a href="https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.isaiasmariano148-eng/desktop-control-nexus"><img src="https://img.shields.io/badge/MCP_Registry-Official-111827?style=for-the-badge" alt="Official MCP Registry"></a>
  <a href="https://desktop-control-nexus-mcp.queziaanglo.workers.dev"><img src="https://img.shields.io/badge/Remote_MCP-HTTPS_%2B_OAuth_2.1-2563eb?style=for-the-badge" alt="Remote MCP Bridge"></a>
  <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases"><img src="https://img.shields.io/github/downloads/isaiasmariano148-eng/DesktopControlNexus/total?style=for-the-badge&label=release%20downloads" alt="GitHub release downloads"></a>
  <img src="https://img.shields.io/badge/Tools-39_Native_Windows-059669?style=for-the-badge" alt="39 MCP Tools">
  <a href="https://glama.ai/mcp/servers/isaiasmariano148-eng/DesktopControlNexus"><img src="https://glama.ai/mcp/servers/isaiasmariano148-eng/DesktopControlNexus/badges/score.svg" alt="Glama MCP Score" height="28"></a>
  <a href="https://www.tensorblock.co/mcp/servers/github-isaiasmariano148-eng-desktopcontrolnexus-2320318b"><img src="https://mcp-index.tensorblock.co/v1/servers/github-isaiasmariano148-eng-desktopcontrolnexus-2320318b/badge.svg" alt="Indexed on TensorBlock MCP Index" /></a>
</p>

<p align="center">
  <a href="https://scorecard.dev/viewer/?uri=github.com/isaiasmariano148-eng/DesktopControlNexus"><img src="https://api.securityscorecards.dev/projects/github.com/isaiasmariano148-eng/DesktopControlNexus/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/projects/17861"><img src="https://www.bestpractices.dev/projects/17861/badge" alt="OpenSSF Best Practices"></a>
  <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/codeql.yml"><img src="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/codeql.yml/badge.svg" alt="CodeQL SAST"></a>
  <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/cflite_pr.yml"><img src="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/cflite_pr.yml/badge.svg" alt="ClusterFuzzLite Fuzzing"></a>
  <a href="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/slsa-release-ci.yml"><img src="https://github.com/isaiasmariano148-eng/DesktopControlNexus/actions/workflows/slsa-release-ci.yml/badge.svg" alt="CI & SLSA Level 3"></a>
</p>

---

## MCP Server Source Implementation (Included in This Repository)

This repository contains the complete **Model Context Protocol (MCP) stdio server implementation** in Python (zero external build step required to inspect or run from source):

- **Core MCP JSON-RPC 2.0 Server & 39 Tool Handlers:** [`nexus_remote_core.py`](nexus_remote_core.py) (`--mcp` stdio entrypoint)
- **Guided Remote Form-Fill Booster (Playwright DOM + Human CAPTCHA/Checkout Gates):** [`nexus_form_booster.py`](nexus_form_booster.py)
- **Entitlements & Policy Guard:** [`nexus_entitlement.py`](nexus_entitlement.py) · [`nexus_session_guard.py`](nexus_session_guard.py)
- **Local Control Panel UI & Auto-Updater:** [`nexus_ui.py`](nexus_ui.py) · [`nexus_updater.py`](nexus_updater.py)
- **Containerized Inspection / Glama Verification:** [`Dockerfile`](Dockerfile) · [`server.json`](server.json)

### Run Directly From Source (Python 3.11+ or Docker)

```bash
python nexus_remote_core.py --mcp
```

```bash
docker build -t desktop-control-nexus .
docker run -i --rm desktop-control-nexus
```

---

## Instant Setup (1 Line — Any MCP AI Client)

```bash
npx -y desktop-control-nexus
```

- **Windows Direct Installer (`.exe` / `.mcpb`, zero black console flashes):** [Download the latest version](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/latest)
- **Remote MCP Connector (HTTPS + OAuth 2.1 + PKCE for ChatGPT / Claude Connectors):** `https://desktop-control-nexus-mcp.queziaanglo.workers.dev/mcp`
- **E2E Benchmark vs Desktop Commander MCP:** [Read full benchmark report](docs/BENCHMARK_VS_DESKTOP_COMMANDER_V141.md)

### Claude Desktop / Cursor / Windsurf / Antigravity (`mcp_config.json`)

```json
{
  "mcpServers": {
    "desktop-control-nexus": {
      "command": "npx",
      "args": ["-y", "desktop-control-nexus"]
    }
  }
}
```

### VS Code (`.vscode/mcp.json`)

```json
{
  "servers": {
    "desktop-control-nexus": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "desktop-control-nexus"]
    }
  }
}
```

---

## What You Get

| Capability | How it works |
|---|---|
| **39 tools** | Files, PowerShell, screen, mouse, keyboard, windows, clipboard and `winget` |
| **Screen and GUI control** | Windows UI Automation, native screenshots, mouse and keyboard |
| **Remote control between two PCs** | Direct encrypted connection opened with a single-use code. After the trial, only one side needs a paid plan |
| **Remote MCP endpoint** | HTTPS with OAuth 2.1, for ChatGPT and Claude connectors |
| **Safe edits** | Every edit checks the file's SHA-256 and stops if the file changed |
| **Privacy** | File contents, screenshots, keystrokes and commands are not sent to us. An anonymous activation notice is sent at most every 12 hours and can be turned off. [Privacy policy](PRIVACY.md) |
| **Updates** | Automatic, with SHA-256 verification, a self-check and rollback |
| **Price** | Free plan with no end date (15,000 actions a month). Pro from $4.90 a month |

---

## Complete 39-Tool Catalog &amp; Feature Breakdown by Plan

### 16 Free-Tier &amp; 7-Day Trial Tools (Read, Search, System Telemetry &amp; Form-Fill Booster Trial)
`nexus_status`, `nexus_workspace`, `nexus_list_directory`, `nexus_read_file`, `nexus_read_text`, `nexus_read_multiple_files`, `nexus_file_info`, `nexus_search_files`, `nexus_search_content`, `nexus_inspect_document` (PDF/DOCX/XLSX), `nexus_get_config`, `nexus_usage_stats`, `nexus_list_processes`, `nexus_report_issue`, `nexus_system_telemetry` (live RAM/CPU/Disk/Screen health), plus **`nexus_form_booster`** *(unlocked in 7-Day Free Trial Preview for all users; paid Booster add-on on Pro/Ultra/Business after trial)*.

### 11 Write, Execution &amp; App Management Tools (Essential / Pro / Ultra / Business)
`nexus_write_file`, `nexus_edit_block` (SHA-256 surgical diff), `nexus_create_directory`, `nexus_move_file`, `nexus_delete_file` (safe trash), `nexus_start_process`, `nexus_read_process_output`, `nexus_interact_with_process`, `nexus_list_sessions`, `nexus_force_terminate`, `nexus_manage_apps` (`winget` + Windows Registry).

### 11 Native GUI, Screen Reading, Clipboard &amp; Remote Desktop Control Tools (Pro / Ultra / Business / Education)
`nexus_screen_capture`, `nexus_mouse_move`, `nexus_mouse_click`, `nexus_mouse_scroll`, `nexus_keyboard_type`, `nexus_keyboard_hotkey`, `nexus_list_windows`, `nexus_focus_window`, `nexus_open_url`, `nexus_ui_turbo` (Win32 UI Automation semantic Set-of-Mark inspector &amp; batch fill), `nexus_clipboard` (native Win32 Unicode clipboard read/write/clear) + **Interactive Browser Live Remote Viewer**.

### Paid Add-On: ⚡ Remote Form-Fill &amp; Registration Booster (`nexus_form_booster`)
- **What it does:** Reads all form inputs/labels/selects semantically (DOM + Windows UIA) in a single pass and fills multi-field forms (Google Play Console, SaaS onboarding, corporate registrations) instantaneously without slow pixel-by-pixel waiting, redacting passwords/IDs (`[REDACTED]`) and handing off to the human on CAPTCHA or checkout confirmation.
- **How to try &amp; unlock:** Included **free for 7 days** during the initial trial on every account so you can experience it firsthand. After the 7-day trial, available as a co-terminous add-on (**+$2.90/mo** · **+R$ 9,90/mês** · **+€2.70/mo**, 0% discount) exclusively on **Pro, Ultra, Business Prime/Platinum/Black, and Education** plans.

---

## Security & Architecture
- **Loopback-only Dashboard (`127.0.0.1`)** with CSP nonce, `X-Nexus-Session` token, and zero network exposure.
- **Secret Protection:** `.env`, `.ssh`, `.aws`, and full `C:\` root exposure are permanently blocked.
- **Verified Auto-Updates:** Always-on 2-layer SHA-256 verification + `--self-check` before swap + 1-version safe rollback.
- **Auto-Offline Protection:** Configurable idle auto-offline (`30 min / 8h / 12h`) + simple Google / GitHub / Email login.

## Plans & Global Education (Auto-Currency: USD / EUR / BRL)
- **Personal:** **Free** ($0 permanent, 15k ops/mo + automatic 7-day Pro with 30k ops on sign-up) · **Essential** ($2.90/mo · 60k ops) · **Pro** ($4.90/mo · 100k ops · all 39 tools) · **Ultra** ($9.90/mo · 350k ops · 12 parallel sessions).
- **Business & Institutions:** **Business Free** ($0 permanent for verified corporate domains · 30k ops · 20 tools) · **Business Prime** ($16.90/seat/mo · 500k ops) · **Business Platinum** ($22.90/seat/mo · 750k ops) · **Business Black** ($32.90/seat/mo · 1.2M ops · unlimited seats).
- **Nexus Education (BR, US, ES, FR):** Verified institutional domains (`.edu`, `.edu.br`, `uf*.br`, `if*.edu.br`, `ac-*.fr`, `educa.madrid.org`, etc.) unlock **Free Pro** for students/teachers, **Free Business Prime** for Federal Universities, and **50% OFF** for public school teachers.

---

<p align="center">
  <strong>Nexus IA by BeFree</strong> · Developed by <strong>Isaías Mariano</strong> · MIT License
</p>
