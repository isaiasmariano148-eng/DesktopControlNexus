# Privacy Policy — Desktop Control Nexus

**Effective Date:** December 2026  
**Publisher:** Nexus IA by BeFree (Developer: Isaías Mariano)  
**Repository:** https://github.com/isaiasmariano148-eng/DesktopControlNexus

## 1. Zero Telemetry Architecture
Desktop Control Nexus runs **100% locally** on the user's Windows computer over `stdio` MCP and loopback `127.0.0.1` UI.
- We do **not** collect usage telemetry, keystrokes, screenshots, file contents, or terminal commands.
- All folder grants, session guards, HMAC licenses, audit receipts, and ratings are stored exclusively in `%LOCALAPPDATA%\DesktopControlNexus`.

## 2. Optional Network Calls (User-Initiated Only)
The application only accesses the network when explicitly permitted or triggered by the user:
1. **Verified Auto-Updates:** Checks official GitHub Releases (`isaiasmariano148-eng/DesktopControlNexus`) and verifies SHA-256 checksums before applying updates.
2. **Issue Reporting:** When the user clicks *Report Issue*, personal paths (`C:\Users\...`), emails, and API tokens are automatically masked before opening a pre-filled GitHub Issue draft.
3. **App Management (`winget`):** When the user explicitly authorizes installing/searching Windows apps via `nexus_manage_apps`, Windows Package Manager (`winget`) connects to Microsoft's official package repository.
4. **Anonymous Activation Counter (Zero PII):** On startup/login, the app sends a minimal anonymous count (`install_id_hash`, `edition` tier, and `version`) to `desktop-control-nexus-telemetry.nexus-befree.workers.dev` so we can detect broken releases or installation anomalies. Zero filenames, commands, emails, or personal data are ever transmitted. You may opt out anytime via `NEXUS_DISABLE_ACTIVATION_PING=1`.

## 3. Data Deletion
Uninstalling or deleting `%LOCALAPPDATA%\DesktopControlNexus` permanently removes 100% of local configuration, audit logs, and session state.

## 4. Contact
Security & privacy inquiries: https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues
