import hashlib, json, os, pathlib, subprocess, tempfile, zipfile
import desktop_control as d

root = pathlib.Path(__file__).parent
exe = root / 'dist' / 'DesktopControlNexus.exe'
version = d.VERSION
assert hashlib.sha256(exe.read_bytes()).hexdigest() == (exe.parent / 'SHA256SUMS.txt').read_text(encoding='ascii').split()[0]

url = 'https://github.com/isaiasmariano148-eng/DesktopControlNexus'
name = 'io.github.isaiasmariano148-eng/desktop-control-nexus'
free_tools = [{'name': t['name'], 'description': t['description'][:120]} for t in d.TOOLS]

manifest = {
    'manifest_version': '0.3',
    'name': 'desktop-control-nexus',
    'display_name': 'Desktop Control Nexus',
    'version': version,
    'description': 'Privacy-first Windows MCP with Desktop Commander parity, SHA-256 surgical edits, verified auto-updates, and Free/Pro/Business tiers.',
    'long_description': 'Free local Windows control for AI assistants: files, search, documents, processes, screen reading and remote control between two PCs that the owner accepts. Data stays on your computer. Paid plans add more actions, computers and sessions.',
    'author': {'name': 'Isaías Mariano — Nexus IA by BeFree'},
    'repository': {'type': 'git', 'url': url + '.git'},
    'homepage': url,
    'documentation': url + '#instalação',
    'support': url + '/issues',
    'icon': 'icon.png',
    'server': {
        'type': 'binary',
        'entry_point': 'server/DesktopControlNexus.exe',
        'mcp_config': {
            'command': '${__dirname}/server/DesktopControlNexus.exe',
            'args': ['--mcp'],
        },
    },
    'tools': free_tools,
    'compatibility': {'platforms': ['win32']},
    'keywords': ['files', 'windows', 'productivity', 'mcp', 'privacy-first', 'desktop-control'],
}

asset = root / 'dist' / 'DesktopControlNexus-win-x64.mcpb'
with zipfile.ZipFile(asset, 'w', zipfile.ZIP_DEFLATED) as z:
    z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    z.write(exe, 'server/DesktopControlNexus.exe')
    z.write(root / 'nexus.png', 'icon.png')

with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as td:
    with zipfile.ZipFile(asset) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {'manifest.json', 'server/DesktopControlNexus.exe', 'icon.png'}
        z.extractall(td)
    p = pathlib.Path(td)
    req = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}}
    r = subprocess.run(
        [str(p / 'server' / 'DesktopControlNexus.exe'), '--mcp'],
        input=json.dumps(req) + '\n',
        text=True,
        capture_output=True,
        check=True,
        timeout=45,
        env=dict(os.environ, LOCALAPPDATA=str(p / 'profile'), NEXUS_OWNER_POLICY=''),
    )
    listed = {i['name'] for i in json.loads(r.stdout)['result']['tools']}
    assert listed == {i['name'] for i in manifest['tools']}, (listed, manifest['tools'])

sha = hashlib.sha256(asset.read_bytes()).hexdigest()
server = {
    '$schema': 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json',
    'name': name,
    'title': 'Desktop Control Nexus',
    'description': 'Privacy-first Windows MCP (39 tools): Screen OCR, UIA, Live Remote, Form Booster & SHA-256 edits.',
    'version': version,
    'repository': {'url': url, 'source': 'github'},
    'packages': [
        {
            'registryType': 'mcpb',
            'identifier': url + '/releases/download/v' + version + '/' + asset.name,
            'fileSha256': sha,
            'transport': {'type': 'stdio'},
        },
        {
            'registryType': 'npm',
            'identifier': 'desktop-control-nexus',
            'version': version,
            'transport': {'type': 'stdio'},
        },
    ],
}
(root / 'server.json').write_text(json.dumps(server, indent=2) + '\n', encoding='utf8')
(root / 'mcpb-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf8')
print('MCPB smoke test PASS', version, sha, asset.stat().st_size, flush=True)
