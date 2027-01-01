"""The plugin for the Claude directory: instructions only, and every tool it names is real."""
import json
import re
import unittest
from pathlib import Path

from nexus_remote_core import NexusRemoteCore

PLUGIN = Path(__file__).parent / 'plugin-directory'


class PluginDirectory(unittest.TestCase):
    def test_only_instructions(self):
        files = {p.relative_to(PLUGIN).as_posix() for p in PLUGIN.rglob('*') if p.is_file()}
        self.assertEqual(files, {'.claude-plugin/plugin.json', '.claude-plugin/icon.png', 'LICENSE', 'README.md',
                                 'skills/windows-files/SKILL.md', 'skills/windows-screen/SKILL.md'})
        manifest = json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        self.assertFalse({'mcpServers', 'hooks', 'commands', 'agents', 'lspServers'} & set(manifest))

    def test_skills_name_real_tools_and_arguments(self):
        tools = {t['name']: t['inputSchema'].get('properties', {}) for t in NexusRemoteCore(Path('.')).tool_schemas(include_pro=True)}
        arguments = {a for p in tools.values() for a in p}
        words = {'sha256', 'truncated', 'read_authorized', 'write_authorized'}  # fields of the answers
        for skill in PLUGIN.glob('skills/*/SKILL.md'):
            text = skill.read_text(encoding='utf-8')
            head = re.match(r'---\nname: (\S+)\ndescription: (.+)\n---\n', text)
            self.assertEqual(head[1], skill.parent.name)
            self.assertLess(len(head[2]), 1024)
            self.assertLessEqual(set(re.findall(r'nexus_[a-z_]+[a-z]', text)) - {'nexus_trash'}, set(tools))
            self.assertLessEqual(set(re.findall(r'`([a-z0-9_]+)(?::[^`]*)?`', text)) - words - {'nexus_'}, set(tools) | arguments)


if __name__ == '__main__':
    unittest.main()
