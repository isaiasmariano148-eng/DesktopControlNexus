"""The operation counter must not force a disk flush on each tool call, and must still count exactly."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from nexus_entitlement import QuotaStore


class QuotaSpeed(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = Path(self.dir.name).resolve() / 'q.sqlite3'

    def tearDown(self):
        self.dir.cleanup()

    def test_no_flush_per_operation(self):
        store = QuotaStore(self.db)
        conn = store._connect()
        self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        self.assertEqual(conn.execute('PRAGMA synchronous').fetchone()[0], 1)  # NORMAL
        conn.close()
        store.consume('a', 10)
        if sys.version_info >= (3, 12):
            self.assertTrue(Path(str(self.db) + '-wal').exists(), 'closing must not checkpoint')

    def test_counts_survive_other_processes_and_limit_holds(self):
        QuotaStore(self.db)
        code = "import sys; from pathlib import Path; from nexus_entitlement import QuotaStore as Q; s = Q(Path(sys.argv[1])); [s.consume('a', 100) for _ in range(20)]"
        procs = [subprocess.Popen([sys.executable, '-c', code, str(self.db)], cwd=Path(__file__).parent) for _ in range(3)]
        self.assertEqual([p.wait(120) for p in procs], [0, 0, 0])
        store = QuotaStore(self.db)
        self.assertEqual(store.usage('a', 100)['used'], 60)
        self.assertFalse(store.consume('a', 60)['allowed'])


if __name__ == '__main__':
    unittest.main()
