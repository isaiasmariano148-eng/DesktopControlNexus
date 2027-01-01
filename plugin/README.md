# Desktop Control Nexus

Lets Claude work on your Windows PC: read, search and edit files, open documents, run commands, see running programs and read the screen. File access stays inside the folders you allow.

## What you need

- Windows 10 or 11, 64-bit
- Node.js 18 or newer

## How to use it

1. Install the plugin.
2. Open the Desktop Control Nexus panel and choose the folders Claude may use.
3. Ask, for example: "Find the invoices from March in my Documents folder and list the totals."

## What it runs and downloads

The plugin runs `server.js`. If Desktop Control Nexus is not installed, that file downloads one exact version from this project's GitHub releases, checks its SHA-256 and starts it. If it is already installed, the plugin starts the installed copy. The program checks GitHub for updates and verifies their SHA-256 before applying them.

Each release has build provenance that you can check with `gh attestation verify`.

## Price

The free plan has no end date: 15,000 actions a month, for reading, searching and inspecting files. Changing files, running commands and controlling the screen need the 7-day trial or a paid plan.

## Privacy Policy

File contents, screenshots, commands and prompts are not sent to us. The program sends an anonymous activation notice with a random installation identifier, the plan and the version. Read the full [privacy policy](https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/PRIVACY.md).

## Help

[Open an issue on GitHub](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues)
