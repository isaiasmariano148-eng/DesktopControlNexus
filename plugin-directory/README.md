# Desktop Control Nexus: Windows files

One skill that teaches Claude to work carefully with files on a Windows PC. It uses only the file tools that Claude already has. The plugin has only instructions: no program, no server, no download.

| Skill | What it does |
|---|---|
| `windows-files` | Finds and reads files, shows each change before it is made, keeps a copy, and sends deleted files to the Recycle Bin |

What it covers that is easy to get wrong on Windows: accents in older files, folders moved to OneDrive, files that are only in the cloud, files in use, and replacing or deleting by mistake.

What it does not do: it does not control the screen, the mouse or other programs, and it does not open web pages.

## Use

You need a PC with Windows 10 or 11 and Claude with access to files of that PC, such as Claude Code. Start a new conversation after you add the plugin and ask in your own words. Claude asks for permission in the usual way.

## Examples

- "Find the invoices from March in my Documents folder and list the totals."
- "Show me the last 50 lines of the log in my project folder and explain the error."
- "Change the company name in contract.txt. Show me the difference first."
- "These accents are broken in clients.csv. Fix the file and keep a copy."

## Privacy

The plugin collects nothing and sends nothing. What Claude reads becomes part of your conversation with Claude.

## If something does not work

- Claude says that it has no access to the files: it needs a folder of that PC in the conversation.
- The skill does not start: write "use the windows-files skill".
- Anything else: [open an issue on GitHub](https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues).

Made by Nexus IA by BeFree, who also make a separate Windows app called Desktop Control Nexus. This plugin does not need that app and does not install it or connect to it.
