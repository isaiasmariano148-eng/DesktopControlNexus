# Desktop Control Nexus — Nexus IA by BeFree

Free MCP integration preview for authorized Nexus installations on Windows.

## Available now
- Signed agent health and connection diagnostics (`nexus_status`).
- Authorized workspace metadata inventory (`nexus_workspace`).
- Local owner consent, including verification before and after inventory.
- Standard MCP JSON-RPC over stdio. No public network listener, shell execution or automatic permission changes.

## Requirements
An existing signed Nexus Agent 4.7 installation, its Python environment and the compatible Nexus Studio/workspace modules are required. The agent installer is not included here. This is a connector preview, not a standalone remote desktop application.

Set `NEXUS_STUDIO_ROOT` to the absolute installed Studio directory and `NEXUS_WORKSPACE_ROOT` to the absolute owner-authorized workspace. Configure your local MCP client to run `launcher.py` using Python with these environment variables. The launcher uses the installed agent's Python environment. Do not point these settings at an untrusted directory.

The connector can be configured in stdio-compatible clients such as Codex, Copilot, Antigravity, VS Code and Claude Desktop. Marketplace approval is separate; no endorsement by those companies is claimed.

## Tests
Run `python -m unittest discover -v`. The public preview has passed 18 tests on Windows, including consent revocation and configuration validation.

## Availability
No Nexus subscription is required to evaluate this connector. Full remote control, file transfer, independent agent installation, cloud/mobile access and commercial billing are not included. Do not expose the local server to the internet.

Report issues through this repository. Do not attach credentials or personal information.
