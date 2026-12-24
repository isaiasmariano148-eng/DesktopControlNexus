# Security Policy — Desktop Control Nexus

**Product:** Desktop Control Nexus (`Nexus IA by BeFree`)
**Maintainer:** Isaías Mariano (`@isaiasmariano148-eng`)

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `1.5.x` (latest) | :white_check_mark: Yes |
| `< 1.5.0` | :x: No (auto-update to latest verified release) |

## Reporting a Vulnerability

Please **do not** disclose security vulnerabilities in public issues.

- **Preferred (Private Security Advisory):** https://github.com/isaiasmariano148-eng/DesktopControlNexus/security/advisories/new
- **Direct Security Contact Email:** `isaiasmariano148@gmail.com` (subject: `[SECURITY] Desktop Control Nexus`)
- **In-App Sanitized Diagnostic:** Use `nexus_report_issue` (category `security`) without attaching private keys, passwords, or `.env` files.

## Vulnerability Disclosure & Response Policy

- **Acknowledgment:** Within **48 hours** of receiving a report.
- **Triage & Assessment:** Within **72 hours** (`P0_SECURITY` priority).
- **Patch & Coordinated Disclosure:** Critical vulnerabilities are patched and published via SHA-256 verified + SLSA Level 3 attested releases within **7 days**, with credit to the reporter upon request.

## Core Security Guarantees
- **Local privacy:** No collection of files, commands, or prompts. An anonymous activation notice is described in PRIVACY.md.
- **Command guard:** an extra, partial protection. It refuses known destructive commands; it is not a sandbox and does not guarantee that every harmful command is stopped. Folder and scope permissions are the main limit.
- **Attended remote control:** single-use code, acceptance on the controlled PC, chosen permissions, time limit, permanent on-screen notice, local record.
- **Explicit Local Authorization:** AI models cannot alter authorized folders, scopes, or quotas (`nexus_get_config` is strictly read-only).
- **Secret Leak Protection:** `.env`, `*.pem`, `*.key`, credentials, symlinks, and junctions are blocked by default.
- **Safe Atomic Edits:** `nexus_edit_block` enforces exact matching + optimistic `expected_sha256` + automatic backup.
- **Verified Auto-Updates:** Official HTTPS releases only, PE `MZ` header check, SHA-256 verification, `--self-check`, and automatic `.previous.exe` rollback.

## Verified Release & Branch Protection Audit (v1.5.10)
- Release `v1.5.10` published with `DesktopControlNexus.exe`, `SHA256SUMS.txt`, and GitHub SLSA Level 3 Build Provenance attestation.
- `main` branch protected with required status checks, CODEOWNERS review, stale review dismissal, and disabled force-push/deletion.
