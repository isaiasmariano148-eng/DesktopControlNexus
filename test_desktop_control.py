import os, pathlib, tempfile, unittest
from unittest.mock import patch
import desktop_control as d
class LocalFree(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=pathlib.Path(self.tmp.name)
  self.workspace=self.base/'workspace';self.workspace.mkdir()
  (self.workspace/'hello.txt').write_text('hello',encoding='utf8')
  self.policy=self.base/'profile'/'access.json'
 def tearDown(self):self.tmp.cleanup()
 def test_default_deny(self):
  with self.assertRaises(d.Denied):d.read_text(self.policy,'hello.txt')
 def test_grant_read_revoke(self):
  d.grant(self.policy,self.workspace)
  self.assertEqual(d.read_text(self.policy,'hello.txt')['text'],'hello')
  self.assertEqual(d.list_files(self.policy)['files'][0]['path'],'hello.txt')
  d.revoke(self.policy)
  with self.assertRaises(d.Denied):d.read_text(self.policy,'hello.txt')
 def test_escape_and_sensitive_denied(self):
  d.grant(self.policy,self.workspace)
  (self.workspace/'.env').write_text('secret')
  for p in ('../outside.txt','C:/Windows/win.ini','.env','hello.txt:secret'):
   with self.assertRaises(d.Denied):d.read_text(self.policy,p)
 def test_no_root_grant(self):
  with self.assertRaises(d.Denied):d.grant(self.policy,pathlib.Path(self.base.anchor))
 def test_mcp_does_not_offer_permission_mutation(self):
  result=d.dispatch({'jsonrpc':'2.0','id':1,'method':'tools/list'},self.policy)
  self.assertEqual({x['name'] for x in result['result']['tools']},{'nexus_status','nexus_workspace','nexus_read_text','nexus_search_content','nexus_file_info'})
 def test_revoked_on_next_call(self):
  d.grant(self.policy,self.workspace)
  d.revoke(self.policy)
  r=d.dispatch({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'nexus_workspace','arguments':{}}},self.policy)
  self.assertTrue(r['result']['isError'])
