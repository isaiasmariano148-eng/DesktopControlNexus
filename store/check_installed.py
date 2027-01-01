"""Use the installed MSIX the way an AI client does: start the alias, talk over stdio, and check the Store rules."""
import json
import os
import re
import subprocess
from pathlib import Path

ALIAS = Path(os.environ['LOCALAPPDATA']) / 'Microsoft' / 'WindowsApps' / 'DesktopControlNexus.exe'


def talk(*messages):
    data = ''.join(json.dumps({'jsonrpc': '2.0', **m}) + '\n' for m in messages)
    r = subprocess.run([str(ALIAS), '--mcp'], input=data, capture_output=True, text=True, encoding='utf-8', timeout=90)
    return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]


check = subprocess.run([str(ALIAS), '--self-check'], capture_output=True, text=True, timeout=90)
assert check.returncode == 0 and 'SELF_CHECK_OK' in check.stdout, (check.returncode, check.stdout, check.stderr)
version = json.loads(check.stdout)['version']
source = (Path(__file__).resolve().parent.parent / 'nexus_remote_core.py').read_text(encoding='utf-8')
assert version == re.search(r"^VERSION = '([^']+)'", source, re.M)[1]

replies = talk(
    {'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'store-check', 'version': '1'}}},
    {'method': 'notifications/initialized'},
    {'id': 2, 'method': 'tools/list', 'params': {}},
    {'id': 3, 'method': 'tools/call', 'params': {'name': 'nexus_status', 'arguments': {}}},
)
by_id = {r.get('id'): r for r in replies}
assert len(by_id[2]['result']['tools']) == 17, by_id[2]
status = by_id[3]['result']
assert not status.get('isError'), status

# The Store updates the app. The package must not download or keep an executable of its own.
family = next((Path(os.environ['LOCALAPPDATA']) / 'Packages').glob('NexusIA.DesktopControlNexus_*'))
for base in (family, Path(os.environ['LOCALAPPDATA']) / 'DesktopControlNexus'):
    assert not list(base.rglob('*.exe')), list(base.rglob('*.exe'))
assert not list(family.rglob('staged_updates'))
print('STORE_CHECK_OK', version)
