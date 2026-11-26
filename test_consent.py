import unittest
from bridge import dispatch
from test_bridge import Fake

class RevokedDuringInventory(Fake):
    def inventory(self, q):
        self.active = False
        return {'files': [{'path': 'private-fixture.txt'}]}

class ConsentTests(unittest.TestCase):
    def call(self, native):
        return dispatch({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'nexus_workspace','arguments':{}}},native)['result']
    def test_revocation_during_inventory_suppresses_result(self):
        result=self.call(RevokedDuringInventory())
        self.assertTrue(result['isError'])
        self.assertNotIn('private-fixture.txt',str(result))
    def test_valid_consent_still_returns_inventory(self):
        result=self.call(Fake())
        self.assertFalse(result['isError'])
        self.assertIn('report.txt',str(result))
