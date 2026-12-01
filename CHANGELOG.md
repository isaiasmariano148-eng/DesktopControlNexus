# Changelog — Desktop Control Nexus

Todas as alterações relevantes do **Desktop Control Nexus** (Nexus IA by BeFree · Desenvolvido por Isaías Mariano) são documentadas aqui e exibidas automaticamente no aplicativo após atualizações.

## [1.0.0] - 2026-11-30
### Adicionado
- **Motor Unificado `NexusRemoteCore` (24 ferramentas MCP)**: paridade completa com Desktop Commander MCP e executores locais, corrigindo as principais reclamações de usuários no Windows.
- **Zero Telemetria Permanente** (`telemetry: disabled_permanently`): 100% local e privado.
- **Log de Auditoria JSONL Rotativo (5 MiB × 3 arquivos)** com recibos SHA-256: elimina definitivamente o travamento por crescimento exponencial de logs no Windows.
- **Edição Cirúrgica `nexus_edit_block`**: match exato + trava otimista `expected_sha256` + `dry_run` com unified diff + diagnóstico `closest_match` (nunca corrompe código com fallback *fuzzy* silencioso).
- **Leitura Paginada com Tail Negativo (`offset: -50`)**, leitura em lote (`nexus_read_multiple_files`), busca literal/regex com linhas de contexto e glob (`nexus_search_content`), e inspeção estruturada de JSON/CSV/TSV/TOML/PDF (`nexus_inspect_document`).
- **Engine de Processos Gerenciados (`ProcessManager`)**: suporte a `argv` direto (`shell=False`) e PowerShell UTF-8 via `-EncodedCommand` (zero bugs de acentuação/aspas), guarda anti-comandos destrutivos, ring buffer de 256 KiB e encerramento completo de árvore (`taskkill /T /F`).
- **Atualização Automática Segura (`nexus_updater.py`)**: verificação em segundo plano orientada ao uso, conferência SHA-256 obrigatória, pré-validação `--self-check`, exibição de "O que há de novo" e rollback automático em caso de falha.
- **Canal Direto de Relato de Erros (`nexus_report_issue` + botão na GUI)**: gera diagnóstico sanitizado (remove caminhos pessoais, e-mails e chaves) e encaminha diretamente para a fila automatizada de triagem e recuperação do Nexus.
- **Preços de Penetração Global**: Free permanente (R$ 0 / 15.000 ops/mês / 14 ferramentas), Pro a R$ 14,90/mês ou R$ 119/ano (US$ 4,90/mês · US$ 39/ano — 4x mais barato que Desktop Commander Pro e 6x+ mais barato que AnyDesk Solo) e Business a R$ 39,90/mês (US$ 14,90/mês).

## [0.2.3] - 2026-11-26
- Descoberta verificada de releases, pacote MCPB Windows x64 e registro oficial MCP.
