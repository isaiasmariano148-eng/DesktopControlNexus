import pathlib,tempfile,unittest,hashlib
from unittest.mock import patch
import desktop_control as d
class UpdateTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
  self.target=self.root/'installed'/'DesktopControlNexus.exe';self.target.parent.mkdir()
  self.source=self.root/'candidate.exe';self.source.write_bytes(b'MZcandidate')
  self.target.write_bytes(b'MZprevious')
 def tearDown(self):self.tmp.cleanup()
 def test_no_implicit_update(self):
  with self.assertRaises(d.Denied):d.install_candidate(self.source,self.target)
  self.assertEqual(self.target.read_bytes(),b'MZprevious')
 def test_update_and_rollback(self):
  old=d.install_candidate(self.source,self.target,confirmed=True)
  self.assertEqual(old.read_bytes(),b'MZprevious')
  self.assertEqual(self.target.read_bytes(),b'MZcandidate')
  d.restore_previous(self.target,confirmed=True)
  self.assertEqual(self.target.read_bytes(),b'MZprevious')
 def test_refuse_bad_candidate(self):
  self.source.write_bytes(b'not executable')
  with self.assertRaises(d.Denied):d.install_candidate(self.source,self.target,confirmed=True)
  self.assertEqual(self.target.read_bytes(),b'MZprevious')
 def test_rollback_requires_confirmation(self):
  d.install_candidate(self.source,self.target,confirmed=True)
  with self.assertRaises(d.Denied):d.restore_previous(self.target)
  self.assertEqual(self.target.read_bytes(),b'MZcandidate')
 def test_first_install(self):
  self.target.unlink()
  self.assertIsNone(d.install_candidate(self.source,self.target))
  self.assertEqual(self.target.read_bytes(),b'MZcandidate')
 def test_failed_replace_preserves_current(self):
  original=d.os.replace
  def fail(src,dst):
   if pathlib.Path(dst)==self.target:raise PermissionError('running')
   return original(src,dst)
  with patch.object(d.os,'replace',side_effect=fail):
   with self.assertRaises(OSError):d.install_candidate(self.source,self.target,confirmed=True)
  self.assertEqual(self.target.read_bytes(),b'MZprevious')
 def test_failed_replace_preserves_earlier_backup(self):
  prior=self.target.with_name(self.target.stem+'.previous.exe')
  prior.write_bytes(b'MZearlier')
  original=d.os.replace
  def fail(src,dst):
   if pathlib.Path(dst)==self.target:raise PermissionError('running')
   return original(src,dst)
  with patch.object(d.os,'replace',side_effect=fail):
   with self.assertRaises(OSError):d.install_candidate(self.source,self.target,confirmed=True)
  self.assertEqual(self.target.read_bytes(),b'MZprevious')
  self.assertEqual(prior.read_bytes(),b'MZearlier')
