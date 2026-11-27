<p align="center"><img src="nexus.png" width="128" alt="Nexus IA by BeFree"></p>
<h1 align="center">Desktop Control Nexus</h1>
<p align="center"><strong>Nexus IA by BeFree</strong> · Windows · Free</p>

## Instalação
1. Abra [Releases](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases) e baixe o executável Free da versão publicada.
2. Abra o aplicativo, escolha a pasta de projeto e confirme o acesso de leitura.
3. Clique no cliente de IA instalado (Codex, Copilot, Antigravity ou VS Code). Reinicie o cliente se necessário.

A edição local Free inclui Python no executável e não exige o agente Nexus anterior. O cliente de IA precisa estar instalado. Não é necessário cadastrar cartão para usar a edição local.

## Recursos desta edição
- Consulta de status, pesquisa de nomes e leitura de textos da pasta autorizada.
- Pesquisa literal no conteúdo de arquivos, com linha e trecho (até 100 arquivos e 50 resultados).
- Consulta de tamanho e SHA-256 de arquivos autorizados de até 4 MiB.
- Controle local e revogação da autorização; sem servidor público ou execução de terminal.
- Símbolo oficial Nexus na interface.
- Verificação de novas versões no GitHub oficial, com indicação de prévia e abertura da página apenas mediante confirmação. Sem execução automática de downloads.
- Instalação/atualização manual da cópia baixada e restauração da versão anterior, com confirmação local. Feche os clientes MCP e abra o executável baixado fora da pasta instalada. A cópia é conferida por SHA-256, mas isso não substitui uma assinatura do editor.

A edição Free local é somente leitura. Controle remoto completo, gravação, transferência, acesso móvel, assinatura e atualização automática desta edição independente ainda não estão disponíveis. A versão de avaliação não possui assinatura Authenticode. Não é uma sandbox contra processos executados sob a mesma conta Windows. Autorize somente pastas destinadas ao compartilhamento com sua IA.

## Extensão MCPB e registro público

- [Pacote MCPB para Windows x64](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/download/v0.2.3/DesktopControlNexus-win-x64.mcpb), para instalação manual em clientes compatíveis com extensões binárias locais, como Claude Desktop. Abra o aplicativo Free separado para escolher e autorizar a pasta antes de utilizar as ferramentas.
- [Registro oficial MCP](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.isaiasmariano148-eng/desktop-control-nexus): `io.github.isaiasmariano148-eng/desktop-control-nexus`, consulte a versão atualmente publicada e ativa no registro.
- A publicação no registro não equivale à aprovação em cada marketplace. A extensão ainda não foi homologada dentro do Claude Desktop.

## Segurança e suporte
Use a opção Revogar acesso para impedir novas operações. Nunca compartilhe pastas de credenciais ou informações sigilosas. Relate problemas em [Issues](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues), sem anexar dados privados.

## Planos previstos — preços por mercado

| Mercado | Pro mensal | Pro anual |
|---|---:|---:|
| Brasil (BRL) | R$ 24,90 | R$ 249,00 |
| Estados Unidos (USD) | US$ 9,90 | US$ 99,00 |
| Zona do euro (EUR) | € 8,90 | € 89,00 |

Dois meses de desconto no anual. Free local permanente, sem cartão. Pro: teste de 3 dias com cartão previsto após ativação comercial. Valores ainda não disponíveis para compra; checkout e impostos precisam ser validados. Outros países terão preços locais avaliados separadamente. Não substituir símbolos de moeda mantendo valores nominais. O plano Free permanece disponível mesmo após cancelamento. Consulte [pricing.json](pricing.json).

## Desenvolvimento
`desktop_control.py`: edição independente local. `bridge.py` e `launcher.py`: integração legada com agente Nexus. Execute `python -m unittest discover -v` para os testes de código-fonte. O cliente MCP precisa aceitar stdio. Aprovação de marketplace é separada.
