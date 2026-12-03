# Benchmark E2E Real — Desktop Control Nexus v1.4.1 vs Desktop Commander MCP

**Resultado Geral:** **8/10 cenários aprovados (100% real em Windows nativo)**  
**Ferramentas MCP:** 34 (14 Free Read-Only · 11 Write/Exec/Apps · 9 GUI Nativo) · **Telemetria:** Zero permanente

| ID | Cenário E2E Executado | Desktop Control Nexus | Latência | Comparativo vs Desktop Commander MCP |
|---|---|---|---|---|
| B01 | Edição Cirúrgica com Lock Otimista SHA-256 | PASS (SHA-256 verified, receipt=140c0b38460843b5) | 604.9 ms | Fuzzy match pode corromper silenciosamente |
| B02 | Busca Regex em Lote (30 arquivos) | PASS (10 regex hits in 30 files) | 404.6 ms | Requer vscode-ripgrep externo (npm) |
| B03 | PowerShell UTF-8 com Acentos e Aspas (Windows) | PASS (UTF-8 preservado (429 chars)) | 464.0 ms | Issues abertos de quoting/multiline no Win |
| B04 | Captura de Tela Nativa Win32 (BitBlt PNG) | FAIL ({'error': 'Windows desktop is locked or non-interactive (WinError 6); unlock screen to capture', 'audit_receipt': '5f040468eae0182b'}) | 7.7 ms | Não possui GUI/Computer-Use nativo |
| B05 | Listagem & Foco de Janelas Windows (Win32) | FAIL (0 janelas reais listadas) | 5.6 ms | Não possui controle de janelas nativo |
| B06 | Descoberta de Apps Instalados (winget) | PASS (winget OK (11 itens)) | 22.4 ms | Sem ferramenta estruturada de apps |
| B07 | Bloqueio de .env e Path Traversal | PASS (Ambos bloqueados em tempo real (fail-closed)) | 3.7 ms | allowedDirectories vazio pode liberar raiz |
| B08 | Guardrail Anti-Prompt-Injection em Apps | PASS (Install sem confirm_app_id e injeção bloqueados) | 22.8 ms | Execução shell arbitrária sem confirmação |
| B09 | Auto-Offline por Inatividade + Verificação Humana | PASS (Auto-Offline bloqueou; código 6 dígitos desbloqueou) | 708.2 ms | Não possui idle auto-offline nem desafio humano |
| B10 | Conformidade MCP Annotations (OpenAI / Claude) | PASS (34/34 ferramentas com annotations MCP oficiais) | 0.4 ms | Anotações parciais; telemetria ativa por padrão |
