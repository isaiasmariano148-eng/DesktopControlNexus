# Changelog — Desktop Control Nexus

Todas as alterações relevantes do **Desktop Control Nexus** (Nexus IA by BeFree · Desenvolvido por Isaías Mariano) são documentadas aqui e exibidas automaticamente no aplicativo após atualizações.

## [1.6.10] - 2027-01-02

### Security
- Nine tools that edit, overwrite, move, type, click or change the clipboard now carry `destructiveHint: true`, so AI clients that rely on this label can ask before running them. Before, they were labelled as non-destructive.
- A test now compares the labels in the code with the published manifest.

### Changed
- The New Year banner and the last Portuguese lines in the panel are translated.
- The program can now also be packaged for the Microsoft Store.

## [1.6.9] - 2026-12-31

### Fixed
- Every action is much faster on slow disks. Counting the monthly actions forced the disk to flush each time, which took 1 to 2 seconds per action on a hard disk; now it takes a few milliseconds and still counts exactly.
- The panel in English no longer shows Portuguese text. Spanish, French, German and Chinese show English where a translation is missing.
- The "Where you use it" card has its title back. In every language that title was on the class card, and the class mode button had disappeared.

## [1.6.8] - 2026-12-31

### Fixed
- Listing or searching a very large folder no longer blocks the other tools for more than 25 seconds. It stops after about 8 seconds, returns what it found and says that the result is partial.

## [1.6.7] - 2026-12-28

### Fixed
- Changing plans no longer leaves two plans being charged: when the new plan is activated, the previous one stops renewing. Add-ons continue, except the Form Booster on Ultra, which already includes it.
- The payment link is now a button. It was dark blue on a dark background.
- The app does not sell a plan that already renews by itself, and says before the payment what happens to the current plan.

## [1.6.6] - 2026-12-28

### Fixed
- A paid add-on is released about one minute after the payment while My plan is open. Before, the app could take up to 12 hours to look.
- Reading and saving the license at the same instant no longer fails with "Access denied" on Windows.
- The add-on payment page keeps the e-mail of the plan locked, so nobody pays with another e-mail and does not receive it.

## [1.6.5] - 2026-12-27

### Fixed
- The error window "Unhandled exception in script ... [Errno 22] Invalid argument" no longer appears when Claude, Antigravity or another client closes the connection. The program now closes quietly.

## [1.6.4] - 2026-12-27

### Added
- The four add-ons are on sale in Brazil by card: Form Booster, +100k AI actions, +1 PC and +1 team seat.

### Fixed
- The app does not sell an add-on that the account already has at the plan limit, nor the Form Booster to the Ultra plan, which already includes it.

## [1.6.3] - 2026-12-27

### Added
- Each paid add-on can be canceled or resumed in the app, in My plan > Manage plan. It works until the end of the paid period.

### Fixed
- Canceling the plan now also cancels its add-ons. If one cannot be canceled, the app says it is still renewing.

## [1.6.2] - 2026-12-25

### Changed
- The first computer activated with a paid plan is the main one. Another computer needs a 6-digit number shown only on the main one; it changes every minute and works once. Activation now needs internet; after that the plan works offline for 14 days.
- Remote control needs the Pro, Ultra or Business plan on only one of the two computers.
- The plan renews by itself in the app after each payment. No new code to paste.

### Fixed
- Canceling in the app now really cancels the card subscription. The app only says it is canceled after the payment company confirms, and the plan works until the end of the paid period.
- The computer limit holds even when several computers activate at the same time.
- A paid add-on turns on by itself in the plan. Add-ons not yet on sale say so and no longer open the Pro checkout.
- The Claude Desktop extension (`.mcpb`) is published with every release again.

## [1.6.1] - 2026-12-24

### Fixed
- Updating from the app screen now really installs the new version and reopens the app. Before, the app closed, stayed on the old version and recorded the update as applied. **Coming from 1.6.0 or older, download 1.6.1 once from the releases page.**
- If the update cannot be installed, the app says why and stays open.
- A slow PC no longer fails the check of the new version after 30 seconds or leaves that check running.
- Shortcuts are created when the Windows user folder has accents.

## [1.6.0] - 2026-12-23

### Added
- Remote control between two computers: single-use code, acceptance on the controlled PC, full or partial permissions, time limit, permanent notice with an end button, files, clipboard and local record. Encrypted, direct between the two PCs.
- The owner always comes first: their mouse and keyboard pause the visitor, Esc 3 times or the red bar ends access at once, and only the owner can add time.
- Report at the end of each access: programs, startup items, services, tasks, settings and new files that appeared, marked safe, doubtful or to check now.
- The visitor cannot open the app's own folder or change its settings during access.

### Known limits
- Works only with someone at the controlled PC; there is no unattended access. Windows administrator prompts must be answered there.
- Some networks block direct connections; the app says so and access does not start.

### Changed
- Privacy texts now say exactly what is sent. The "zero telemetry" wording was removed.
- The command guard is described as a partial extra protection.

### Fixed
- `Format-Table` and similar are no longer refused as disk formatting; `format C:`, `Format-Volume` and others still are.
- Opening the app several times on a slow PC starts one panel and at most one tab.

### Removed
- LAN search and "chained PC online" status, which did not reflect a real connection.

## [1.5.26] - 2026-12-23

### Fixed
- Several running copies no longer collide on the session state file (WinError 5): short bounded retry, fail closed.
- One writer at a time across copies: a sign-out can no longer be undone by another copy saving activity.
- Activity is written at most every 5 seconds; the idle lock may come up to 5 seconds earlier, never later.

## [1.5.4] - 2026-12-05
### Identidade Prateada, Novos Planos Empresas, Educação Global & Auto-Update Permanente
- **Ícone & Borda Prateada:** Novo `nexus.ico` e cabeçalho com moldura metálica prateada envolvendo o emblema Nexus IA.
- **Login Simplificado (Modelo Desktop Commander):** Removido o banner redundante de ativação; login direto com Google, GitHub ou e-mail em Configurações, iniciando automaticamente no **Free** com **7 dias de Pro (30.000 ações)** e proteção **Auto-Offline** (`30 min / 8h / 12h`).
- **Novos Planos Pessoal & Empresas (Layout Anti-Quebra no Zoom):** Grade fixa em 4 colunas em 1 linha limpa no zoom 100%, moeda automática por região (sem seletor manual de país) e novos planos corporativos **Empresas Free** (30k ações, 20 ferramentas), **Empresas Prime** (`R$ 49,90`), **Empresas Platinum** (`R$ 69,90`) e **Empresas Black** (`R$ 99,90`). Removidos testes duplicados de 7 dias nos planos pagos pessoais.
- **Nexus Education Global (BR, US, ES, FR):** Aba oculta para usuários comuns e desbloqueada automaticamente via e-mail institucional real (Universidades Federais = Empresas Prime Grátis; Professores de escolas públicas = 50% OFF; validação automática anti-fraude).
- **Atualização Automática Segura Permanente & Selos de Segurança:** Removido toggle OFF (sempre ativa e verificada por SHA-256), rollback limitado à última versão anterior verificada e faixa de verificações de segurança no rodapé.
- **Tradução Completa (PT-BR / EN / ES / FR):** Detecção automática de idioma e cobertura completa de banner, planos, checkout, login e tour guiado.

## [1.3.6] - 2026-12-02
### Tradução Dinâmica Completa (6 Idiomas)
- **Zero textos em português sobrando nos outros idiomas:** indicadores dinâmicos (`Auto ON / Auto ACTIVÉ / Auto EIN / 自动更新 开`), alertas de atualização automática, botões de ação (`Choose folder`, `Check now`, `Start Free 7-Day Trial`) e cabeçalhos de todas as abas (`Help`, `Plans`, `Education`, `Support`, `Updates`, `Donate`, `Rate App`) agora acompanham instantaneamente o idioma selecionado em **PT / EN / ES / FR / DE / ZH**.

## [1.3.5] - 2026-12-02
### Polimento Final de Interface & Tradução Completa (6 Idiomas)
- **Zero Duplicação do Botão Apoiar:** mantido exclusivamente **`♥ Apoiar`** no canto superior direito ao lado de **`★ Avaliar`**, removendo as repetições da barra lateral, barra superior e card de Dispositivos.
- **Tradução Completa em 6 Idiomas (PT / EN / ES / FR / DE / ZH):** KPIs (`Edição Ativa`, `Ferramentas MCP`, `Pastas Autorizadas`, `Auto-Update`), seções de Configurações, nomes dos 4 temas, presets de layout, sidebar, cards principais e botões de topo agora traduzem integralmente ao trocar o idioma.

## [1.3.4] - 2026-12-01
### Polimento de UX & Atualização Sutil
- **Menu Lateral & Topo Reorganizados:** removido `Configurações` do topo direito; `♥ Apoiar` e `★ Avaliar` lado a lado no topo; `Suporte & Planos` agora expande/recolhe seu submenu na sidebar (sem redirecionar erroneamente para Planos); `⚙️ Configurações` posicionado logo antes de `♥ Apoiar o Projeto` no final do menu.
- **Transição Sutil de Atualização:** overlay suave (`✨ Atualizando para vX.Y.Z…` → `✓ Atualizado!`) evitando página fora do ar durante a troca silenciosa do executável.

## [1.3.3] - 2026-12-01
### Adicionado e Melhorado
- **Planos 100% Clicáveis + Modal de Checkout, Teste Grátis 7 dias (HMAC-SHA256) e Pagamento:** todos os planos (Free, Pro, Ultra, Empresas) agora possuem botões clicáveis, alternador Mensal/Anual (33% OFF), escolha de Pix/Cartão/Boleto e ativação real de licença de teste de 7 dias.
- **Apoio Financeiro Interativo Separado de Colaboração GitHub + Idiomas (6 línguas):** seletor Pix Único / Apoio Mensal Fixo com botões R$ 10–100 + valor livre, separado da área de colaboração técnica no GitHub, mais seletor de 6 idiomas (PT/EN/ES/FR/DE/ZH).

## [1.3.2] - 2026-12-01
### Correção Crítica
- **Corrigido fechamento imediato ao dar duplo clique no `.exe`:** removido `FreeConsole()` (que invalidava `stdout` no Windows antes de abrir o navegador) e adicionado `os.startfile(url)` como abertura nativa garantida do painel no navegador padrão.

## [1.3.1] - 2026-12-01
### Corrigido e Melhorado
- **Auto-Update 100% Automático Real ao Abrir Online:** com o switch ON (verde), o aplicativo verifica automaticamente novas releases em segundo plano, valida `SHA-256` + `--self-check`, guarda `.previous.exe` (rollback), substitui o executável e **reabre automaticamente já na nova versão** sem exigir download manual.
- **Modo Manual (Switch OFF):** exibe alerta amarelo ⚠️ e botão direto **"⬇ Instalar atualização agora (vX.Y.Z)"** para instalar com 1 clique quando o usuário escolher.

## [1.3.0] - 2026-12-01
### Adicionado e Melhorado
- **Lista Visual "Onde você utiliza (IAs & Clientes MCP)":** ícones dedicados por cliente (Antigravity, Claude Desktop, ChatGPT/Codex, Copilot, VS Code, Cursor/Windsurf) deixando explícito que qualquer cliente MCP usa o mesmo conector local `desktop-control-nexus`.
- **Card "Dispositivos Conectados" + Medidor de Uso Mensal na Sidebar:** exibe o nome real do computador (`Online`), consumo/cota de operações do mês com barra visual e atalho rápido de planos.
- **Central de Ajuda Integrada:** guia organizado sobre visão geral, conexão em cada IA, dispositivos/segurança e conta/planos/programa educacional.
- **Seção "♥ Apoiar o Projeto" (Doações Voluntárias):** opções transparentes de Apoio Único (Pix/Valor Livre), Apoio Mensal Fixo e GitHub Sponsors/Cartão para manter o projeto zero telemetria e gratuito para universidades públicas.

## [1.2.3] - 2026-12-01
### Adicionado e Corrigido
- **Zero Janela Preta de Console no Windows:** em modo aplicativo (duplo clique no `.exe`), a janela preta do CMD é ocultada instantaneamente, mantendo `--mcp` stdio 100% compatível com todas as IAs.
- **Switch Real ON/OFF de Atualização Automática + Plaquinha de Alerta ⚠️:** desligando o switch verde, aparece alerta destacado com versão e data/hora da última atualização; quando ligado, exibe data/hora atualizada e botão direto **"⬇ Instalar atualização agora"** com troca segura do `.exe` e reinício automático.
- **Painel sem Duplicação + Botão Encerrar Painel:** controle unificado no Painel Principal; histórico, atalhos e rollback na aba de Novidades & Atalhos.

## [1.2.2] - 2026-12-01
### Adicionado e Melhorado
- **Atualização em Múltiplas Camadas Redundantes:** Camada 1 via GitHub Releases API + Camada 2 automática via `raw.githubusercontent.com/.../main/server.json` + validação obrigatória `SHA256SUMS.txt` (imune a rate-limit da API).
- **Atalhos Windows Nativos (Menu Iniciar + Área de Trabalho):** criados automaticamente no Menu Iniciar ao instalar (`Desktop Control Nexus.lnk`) + botão de 1 clique na interface para criar na Área de Trabalho e Menu Iniciar.
- **Tour Interativo Guiado (`🧭 Tour`):** passo a passo em 5 etapas explicando proteção de pastas, conexão com IAs (MCP/JSON), Educação/Professor, atualizações em camadas e avaliação `★`.

## [1.2.1] - 2026-12-01
### Adicionado e Melhorado
- **Novos Planos (Free / Pro / Ultra / Empresas)** com 30% OFF estudantil no Ultra e downgrade automático garantido para Free.
- **Programa Nexus Education (Universidades Públicas, IFs & Professores — modelo Canva Education):**
  - Selo **`✓ Estudante Verificado — Plano Pro Grátis`** (180 dias renováveis via e-mail institucional `.edu.br`, `*.uf*.br`, `*.if*.br`, `usp.br`, `unicamp.br`, `unesp.br`, `*.edu`, `*.ac.*`).
  - **Painel do Professor:** selo **`✓ Professor Verificado`**, nomeação de equipe/turma, pasta de salvamento dedicada, convites assinados `HMAC-SHA256` (até 30 alunos/turma), presença **Online / Offline**, mural leve de avisos e proteção anti-abuso / anti-churn.
- **UX de Conexões MCP & Perfil Verificado:** chip no topo com avatar `NX`, **selo verificado ✓ azul** e rótulo claro do plano; botão **Copiar código JSON MCP** e confirmação visual `✓ Conectado` por cliente; mensagens de segurança de pasta em português claro.
- **Avaliação Global (`★ Avaliar`):** modal leve acessível de qualquer tela para nota 1–5 estrelas + pontos positivos e negativos sanitizados.

## [1.1.0] - 2026-12-01
### Adicionado e Melhorado
- **Novo Painel Local Moderno & Fluido (`nexus_ui.py` + `NexusRemoteStudio`):** interface ultra-leve sem dependências externas (<150 ms) substituindo a janela Tkinter básica por padrão (`--tk` mantido como fallback).
- **4 Temas Curados + Botão Rápido Dia/Noite (`☀ / ☾`):**
  - **Fosco Escuro** (`matte-dark` — padrão grafite fosco `#121215`, alto contraste sem cansaço visual)
  - **Dia Claro** (`daylight` — fundo neutro suave `#f4f5f7` com alto contraste WCAG)
  - **Noite Nexus** (`nexus-midnight` — azul-marinho/dourado assinatura Nexus)
  - **Fosco Esmeralda** (`matte-emerald` — grafite esverdeado focado)
- **4 Presets de Layout do Dashboard:** **Bento** (grade 2 colunas), **Estúdio** (sidebar lateral + hero), **Enxuto** (coluna única sem distrações) e **Foco** (barra de comando rápida `⌘` + busca instantânea nas 24 ferramentas).
- **Seleção de pasta segura fora da thread UI** via `--pick-folder` nativo.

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
