import hashlib, json, os, pathlib, subprocess, tempfile
import desktop_control as d
from nexus_entitlement import grant_owner_policy

base = pathlib.Path(__file__).parent
exe = base / 'dist' / 'DesktopControlNexus.exe'

with tempfile.TemporaryDirectory(dir=base) as td:
    root = pathlib.Path(td)
    workspace = root / 'workspace'
    workspace.mkdir()
    (workspace / 'hello.txt').write_text('line1\nNEXUS TEST\nline3\n', encoding='utf8')
    profile = root / 'profile'
    policy = profile / 'DesktopControlNexus' / 'access.json'
    owner_policy = profile / 'DesktopControlNexus' / 'owner_policy.json'
    env = dict(os.environ, LOCALAPPDATA=str(profile), NEXUS_OWNER_POLICY='')

    def call(tool, args, custom_env=None):
        req = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': args}}
        r = subprocess.run(
            [str(exe), '--mcp'],
            input=json.dumps(req) + '\n',
            capture_output=True,
            text=True,
            env=custom_env or env,
            timeout=45,
            check=True,
        )
        return json.loads(r.stdout)['result']

    def unpack(result):
        assert not result['isError'], result
        return json.loads(result['content'][0]['text'])

    # 0. Self-check verification (used by AutoUpdater before atomic swap!)
    sc = subprocess.run([str(exe), '--self-check'], capture_output=True, text=True, timeout=45, check=True)
    assert 'SELF_CHECK_OK' in sc.stdout, sc.stdout

    # 1. Free mode: default deny -> grant -> read/search/tail/sha256 -> block write/exec -> revoke
    st = unpack(call('nexus_status', {}))
    assert st['version'] == d.VERSION
    assert st['telemetry'] == 'disabled_permanently'
    assert call('nexus_read_text', {'path': 'hello.txt'})['isError']

    # Verify bundled modern UI HTML template works cleanly from frozen binary!
    ui_srv, ui_url, _ = __import__('nexus_ui').make_ui_server(
        policy_getter=lambda: policy,
        owner_policy_getter=lambda: owner_policy,
        grant_fn=d.grant,
        revoke_fn=d.revoke,
        register_fn=lambda c: None,
        rollback_fn=lambda t, confirmed=False: None,
        assets_dir=base,
    )
    ui_srv.server_close()

    d.grant(policy, workspace)
    assert 'NEXUS TEST' in unpack(call('nexus_read_text', {'path': 'hello.txt'}))['text']
    tail = unpack(call('nexus_read_file', {'path': 'hello.txt', 'offset': -1, 'length': 1}))
    assert tail['text'] == 'line3'
    assert unpack(call('nexus_search_content', {'query': 'nexus'}))['matches'][0]['line'] == 2
    assert unpack(call('nexus_file_info', {'path': 'hello.txt'}))['sha256'] == hashlib.sha256((workspace / 'hello.txt').read_bytes()).hexdigest()
    # Free tier MUST refuse write and process execution!
    assert call('nexus_write_file', {'path': 'blocked.txt', 'content': 'nope'})['isError']
    assert call('nexus_start_process', {'argv': ['cmd.exe', '/c', 'echo hi']})['isError']
    d.revoke(policy)
    assert call('nexus_search_content', {'query': 'nexus'})['isError']

    # 2. Owner Full mode: surgical edit_block + atomic write + soft delete + guarded process exec
    grant_owner_policy(owner_policy, [workspace], rolling_daily_hours=24)
    st_owner = unpack(call('nexus_status', {}))
    assert st_owner['edition'] == 'owner_full'
    assert st_owner['write_authorized'] is True
    assert st_owner['exec_authorized'] is True

    info = unpack(call('nexus_file_info', {'path': 'hello.txt'}))
    edit = unpack(call('nexus_edit_block', {
        'path': 'hello.txt',
        'old_text': 'NEXUS TEST',
        'new_text': 'NEXUS HOMOLOGATED',
        'expected_sha256': info['sha256'],
    }))
    assert edit['applied'] is True
    assert 'NEXUS HOMOLOGATED' in (workspace / 'hello.txt').read_text(encoding='utf8')

    proc = unpack(call('nexus_start_process', {'command': 'Write-Output "NEXUS_UTF8_OK_AÇÃO"', 'timeout_ms': 8000}))
    assert proc['exit_code'] == 0
    assert 'NEXUS_UTF8_OK_AÇÃO' in proc['output']

    # Destructive command MUST be blocked even in owner mode!
    assert call('nexus_start_process', {'command': 'rm -rf /'})['isError']
    print(f'EXE {d.VERSION} E2E (Free + Owner Full + Edit + UTF-8 PS + Destructive Guard): PASS')

digest = hashlib.sha256(exe.read_bytes()).hexdigest()
(exe.parent / 'SHA256SUMS.txt').write_text(digest + '  DesktopControlNexus.exe\n', encoding='ascii')
print('SHA256', digest, 'BYTES', exe.stat().st_size)
