import unittest
from bridge import dispatch
class Fake:
    def __init__(self,active=True):self.active=active
    def status(self):return {'verified':True,'online':True,'paused':False,'release':'4.7.0','permission':{'active':self.active,'scopes':['read']},'events':[], 'secret':'do-not-leak'}
    def inventory(self,q):return {'files':[{'path':'report.txt','bytes':1}],'scanned':1,'truncated':False}
class Tests(unittest.TestCase):
    def call(self,name,args={},active=True):return dispatch({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}},Fake(active))['result']
    def test_status_filters(self):self.assertNotIn('do-not-leak',str(self.call('nexus_status')))
    def test_denies_inactive(self):self.assertTrue(self.call('nexus_workspace',active=False)['isError'])
    def test_workspace_read(self):self.assertIn('report.txt',str(self.call('nexus_workspace',{'query':'report'})))
    def test_no_shell(self):self.assertTrue(self.call('execute_command',{'command':'whoami'})['isError'])
    def test_rejects_path_argument(self):self.assertTrue(self.call('nexus_workspace',{'path':'../'} )['isError'])
    def test_list(self):self.assertEqual(len(dispatch({'jsonrpc':'2.0','id':1,'method':'tools/list'},Fake())['result']['tools']),2)
if __name__=='__main__':unittest.main()
