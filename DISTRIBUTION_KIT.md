# Kit de Distribuição & Captação — Desktop Control Nexus v1.0.0

**Produto:** Desktop Control Nexus  
**Marca:** Nexus IA by BeFree  
**Desenvolvedor:** Isaías Mariano  
**Repositório oficial:** https://github.com/isaiasmariano148-eng/DesktopControlNexus  
**Registro Oficial MCP:** `io.github.isaiasmariano148-eng/desktop-control-nexus`  
**Logo oficial:** `nexus.png` (SHA-256 `f394fdd2a81dbc7f991f509133427de0f822049faf7b097ebb19a9ce601d7d18`)

---

## 1. Canais de Publicação & Diretórios MCP

| Canal | URL / Ação | Status / Observação |
|---|---|---|
| **GitHub Public Release (`v1.0.0`)** | https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/tag/v1.0.0 | Publicação automatizada via `gh` CLI com `DesktopControlNexus.exe`, `.mcpb` e `SHA256SUMS.txt` |
| **Official MCP Registry** | https://registry.modelcontextprotocol.io (`io.github.isaiasmariano148-eng/desktop-control-nexus`) | Publicação via `mcp-publisher.exe publish` usando `server.json` |
| **Glama MCP Directory** | https://glama.ai/mcp/servers | Indexa automaticamente repositórios GitHub com `server.json` / `mcpb-manifest.json` ou submissão direta da URL do repo |
| **Smithery.ai** | https://smithery.ai/new | Conectar repositório `isaiasmariano148-eng/DesktopControlNexus` |
| **PulseMCP** | https://www.pulsemcp.com/submit | Submeter URL oficial do GitHub + `server.json` |
| **MCP.so** | https://mcp.so/submit | Submeter URL oficial do GitHub |
| **awesome-mcp-servers (GitHub)** | `punkpeye/awesome-mcp-servers` & `wong2/awesome-mcp-servers` | Pull Request listando `Desktop Control Nexus` na categoria Windows / Local Automation |
| **Hacker News (Show HN) / Reddit / Dev.to** | `r/ClaudeAI`, `r/LocalLLaMA`, `r/mcp`, `r/brdev`, Show HN, Product Hunt | Copy pronta abaixo (EN & PT-BR) |

---

## 2. Copy de Lançamento (Inglês — Global / Show HN / Reddit / Directories)

**Title:**
> Show HN: Desktop Control Nexus v1.0 – Zero-telemetry Windows MCP alternative to Desktop Commander (SHA-256 surgical edits, UTF-8 PowerShell, 4x cheaper)

**Body:**
> Hi everyone! I'm Isaías Mariano (Nexus IA by BeFree) and I built **Desktop Control Nexus v1.0** for Windows after hitting the biggest recurring pain points with existing local MCP executors:
>
> - **Zero telemetry (permanently disabled):** 100% local execution, no analytics or phone-home.
> - **No Windows log-bloat freezes:** Rotating bounded JSONL audit trail (5 MiB × 3) with SHA-256 receipts and <0.5s cold start.
> - **Surgical `nexus_edit_block` without silent fuzzy corruption:** Exact match + optional `expected_sha256` optimistic lock + `dry_run` diff preview + automatic backup. If it misses, it returns `closest_match` diagnostics instead of guessing and corrupting code.
> - **Clean Windows process engine:** Direct `argv` (`shell=False`) or UTF-8 PowerShell `-EncodedCommand` (zero quoting/encoding bugs), destructive-command prompt-injection guard, 256 KiB ring buffer, and full process-tree cleanup (`taskkill /T /F`).
> - **Verified SHA-256 auto-updates + `--self-check` auto-rollback** and **sanitized 1-click issue reporting** (`nexus_report_issue`).
>
> **Pricing (built for adoption, not gatekeeping):**
> - **Free Forever:** $0 (no card, 15,000 ops/mo, 14 read/search/document/diagnostic tools).
> - **Pro:** $4.90/mo or $39/yr ($3.25/mo effective — 4x cheaper than Desktop Commander Pro and 6x cheaper than AnyDesk Solo), 100k ops/mo, all 24 tools.
> - **Windows `.exe` + `.mcpb` bundle:** https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/tag/v1.0.0

---

## 3. Copy de Lançamento (Português — Brasil / r/brdev / LinkedIn / Comunidades IA)

**Título:**
> Desktop Control Nexus v1.0 — Alternativa nativa para Windows ao Desktop Commander MCP: zero telemetria, edição cirúrgica SHA-256, atualização automática e R$ 14,90/mês

**Texto:**
> Acabamos de lançar o **Desktop Control Nexus v1.0** (Nexus IA by BeFree · desenvolvido por Isaías Mariano), um servidor MCP nativo para Windows compatível com **Claude Desktop (`.mcpb`), Antigravity, Codex, Copilot e VS Code**.
>
> **Por que criamos:** resolvemos as principais reclamações de quem usa executores MCP no Windows:
> 1. **Zero telemetria** permanente (100% local).
> 2. **Sem travamentos** por logs gigantes (auditoria rotativa limitada + recibo SHA-256 + cold start <0,5s).
> 3. **Edição cirúrgica sem corromper código:** trava otimista `expected_sha256`, preview de diff (`dry_run`), backup automático e lixeira reversível.
> 4. **Terminal Windows sem dor de cabeça:** UTF-8 nativo no PowerShell, guarda contra comandos destrutivos (`rm -rf`, `format`) e limpeza de processos zumbis.
> 5. **Atualizações automáticas verificadas por SHA-256** com notas da versão e rollback automático + relato de erro sanitizado em 1 clique.
>
> **Planos pensados para o Brasil:**
> - **Free Local Permanente:** **R$ 0,00** (sem cartão, 15.000 ops/mês, 14 ferramentas).
> - **Pro:** **R$ 14,90/mês** ou **R$ 119,00/ano** (R$ 9,91/mês!) — 24 ferramentas completas.
> - Download oficial: https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/tag/v1.0.0
