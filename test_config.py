import os, pathlib, tempfile, unittest
from unittest.mock import patch
from bridge import configured_path
class ConfigTests(unittest.TestCase):
 def test_requires_explicit_absolute_existing_folder(self):
  with patch.dict(os.environ,{'NEXUS_STUDIO_ROOT':'relative'}):
   with self.assertRaises(RuntimeError):configured_path('NEXUS_STUDIO_ROOT')
 def test_absolute_folder(self):
  with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'NEXUS_STUDIO_ROOT':d}):
   self.assertEqual(configured_path('NEXUS_STUDIO_ROOT'),pathlib.Path(d))
