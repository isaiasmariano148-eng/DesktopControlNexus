import unittest
from bridge import dispatch
class ProtocolTests(unittest.TestCase):
    def request(self,params):
        return dispatch({'jsonrpc':'2.0','id':7,'method':'initialize','params':params},None)
    def test_unsupported_version_is_not_echoed(self):
        self.assertEqual(self.request({'protocolVersion':'2099-01-01'})['result']['protocolVersion'],'2025-11-25')
    def test_supported_legacy_version_is_preserved(self):
        self.assertEqual(self.request({'protocolVersion':'2024-11-05'})['result']['protocolVersion'],'2024-11-05')
    def test_malformed_params_rejected(self):
        self.assertEqual(self.request([])['error']['code'],-32602)
    def test_non_string_version_rejected(self):
        self.assertEqual(self.request({'protocolVersion':[]})['error']['code'],-32602)
    def test_correct_server_version(self):
        self.assertEqual(self.request({'protocolVersion':'2025-11-25'})['result']['serverInfo']['version'],'0.1.4')
