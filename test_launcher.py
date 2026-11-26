import unittest
from pathlib import PureWindowsPath
from launcher import agent_python
class LauncherTests(unittest.TestCase):
    def test_uses_agent_environment(self):
        self.assertEqual(agent_python({'LOCALAPPDATA':'C:/Users/test/AppData/Local'}),PureWindowsPath('C:/Users/test/AppData/Local/NexusIA/RemoteAgent/.venv/Scripts/python.exe'))
    def test_missing_profile_fails_closed(self):
        with self.assertRaises(RuntimeError): agent_python({})
    def test_relative_profile_fails_closed(self):
        with self.assertRaises(RuntimeError): agent_python({'LOCALAPPDATA':'relative'})
