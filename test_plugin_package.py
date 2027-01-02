"""The plugin folder must pass the directory's blocking rules and start one exact, checked download."""
import json
import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).parent / 'plugin'


class PluginPackage(unittest.TestCase):
    def test_required_files(self):
        manifest = json.loads((PLUGIN / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        self.assertTrue(all(manifest.get(k) for k in ('name', 'version', 'description', 'author', 'license')))
        self.assertTrue((PLUGIN / 'LICENSE').is_file())
        self.assertGreater(len((PLUGIN / 'README.md').read_text(encoding='utf-8').split()), 40)

    def test_server_runs_a_file_of_the_plugin(self):
        server = json.loads((PLUGIN / '.mcp.json').read_text(encoding='utf-8'))['mcpServers']['desktop-control-nexus']
        self.assertEqual(server, {'command': 'node', 'args': ['${CLAUDE_PLUGIN_ROOT}/server.js']})

    def test_download_is_pinned(self):
        code = (PLUGIN / 'server.js').read_text(encoding='utf-8')
        self.assertRegex(code, r"const VERSION = '\d+\.\d+\.\d+'")
        self.assertRegex(code, r"const SHA256 = '[0-9a-f]{64}'")
        self.assertIsNone(re.search(r'releases/latest', code))

    def test_cursor_plugin_has_the_same_version(self):
        root = Path(__file__).parent
        cursor = json.loads((root / '.cursor-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        package = json.loads((root / 'package.json').read_text(encoding='utf-8'))
        self.assertEqual(cursor['version'], package['version'])


if __name__ == '__main__':
    unittest.main()
