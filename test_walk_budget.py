"""Listing and name search must stop at the time budget and say the result is partial."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nexus_remote_core as core


class WalkBudget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        for i in range(5):
            (self.root / f'd{i}').mkdir()
            (self.root / f'd{i}' / 'a.txt').write_text('x', encoding='utf-8')
        self.ctx = SimpleNamespace(is_owner=False)
        patcher = mock.patch.object(core, 'resolve_authorized_path', return_value=(self.root, self.root))
        patcher.start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(patcher.stop)

    def both(self):
        cls = next(c for c in vars(core).values() if isinstance(c, type) and hasattr(c, 'tool_search_files'))
        return cls.tool_search_files(None, self.ctx), cls.tool_list_directory(None, self.ctx)

    def test_complete_when_there_is_time(self):
        files, listing = self.both()
        self.assertEqual(files['total_matches'], 5)
        self.assertFalse(files['truncated'])
        self.assertEqual(listing['total_discovered'], 10)
        self.assertFalse(listing['truncated'])

    def test_partial_when_budget_is_spent(self):
        with mock.patch.object(core, 'WALK_BUDGET_SECONDS', 0.0):
            files, listing = self.both()
        self.assertTrue(files['truncated'])
        self.assertTrue(listing['truncated'])


if __name__ == '__main__':
    unittest.main()
