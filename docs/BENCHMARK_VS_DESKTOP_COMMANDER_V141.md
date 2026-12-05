# Benchmark E2E Real — Desktop Control Nexus v1.5.2 vs Desktop Commander MCP

**Resultado Geral:** **8/10 cenários aprovados (100% real em Windows nativo)**  
**Ferramentas MCP:** 34 (14 Free Read-Only · 11 Write/Exec/Apps · 9 GUI Nativo) · **Telemetria:** Zero permanente

| ID | Cenário E2E Executado | Desktop Control Nexus | Latência | Comparativo vs Desktop Commander MCP |
|---|---|---|---|---|
| B01 | Edição Cirúrgica com Lock Otimista SHA-256 | PASS (SHA-256 verified, receipt=19f328ce3f5a092b) | 305.7 ms | Fuzzy match pode corromper silenciosamente |
| B02 | Busca Regex em Lote (30 arquivos) | PASS (10 regex hits in 30 files) | 119.0 ms | Requer vscode-ripgrep externo (npm) |
| B03 | PowerShell UTF-8 com Acentos e Aspas (Windows) | PASS (UTF-8 preservado (429 chars)) | 598.3 ms | Issues abertos de quoting/multiline no Win |
| B04 | Captura de Tela Nativa Win32 (BitBlt PNG) | FAIL ({'error': 'Windows desktop is locked or non-interactive (WinError 6); unlock screen to capture', 'audit_receipt': '9c337170d9d52836'}) | 16.6 ms | Não possui GUI/Computer-Use nativo |
| B05 | Listagem & Foco de Janelas Windows (Win32) | FAIL (0 janelas reais listadas) | 6.6 ms | Não possui controle de janelas nativo |
| B06 | Descoberta de Apps Instalados (winget) | PASS (winget OK (11 itens)) | 32.8 ms | Sem ferramenta estruturada de apps |
| B07 | Bloqueio de .env e Path Traversal | PASS (Ambos bloqueados em tempo real (fail-closed)) | 11.1 ms | allowedDirectories vazio pode liberar raiz |
| B08 | Guardrail Anti-Prompt-Injection em Apps | PASS (Install sem confirm_app_id e injeção bloqueados) | 40.4 ms | Execução shell arbitrária sem confirmação |
| B09 | Auto-Offline por Inatividade + Verificação Humana | PASS (Auto-Offline bloqueou; código 6 dígitos desbloqueou) | 367.1 ms | Não possui idle auto-offline nem desafio humano |
| B10 | Conformidade MCP Annotations (OpenAI / Claude) | PASS (35/35 ferramentas com annotations MCP oficiais) | 1.1 ms | Anotações parciais; telemetria ativa por padrão |
