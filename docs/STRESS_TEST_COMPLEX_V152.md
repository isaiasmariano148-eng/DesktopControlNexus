# Desktop Control Nexus v1.5.2 — Teste Complexo Estendido (121s) + Cadastro Real E2E

**Executado em:** 2026-12-04 (Windows 11 nativo, Google Chrome + `.NET UIAutomationClient` + `Desktop Control Nexus v1.5.2`)  
**Motor testado:** `nexus_remote_core.py` + `nexus_gui_control.py` (`nexus_ui_turbo` com padrões nativos `ValuePattern` / `TogglePattern` / `InvokePattern`)

## 1. Teste de Cadastro Real no Navegador (`nexus_ui_turbo`)
- **Cenário real:** Página web de cadastro multi-campos rodando em servidor HTTP local aberta no **Google Chrome real**, contendo Nome Completo, E-mail Corporativo, Organização, Checkbox de Termos, botão **Concluir Cadastro**, validação negativa (campos vazios) e confirmação com protocolo gerado pelo backend.
- **Descoberta real corrigida durante o teste:** Em sessões em segundo plano/UAC/tela bloqueada, o Win32 `SetCursorPos()` falhava com `SetCursorPos failed`. Atualizamos `nexus_ui_turbo` na `v1.5.2` para usar primeiro os padrões nativos de acessibilidade do Windows (**`ValuePattern.SetValue`**, **`TogglePattern.Toggle`** e **`InvokePattern.Invoke`**) com filtro `OrCondition` para controles interativos — mantendo fallback Win32 apenas para controles customizados.
- **Resultado E2E 100% nativo (`nexus_ui_turbo_native`):**
  - **`nexus_ui_turbo (inspect)`:** `OK` — **26 elementos semânticos detectados**, **26/26 com rótulo/tooltip**, em `1691.3 ms`
  - **Validação negativa (formulário vazio):** `VERIFICADA` (clique em *Concluir Cadastro* disparou o alerta de erro de validação real)
  - **`nexus_ui_turbo (batch_fill + click_element)`:** `OK` — preencheu todos os 3 campos de texto, marcou o checkbox de termos e clicou em *Concluir Cadastro*
  - **Confirmação real de cadastro:** `CONFIRMADO` — **Protocolo `NX-REG-1796427891403`**
  - **Payload recebido pelo backend:** `{"protocol": "NX-REG-1796427891403", "name": "Isaias Mariano Teste", "email": "contato@nexusbefree.is-a.dev", "org": "Nexus IA by BeFree", "terms": true}`

## 2. Teste de Estresse Contínuo Complexo (121,44 segundos)
- **Duração contínua:** `121.44 s` (mais de 2 minutos ininterruptos)
- **Ciclos completos:** `266`
- **Operações reais executadas:** `2.604`
- **Falhas do motor:** `0` *(nota: `nexus_screen_capture` acionou corretamente a proteção `WinError 6` com recibo de auditoria quando o desktop estava bloqueado/inativo, e `nexus_search_content` respeitou corretamente o limite padrão `max_results=50`)*

| Operação Complexa | Amostras | p50 | p95 | Máx |
|---|---:|---:|---:|---:|
| `write_and_sha256_edit` (escrita + leitura + edição cirúrgica SHA-256) | 266 | **94.9 ms** | 233.5 ms | 886.7 ms |
| `regex_search_60_files` (busca Regex em 60 módulos Python) | 266 | **30.4 ms** | 51.3 ms | 466.7 ms |
| `manage_apps_instant` (inventário instantâneo via Registro Windows) | 266 | **16.6 ms** | 26.8 ms | 62.7 ms |
| `powershell_utf8` (execução real PowerShell UTF-8 com acentos) | 89 | **381.1 ms** | 650.1 ms | 856.0 ms |
| `ui_turbo_inspect` (leitura semântica UI Automation + tooltips) | 54 | **583.4 ms** | 850.9 ms | 1253.7 ms |
| `security_guardrails` (bloqueio `.env` + traversal + app sem confirmação + `file://`) | 266 | **15.4 ms** | 23.4 ms | 45.6 ms |
