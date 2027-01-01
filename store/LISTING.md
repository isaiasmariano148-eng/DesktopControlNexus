# Microsoft Store submission sheet

Copy each block into the field of the same name in Partner Center. Identity values come from **Product identity** after the name is reserved; run the **Microsoft Store package** workflow with them and upload the `.msix` it keeps.

| Field | Value |
|---|---|
| Reserved name | Desktop Control Nexus |
| Category | Developer tools |
| Price | Free (paid plans are bought on the publisher's own checkout page) |
| Privacy policy | https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/PRIVACY.md |
| Website | https://isaiasmariano148-eng.github.io/DesktopControlNexus/ |
| Support | https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues |
| Supports non-Microsoft payments | Yes |
| Device family | Windows desktop, 10 version 1903 or later, x64 |

## Short description (English)
Let your AI assistant work with the folders and windows that you allow on this PC.

## Description (English)
Desktop Control Nexus connects AI apps such as Claude, Cursor and VS Code to your Windows PC through the open MCP standard.

You choose the folders. The AI can then read and search files there. The free plan has 17 tools and 15,000 actions per month. Editing files, running commands and controlling windows need a trial or a paid plan.

File contents, screenshots and commands stay between your PC and the AI app you chose; we do not receive them. A local record shows what was done, and you can take the permission back at any time.

## Descrição (português)
O Desktop Control Nexus liga aplicativos de IA, como Claude, Cursor e VS Code, ao seu computador com Windows, pelo padrão aberto MCP.

Você escolhe as pastas. A IA então lê e pesquisa arquivos nelas. O plano grátis tem 17 ferramentas e 15.000 ações por mês. Editar arquivos, executar comandos e controlar janelas pedem um período de teste ou um plano pago.

O conteúdo dos arquivos, as imagens da tela e os comandos ficam entre o seu computador e o aplicativo de IA que você escolheu; nós não recebemos. Um registro local mostra o que foi feito, e você pode retirar a permissão quando quiser.

## Why the app needs `runFullTrust`
The app is a classic Win32 desktop program. At the user's request it reads and edits files in the folders the user allowed, starts programs, and uses Win32 window, mouse and keyboard functions. These functions are not available inside the UWP sandbox. Access is denied until the user allows a folder, and every action is written to a local record.

## Notes for certification
1. Open the app: a panel opens in the default browser at a `127.0.0.1` address. No account is needed.
2. Choose a folder to allow it.
3. To use it from an AI client, set the command to `%LOCALAPPDATA%\Microsoft\WindowsApps\DesktopControlNexus.exe` with the argument `--mcp`.
4. The Store edition does not update itself or download executables of its own.

## Known differences from the GitHub edition
- Windows keeps new files that the package writes under `AppData` in a private folder of the package. Folders outside `AppData` work as usual.
- Settings are not shared with a GitHub copy already installed on the same PC.
