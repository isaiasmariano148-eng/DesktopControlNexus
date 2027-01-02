"""The plugin for the Claude directory: instructions only, and it works without any program of ours."""
import json
import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).parent / 'plugin-directory'


class PluginDirectory(unittest.TestCase):
    def test_only_instructions(self):
        files = {p.relative_to(PLUGIN).as_posix() for p in PLUGIN.rglob('*') if p.is_file()}
        self.assertEqual(files, {'.claude-plugin/plugin.json', '.claude-plugin/icon.png', 'LICENSE', 'README.md',
                                 'skills/windows-files/SKILL.md'})
        manifest = json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        self.assertFalse({'mcpServers', 'hooks', 'commands', 'agents', 'lspServers'} & set(manifest))

    def test_skill_heading(self):
        text = (PLUGIN / 'skills/windows-files/SKILL.md').read_text(encoding='utf-8')
        head = re.match(r'---\nname: (\S+)\ndescription: (.+)\n---\n', text)
        self.assertEqual(head[1], 'windows-files')
        self.assertLess(len(head[2]), 1024)

    def test_names_no_server_or_installer(self):
        """The directory refused 1.0.0 because its text led to a server that the plugin does not declare."""
        for name in ('README.md', 'skills/windows-files/SKILL.md', '.claude-plugin/plugin.json'):
            text = (PLUGIN / name).read_text(encoding='utf-8')
            self.assertIsNone(re.search(r'nexus_[a-z]|\bMCP\b|\bnpx\b|mcp add|\.exe\b|releases/', text), name)


if __name__ == '__main__':
    unittest.main()
