"""The MCP client can go away at any moment. The server must leave quietly: no traceback, no error window, exit code 0."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CODE = (
    "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]);"
    "from nexus_remote_core import NexusRemoteCore; NexusRemoteCore(Path(sys.argv[2])).serve_stdio()"
)
PING = (json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}) + '\n').encode()


class ClosedPipe(unittest.TestCase):
    def start(self, folder, stdout):
        return subprocess.Popen(
            [sys.executable, '-c', CODE, str(HERE), str(Path(folder) / 'access.json')],
            stdin=subprocess.PIPE, stdout=stdout, stderr=subprocess.PIPE, cwd=folder,
        )

    def test_client_closes_its_end_before_the_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            r, w = os.pipe()
            p = self.start(folder, w)
            os.close(w)
            os.close(r)  # the client is gone
            _, err = p.communicate(PING * 3, timeout=60)
            self.assertEqual((p.returncode, err.decode(errors='replace')), (0, ''))

    def test_normal_answers_still_arrive(self):
        with tempfile.TemporaryDirectory() as folder:
            p = self.start(folder, subprocess.PIPE)
            out, err = p.communicate(PING * 3 + b'not json\n', timeout=60)
            lines = [json.loads(x) for x in out.splitlines()]
            self.assertEqual((p.returncode, err, len(lines)), (0, b'', 4))
            self.assertEqual([x['id'] for x in lines], [1, 1, 1, None])


if __name__ == '__main__':
    unittest.main()
