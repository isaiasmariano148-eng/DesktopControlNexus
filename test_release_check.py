import unittest
import desktop_control as d
class ReleaseCheck(unittest.TestCase):
 def release(self,v='0.2.4'):
  return {'tag_name':'v'+v,'draft':False,'prerelease':True,'html_url':'https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/tag/v'+v,'assets':[{'name':'DesktopControlNexus.exe','state':'uploaded','browser_download_url':'https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/download/v'+v+'/DesktopControlNexus.exe','digest':'sha256:'+'a'*64}]}
 def test_new_release(self):
  self.assertEqual(d.select_release([self.release()], '0.2.3')['version'],'0.2.4')
 def test_no_downgrade(self):
  self.assertIsNone(d.select_release([self.release('0.2.2')],'0.2.3'))
 def test_numeric_order(self):
  self.assertEqual(d.select_release([self.release('0.2.10'),self.release('0.2.9')],'0.2.3')['version'],'0.2.10')
 def test_reject_draft(self):
  r=self.release();r['draft']=True
  self.assertIsNone(d.select_release([r],'0.2.3'))
 def test_reject_external_asset(self):
  r=self.release();r['assets'][0]['browser_download_url']='https://example.org/payload.exe'
  self.assertIsNone(d.select_release([r],'0.2.3'))
 def test_reject_missing_digest(self):
  r=self.release();r['assets'][0].pop('digest')
  self.assertIsNone(d.select_release([r],'0.2.3'))
