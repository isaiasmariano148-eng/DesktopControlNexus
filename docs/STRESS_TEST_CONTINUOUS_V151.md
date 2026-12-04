# Teste de Estresse Contínuo Real (60s+) — Desktop Control Nexus v1.5.1

- **Duração contínua:** `60.34 s` · **Ciclos completos:** `138` · **Operações totais:** `1178` · **Falhas:** `0`
- **Segurança:** 100% dos bloqueios `.env`, `path traversal`, `install` sem `confirm_app_id` e `Auto-Offline + Verificação Humana 6 dígitos` aprovados em todos os ciclos.

| Workload Real Executado | Amostras | p50 (ms) | p95 (ms) | p99 (ms) | Média (ms) |
|---|---:|---:|---:|---:|---:|
| `write_and_sha256_edit` | 138 | 89.9 | 155.2 | 367.9 | 103.8 |
| `regex_search_40_files` | 138 | 26.3 | 36.0 | 40.3 | 29.8 |
| `powershell_utf8` | 46 | 398.3 | 557.9 | 587.3 | 412.8 |
| `manage_apps_instant` | 138 | 16.8 | 23.9 | 26.5 | 18.0 |
| `ui_turbo_inspect` | 28 | 630.2 | 841.5 | 872.6 | 649.3 |
| `security_guardrails` | 138 | 13.9 | 18.8 | 20.7 | 14.4 |
