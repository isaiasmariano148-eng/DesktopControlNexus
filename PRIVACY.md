# Privacy Policy — Desktop Control Nexus

**Effective Date:** December 2026  
**Publisher:** Nexus IA by BeFree (Developer: Isaías Mariano)  
**Repository:** https://github.com/isaiasmariano148-eng/DesktopControlNexus

## 1. What stays on your computer
Desktop Control Nexus runs on your Windows computer over `stdio` MCP and a `127.0.0.1` panel.
- We do **not** receive file contents, screenshots, keystrokes, prompts or terminal commands.
- Folder grants, session state, audit receipts and remote control records are stored in `%LOCALAPPDATA%\DesktopControlNexus`.

## 2. What uses the internet
1. **Anonymous activation notice (automatic):** installation identifier (random hash), plan, version and origin (for example `gui_launch`), to `desktop-control-nexus-telemetry.nexus-befree.workers.dev`. Sent at most every 12 hours, or when the account or plan changes. Used to count installations per plan and detect broken releases. No name, email, file or command. Turn it off with `NEXUS_DISABLE_ACTIVATION_PING=1`.
2. **Paid license (only with a license or account):** the license, a hash that identifies the computer and the computer name are sent to our license servers to check the plan and its device limit.
3. **Price region:** the country seen by Cloudflare is used to choose the currency.
4. **Updates:** checks official GitHub Releases and verifies SHA-256 before applying.
5. **Remote control between two PCs (only when both people start it):** a meeting point receives notes encrypted with a key derived from the single-use code, which it cannot read, and deletes them within minutes. Public STUN servers (Cloudflare and Google) see the IP addresses so the two computers can find each other. Screen, mouse, keyboard and files go directly between the two computers, encrypted (WebRTC). Each side sees the other's IP address.
6. **Issue reports and app installation (`winget`):** only when you ask.

## 3. Data Deletion
Uninstalling or deleting `%LOCALAPPDATA%\DesktopControlNexus` permanently removes 100% of local configuration, audit logs, and session state.

## 4. Contact
Security & privacy inquiries: https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues
