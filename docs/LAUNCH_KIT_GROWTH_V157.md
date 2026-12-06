# Desktop Control Nexus v1.5.7 — Active Growth & Launch Kit (100% Free Channels)

Use these ready-to-publish English posts backed by our real verified benchmarks (`docs/BENCHMARK_V153_WARM_UIA.md` + `docs/STRESS_TEST_COMPLEX_V152.md`).

---

## 1. Reddit (`r/mcp`, `r/ClaudeAI`, `r/LocalLLaMA`)
**Title:**
> I built a zero-telemetry Windows MCP server (35 tools) with a persistent Warm UI Automation worker — 1.8 ms p50 inspect vs 4–8s Computer Use vision loops

**Body:**
> I got tired of Windows MCP tools flashing black PowerShell windows, corrupting UTF-8 accents, taking 4–8 seconds per screenshot loop, or shipping telemetry.
>
> So I built **Desktop Control Nexus** (`v1.5.7`, MIT / Free tier permanent):
> - **35 native Windows MCP tools** (14 permanent Free read-only + 21 Pro/Owner write, process, WinGet & GUI tools)
> - **Warm UI Automation Booster (`nexus_ui_turbo`):** Persistent hidden `.NET UIAutomationClient` worker (`CREATE_NO_WINDOW`) with `OrCondition` interactive filtering + native `ValuePattern` / `TogglePattern` / `InvokePattern` execution.
>   - **1.8 ms p50** on warm UIA inspects (`130.9 ms` on live Google Chrome vs `4,000–8,000 ms` pure vision Computer Use — ~90% fewer tokens)
>   - Works even when `SetCursorPos` is blocked by UAC or background sessions
> - **Surgical SHA-256 optimistic-lock file edits** (never silently corrupts files)
> - **Instant Windows Registry app inventory (`16.6 ms p50`)** + guarded `winget` install/upgrade (`confirm_app_id` anti-prompt-injection)
> - **Zero telemetry** + configurable **Idle Auto-Offline & 6-digit Human Verification**
>
> **Try it in 10 seconds:**
> - **npm:** `npx -y desktop-control-nexus`
> - **Official MCP Registry:** `io.github.isaiasmariano148-eng/desktop-control-nexus`
> - **Standalone Windows `.exe` / `.mcpb` (zero black console flashes):** https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/latest
> - **Remote HTTPS MCP (OAuth 2.1 + PKCE):** `https://desktop-control-nexus-mcp.queziaanglo.workers.dev/mcp`
>
> Full 121-second continuous stress test (2,604 ops, 0 engine failures) & Chrome form E2E benchmark in the repo. Feedback and Windows edge cases welcome!

---

## 2. Hacker News (`Show HN`)
**Title:**
> Show HN: Desktop Control Nexus – Zero-telemetry Windows MCP server with 1.8ms Warm UIA

**URL:**
> `https://github.com/isaiasmariano148-eng/DesktopControlNexus`

---

## 3. AlternativeTo (Submit as Free Alternative to *Desktop Commander* & *AnyDesk*)
- **App Name:** Desktop Control Nexus
- **Website:** `https://github.com/isaiasmariano148-eng/DesktopControlNexus`
- **Alternative to:** Desktop Commander MCP, Claude Computer Use, AnyDesk
- **Short Summary:** Zero-telemetry native Windows MCP server (35 tools) for AI agents — SHA-256 surgical edits, UTF-8 PowerShell, 1.8ms Warm UI Automation GUI control, and WinGet app management. Permanent Free tier + free Pro for public universities.

---

## 4. Dev.to Technical Article Angle
**Title:**
> Cutting Windows AI GUI Automation from 1,691ms to 130ms (and 1.8ms Warm) Using Persistent .NET UIAutomation in an MCP Server
- Include the exact benchmark table from `docs/BENCHMARK_V153_WARM_UIA.md` showing `Computer Use (4–8s)` vs `Windows-MCP (200–500ms)` vs `Desktop Control Nexus v1.5.2 (583ms)` vs `v1.5.3+ Warm UIA (1.8ms p50 / 130.9ms Chrome)`.
