# Política de Segurança — Desktop Control Nexus

**Produto:** Desktop Control Nexus  
**Marca:** Nexus IA by BeFree  
**Desenvolvedor:** Isaías Mariano  

## Princípios de Segurança
- **Zero Telemetria:** nenhuma coleta passiva de uso, arquivos ou prompts.
- **Permissão Local Explícita:** o modelo de IA nunca pode alterar pastas autorizadas, escopos ou cotas (`nexus_get_config` é estritamente somente leitura).
- **Proteção contra Vazamento de Segredos:** arquivos `.env`, `*.pem`, `*.key`, credenciais, symlinks e junctions são bloqueados por padrão.
- **Edições Seguras:** `nexus_edit_block` exige match exato + trava otimista `expected_sha256` + backup automático (sem corrupção silenciosa por *fuzzy match*).
- **Atualizações Verificadas:** toda atualização automática exige HTTPS no repositório oficial, validação de cabeçalho PE (`MZ`), conferência criptográfica SHA-256, `--self-check` pré-troca e rollback automático para `.previous.exe` em caso de falha.

## Como reportar uma vulnerabilidade
Abra uma issue com a label `security` ou use a ferramenta interna `nexus_report_issue` (categoria `security`) **sem anexar chaves, senhas ou dados privados**. Relatos de segurança recebem prioridade máxima (`P0_SECURITY`) na fila automatizada de triagem e correção.
