# Desktop Control Nexus

Two skills that teach Claude to work carefully on a Windows PC through the Desktop Control Nexus app. This plugin has only instructions. It contains no program, runs nothing and downloads nothing. You install the app yourself.

| Skill | What it does |
|---|---|
| `windows-files` | Finds and reads files, shows each change before it is made, and avoids replacing or deleting by mistake |
| `windows-screen` | Reads the text of a window and, when you ask, works in a program step by step |

## Setup

You need Windows 10 or 11 (64-bit) and Claude Code or Claude Desktop on the same PC.

1. Download `DesktopControlNexus.exe` from the [releases page](https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/latest). The page also has the SHA-256 of the file.
2. Open it. In the panel, choose the folders that Claude may use and connect your Claude app.
3. Start a new conversation.

The skills do nothing useful without the app. They do not work with files of a phone or of a Mac.

## Examples

- "Find the invoices from March in my Documents folder and list the totals."
- "Show me the last 50 lines of the log in my project folder and explain the error."
- "Change the company name in contract.txt. Show me the difference first."
- "What does the error window on my screen say?"

## Price of the app

The plugin is free. The app has a free plan with no end date: 15,000 actions a month for reading, searching and inspecting. Changing files, running commands and controlling the screen need the 7-day trial or a paid plan.

## Privacy

This plugin collects nothing. The app does not send us file contents, screenshots, commands or prompts. It sends an anonymous notice with a random installation identifier, the plan and the version. What Claude reads through the app becomes part of your conversation with Claude. Read the [privacy policy](https://github.com/isaiasmariano148-eng/DesktopControlNexus/blob/main/PRIVACY.md).

## If something does not work

- Claude does not see the app: open the panel, connect your Claude app again and start a new conversation.
- Claude says that it has no access: choose the folder in the panel.
- Anything else: [open an issue on GitHub](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues).
