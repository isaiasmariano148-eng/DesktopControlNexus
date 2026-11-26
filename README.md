<p align="center"><img src="nexus.png" width="128" alt="Nexus IA by BeFree"></p>
<h1 align="center">Desktop Control Nexus</h1>
<p align="center"><strong>Nexus IA by BeFree</strong> · Windows · Free</p>

## Instalação
1. Abra [Releases](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases) e baixe o executável Free quando disponível.
2. Abra o aplicativo, escolha a pasta de projeto e confirme o acesso de leitura.
3. Clique no cliente de IA instalado (Codex, Copilot, Antigravity ou VS Code). Reinicie o cliente se necessário.

A edição local Free 0.2.0 inclui Python no executável e não exige o agente Nexus anterior. O cliente de IA precisa estar instalado. Não é necessário cadastrar cartão para usar a edição local.

## Recursos desta edição
- Consulta de status, pesquisa de nomes e leitura de textos da pasta autorizada.
- Controle local e revogação da autorização; sem servidor público ou execução de terminal.
- Símbolo oficial Nexus na interface.

A edição Free local é somente leitura. Controle remoto completo, gravação, transferência, acesso móvel, assinatura e atualização automática desta edição independente ainda não estão disponíveis. A versão de avaliação não possui assinatura Authenticode. Não é uma sandbox contra processos executados sob a mesma conta Windows. Autorize somente pastas destinadas ao compartilhamento com sua IA.

## Segurança e suporte
Use a opção Revogar acesso para impedir novas operações. Nunca compartilhe pastas de credenciais ou informações sigilosas. Relate problemas em [Issues](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues), sem anexar dados privados.

## Planos previstos
Free local: US$ 0. Pro: US$ 3,99/mês ou US$ 39,90/ano (dois meses de desconto), com teste de 3 dias após ativação comercial. Valores planejados; nenhum checkout habilitado. O plano Free permanece disponível mesmo após cancelamento.

## Desenvolvimento
`desktop_control.py`: edição independente local. `bridge.py` e `launcher.py`: integração legada com agente Nexus. Execute `python -m unittest discover -v` para os testes de código-fonte. O cliente MCP precisa aceitar stdio. Aprovação de marketplace é separada.
