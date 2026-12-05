# Desktop Control Nexus v1.5.3 — Benchmark Comparativo Real (Warm UIA v2 vs v1.5.2 vs Mercado)

**Executado em:** 2026-12-05 02:25:05 UTC

## 1. Evolução Real de Velocidade (`nexus_ui_turbo` Warm UIA Worker v2)

| Métrica | Computer Use (Visão/Pixels — Mercado 2026) | Windows-MCP (Referência UIA) | Desktop Control Nexus `v1.5.2` (Cold PS) | Desktop Control Nexus `v1.5.3` (Warm UIA v2) | Ganho Real (`v1.5.3` vs `v1.5.2`) |
|---|---:|---:|---:|---:|---:|
| **Leitura semântica de tela (`inspect` p50)** | 4.000 – 8.000 ms | 200 – 500 ms | 583.4 ms | **1.8 ms** *(min 1.5 ms · p95 3.4 ms)* | **324.1× mais rápido** |
| **Cadastro real completo no Chrome (`batch_fill` + termos + envio)** | ~25.000 – 45.000 ms | ~3.000 – 6.000 ms | 19.348 ms | **10395.2 ms** | **1.9× mais rápido** |
| **Economia de tokens vs Screenshot puro** | 0% (baseline) | ~90% | ~90% | **~90%** | Mantida |
| **Funciona com `SetCursorPos` bloqueado (UAC / 2º plano)** | Não | Parcial | Sim (UIA Patterns) | **Sim (Warm UIA Patterns + Fallback Win32)** | 100% nativo |

## 2. Prova E2E de Cadastro Real no Google Chrome (`v1.5.3`)
- **`inspect`:** `130.9 ms` (19 elementos interativos, 19 rótulos/tooltips)
- **Validação negativa (formulário vazio):** `OK`
- **`batch_fill` + checkbox + envio:** `10395.2 ms`
- **Protocolo confirmado pelo backend:** `NX-REG-1796437498376`

## 3. Prova Automatizada das Animações Sazonais (Playwright)
- **Natal (15 a 31 de dezembro):** Gorro no logo = `True`, Neve animada = `True`, Banner = `🎄 ESPECIAL DE NATAL · 7 DIAS GRÁTIS NO PRO`
- **Ano Novo (1º a 10 de janeiro):** Fogos + Banner central = `True`, Texto = `Feliz 2027`, Banner = `🎆 FELIZ 2027 · 7 DIAS GRÁTIS NO PRO`
