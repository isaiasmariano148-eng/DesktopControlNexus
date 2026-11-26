import pathlib,tempfile,unittest,hashlib
import desktop_control as d
class FileTools(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=pathlib.Path(self.tmp.name)
  self.root=self.base/'workspace';self.root.mkdir();self.policy=self.base/'profile'/'access.json'
  (self.root/'sample.txt').write_text('first\nNexus finds this\nlast',encoding='utf8')
  (self.root/'other.txt').write_text('unrelated',encoding='utf8')
 def tearDown(self):self.tmp.cleanup()
 def test_search_and_line(self):
  d.grant(self.policy,self.root)
  r=d.search_content(self.policy,'nexus')
  self.assertEqual(r['matches'],[{'path':'sample.txt','line':2,'text':'Nexus finds this'}])
 def test_hash(self):
  d.grant(self.policy,self.root)
  r=d.file_info(self.policy,'sample.txt')
  self.assertEqual(r['sha256'],hashlib.sha256((self.root/'sample.txt').read_bytes()).hexdigest())
 def test_revocation(self):
  d.grant(self.policy,self.root);d.revoke(self.policy)
  with self.assertRaises(d.Denied):d.search_content(self.policy,'Nexus')
  with self.assertRaises(d.Denied):d.file_info(self.policy,'sample.txt')
 def test_empty_search_denied(self):
  d.grant(self.policy,self.root)
  with self.assertRaises(d.Denied):d.search_content(self.policy,'')
 def test_sensitive_and_binary_denied(self):
  d.grant(self.policy,self.root)
  (self.root/'.env').write_text('Nexus')
  (self.root/'binary.exe').write_bytes(b'Nexus')
  self.assertEqual(len(d.search_content(self.policy,'Nexus')['matches']),1)
  with self.assertRaises(d.Denied):d.file_info(self.policy,'.env')
 def test_mcp_search_call(self):
  d.grant(self.policy,self.root)
  r=d.dispatch({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'nexus_search_content','arguments':{'query':'Nexus'}}},self.policy)
  self.assertFalse(r['result']['isError'])
