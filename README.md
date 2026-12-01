<p align="center"><img src="nexus.png" width="128" alt="Desktop Control Nexus — Nexus IA by BeFree"></p>
<h1 align="center">Desktop Control Nexus</h1>
<p align="center"><strong>Nexus IA by BeFree</strong> · Desenvolvido por <strong>Isaías Mariano</strong> · Windows · v1.1.0 · Zero Telemetria</p>

<p align="center">
  <em>O conector MCP nativo para Windows com paridade total ao Desktop Commander — 4x mais barato, zero telemetria, edição cirúrgica com trava SHA-256, atualizações automáticas verificadas e estabilidade real no Windows.</em>
</p>

---

## Por que escolher o Desktop Control Nexus?

Comparativo fiel com **Desktop Commander MCP** e soluções tradicionais de controle/execução no Windows (AnyDesk, RustDesk, Splashtop):

| Recurso / Critério | Desktop Commander MCP | AnyDesk / RustDesk | **Desktop Control Nexus v1.0.0** |
|---|---:|---:|---:|
| **Telemetria / Rastreamento** | Sim (GA / uso) | Variável | **Zero telemetria permanente (100% local)** |
| **Estabilidade de logs no Windows** | Relatos de logs >500 MB travando após 1–2h | N/A | **Log JSONL rotativo (5 MiB × 3) + recibos SHA-256** |
| **Cold start MCP no Windows** | Relatos de timeouts 60–120s | N/A | **<0,5 s nativo em Python** |
| **Edição cirúrgica de código** | `edit_block` (fallback *fuzzy* pode corromper) | Não possui | **`nexus_edit_block` exato + trava `expected_sha256` + `dry_run` diff + `closest_match` sem corrupção silenciosa** |
| **Terminal & Processos Windows** | Shell genérico (alertas EDR / bugs de aspas PowerShell) | Terminal manual | **`argv` direto (`shell=False`) + PowerShell UTF-8 `-EncodedCommand` + guarda anti-comandos destrutivos + ring buffer 256 KiB + `taskkill /T /F`** |
| **Proteção de segredos e permissões** | `set_config_value` editável pela IA | Manual | **IA nunca altera permissões (`nexus_get_config` read-only); `.env`, `*.pem`, `*.key`, symlinks e junctions bloqueados; lixeira reversível `.nexus_trash`** |
| **Atualização automática segura** | Manual (`npx`) | Sim | **Automática verificada por SHA-256 + `--self-check` + rollback automático + "O que há de novo"** |
| **Relato de erros integrado** | Manual | Portal externo | **Botão na GUI + ferramenta `nexus_report_issue` com sanitização automática de dados privados direto para triagem automatizada** |
| **Plano Free permanente** | 10.000 ops/mês (cloud) | Uso pessoal restrito | **15.000 ops/mês · R\$ 0 / US\$ 0 · Sem cartão · 14 ferramentas** |
| **Plano Pro (USD / mês)** | US\$ 20,00/mês | US\$ 9,90 – US\$ 37,90/mês | **US\$ 4,90/mês ou US\$ 39,00/ano (US\$ 3,25/mês!)** |
| **Plano Pro (Brasil / BRL)** | ~R\$ 115+/mês (USD + IOF) | ~R\$ 60 – R\$ 220/mês | **R\$ 14,90/mês ou R\$ 119,00/ano (R\$ 9,91/mês!)** |

---

## Ferramentas disponíveis (24 ferramentas MCP)

### Edição Free Local (14 ferramentas — permanente, sem cartão, 15.000 ops/mês)
- **Status, auditoria e suporte:** `nexus_status`, `nexus_get_config`, `nexus_usage_stats`, `nexus_report_issue`, `nexus_list_processes`
- **Arquivos e leitura inteligente:** `nexus_workspace`, `nexus_list_directory` (recursivo + paginação), `nexus_file_info` (SHA-256 + linhas + timestamps), `nexus_read_file` (offset positivo e **tail negativo `-50`** + teto 128 KiB), `nexus_read_text`, `nexus_read_multiple_files` (lote de até 10 arquivos)
- **Busca e documentos:** `nexus_search_files` (glob/substring), `nexus_search_content` (literal/regex + glob + linhas de contexto), `nexus_inspect_document` (JSON, CSV, TSV, TOML, PDF)

### Edições Pro & Business (+10 ferramentas = 24 total)
- **Edição e gravação seguras:** `nexus_write_file` (atômico com `fsync` + `os.replace`, `expected_sha256` e backup), `nexus_edit_block` (cirúrgico com `expected_sha256`, `dry_run`, unified diff e diagnóstico `closest_match`), `nexus_create_directory`, `nexus_move_file`, `nexus_delete_file` (soft-delete reversível em `.nexus_trash/deleted`)
- **Sessões interativas e processos:** `nexus_start_process`, `nexus_read_process_output`, `nexus_interact_with_process`, `nexus_list_sessions`, `nexus_force_terminate`

---

## Instalação rápida (Windows)

1. Baixe a versão mais recente em **[Releases](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases)** (`DesktopControlNexus.exe` ou pacote `DesktopControlNexus-win-x64.mcpb`).
2. Abra o **Desktop Control Nexus**, escolha a pasta do projeto e confirme a autorização local.
3. Clique no seu cliente de IA (**Antigravity**, **Codex**, **Copilot**, **VS Code** ou instale o `.mcpb` no **Claude Desktop**).
4. **Atualizações automáticas** vêm ativadas por padrão com verificação SHA-256, resumo de melhorias e rollback automático.

## Extensão MCPB e Registro Oficial MCP

- **Pacote MCPB (Windows x64):** [DesktopControlNexus-win-x64.mcpb](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/download/v1.1.0/DesktopControlNexus-win-x64.mcpb)
- **Registro Oficial MCP:** [`io.github.isaiasmariano148-eng/desktop-control-nexus`](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.isaiasmariano148-eng/desktop-control-nexus)

---

## Planos e Preços Globais (Penetração & Massa Crítica)

| Plano | Operações/mês | Ferramentas | Brasil (BRL) | Estados Unidos / Global (USD) | Zona do Euro (EUR) |
|---|---:|---:|---:|---:|---:|
| **Free** (permanente, sem cartão) | 15.000 | 14 | **R\$ 0,00** | **US\$ 0,00** | **€ 0,00** |
| **Pro** (teste 7 dias sem cartão) | 100.000 | 24 | **R\$ 14,90/mês** · **R\$ 119,00/ano** *(R\$ 9,91/mês)* | **US\$ 4,90/mês** · **US\$ 39,00/ano** *(US\$ 3,25/mês)* | **€ 4,50/mês** · **€ 36,00/ano** *(€ 3,00/mês)* |
| **Business** (teste 7 dias) | 300.000 | 24 | **R\$ 39,90/mês** · **R\$ 349,00/ano** | **US\$ 14,90/mês** · **US\$ 129,00/ano** | **€ 13,90/mês** · **€ 119,00/ano** |

- **33% de desconto no plano anual.**
- **Downgrade automático garantido para Free** após cancelamento ou fim do período pago (`downgrade_to_free: true`).
- Consulte [pricing.json](pricing.json) e [CHANGELOG.md](CHANGELOG.md).

---

## Suporte, Segurança e Relato de Erros

- Use o botão **"Relatar erro / enviar diagnóstico ao Nexus"** dentro do aplicativo ou a ferramenta MCP `nexus_report_issue`. Todos os caminhos pessoais, e-mails e chaves são removidos automaticamente antes do envio.
- Você também pode abrir diretamente uma [Issue no GitHub](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues/new/choose). Todos os relatos entram automaticamente na fila de triagem e recuperação contínua da equipe **Nexus IA by BeFree**.
- Política completa de segurança em [SECURITY.md](SECURITY.md).

## Desenvolvimento e Testes

```bash
python -m unittest discover -v
python verify_frozen.py
python build_mcpb.py
```

---

<p align="center"><sub>© 2026 Desktop Control Nexus · Nexus IA by BeFree · Desenvolvido por Isaías Mariano</sub></p>
