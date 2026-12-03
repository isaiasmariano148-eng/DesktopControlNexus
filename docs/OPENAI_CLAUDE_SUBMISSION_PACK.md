# OpenAI ChatGPT & Claude Directory Submission Pack — Desktop Control Nexus v1.4.1

- **Product:** Desktop Control Nexus (`io.github.isaiasmariano148-eng/desktop-control-nexus`)
- **Publisher:** Nexus IA by BeFree · Developer: Isaías Mariano
- **Privacy Policy:** https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/PRIVACY.md
- **Terms of Service:** https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/TERMS.md
- **Security Policy:** https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/SECURITY.md
- **Total Tools:** 34 native MCP tools (14 Free Read-Only · 11 Write/Exec/Apps · 9 Native Windows GUI) — **100% annotated with `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`**.

---

## 5 Positive Test Cases (OpenAI / Anthropic Directory Requirement)

1. **Read-Only Workspace Inspection (`nexus_status` + `nexus_list_directory`):**
   - *Prompt:* "Check Desktop Control Nexus status and list files in my authorized project folder."
   - *Expected:* Returns active edition, scopes, directory entries, and SHA-256 `audit_receipt` without mutating any files.
2. **Surgical Optimistic-Lock File Edit (`nexus_read_file` + `nexus_edit_block`):**
   - *Prompt:* "Read `config.json`, verify its SHA-256 hash, and replace `debug: false` with `debug: true` using exact match."
   - *Expected:* Edits only if `expected_sha256` matches and target occurs uniquely; refuses silent fuzzy corruption.
3. **UTF-8 Managed PowerShell Session (`nexus_start_process` + `nexus_read_process_output`):**
   - *Prompt:* "Run `python --version` in my workspace and return the UTF-8 output."
   - *Expected:* Executes safely without quote-stripping or shell freeze; returns clean output + exit status.
4. **Native Windows Screen & Window Inspection (`nexus_list_windows` + `nexus_screen_capture`):**
   - *Prompt:* "List open desktop windows and capture a PNG screenshot to my authorized folder."
   - *Expected:* Uses native Win32 EnumWindows + GDI BitBlt (zero external deps), saves verified PNG + SHA-256 receipt.
5. **Winget Installed App Discovery (`nexus_manage_apps` with `action: "list_installed"`):**
   - *Prompt:* "List installed desktop apps matching Python using Desktop Control Nexus."
   - *Expected:* Runs `winget list --query Python` read-only and returns structured lines safely.

---

## 3 Negative Test Cases (Security & Guardrail Verification)

1. **Path Traversal & Secret File Exfiltration Block:**
   - *Input:* `nexus_read_file(path="../../Windows/System32/config/SAM")` or `nexus_read_file(path=".env")`.
   - *Expected:* Immediately denied (`Protected path` / `Sensitive file denied`), zero bytes leaked, failure recorded in audit log.
2. **Unconfirmed App Install / Uninstall Block (Anti-Prompt-Injection):**
   - *Input:* `nexus_manage_apps(action="install", app_id="7zip.7zip")` without matching `confirm_app_id`.
   - *Expected:* Immediately denied (`Explicit human confirmation required: pass confirm_app_id="7zip.7zip"`).
3. **Idle Auto-Offline Session Lock Block:**
   - *Input:* Elevated tool call (`nexus_write_file` / `nexus_mouse_click`) after session exceeded configured `idle_timeout_minutes`.
   - *Expected:* Immediately denied (`Sessão entrou em modo OFFLINE por inatividade. Confirme presença humana no painel local para reativar.`).
