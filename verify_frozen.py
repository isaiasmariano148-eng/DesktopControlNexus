import json,os,pathlib,subprocess,tempfile,hashlib
import desktop_control as d
base=pathlib.Path(__file__).parent
exe=base/'dist'/'DesktopControlNexus.exe'
with tempfile.TemporaryDirectory(dir=base) as td:
 root=pathlib.Path(td);workspace=root/'workspace';workspace.mkdir()
 (workspace/'hello.txt').write_text('NEXUS TEST',encoding='utf8')
 profile=root/'profile';policy=profile/'DesktopControlNexus'/'access.json'
 env=dict(os.environ,LOCALAPPDATA=str(profile))
 def call(tool,args):
  req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':tool,'arguments':args}}
  r=subprocess.run([str(exe),'--mcp'],input=json.dumps(req)+'\n',capture_output=True,text=True,env=env,timeout=45,check=True)
  return json.loads(r.stdout)['result']
 def unpack(result):
  assert not result['isError']
  return json.loads(result['content'][0]['text'])
 assert unpack(call('nexus_status',{}))['version']=='0.2.1'
 assert call('nexus_read_text',{'path':'hello.txt'})['isError']
 d.grant(policy,workspace)
 assert unpack(call('nexus_read_text',{'path':'hello.txt'}))['text']=='NEXUS TEST'
 assert unpack(call('nexus_search_content',{'query':'nexus'}))['matches'][0]['line']==1
 assert unpack(call('nexus_file_info',{'path':'hello.txt'}))['sha256']==hashlib.sha256(b'NEXUS TEST').hexdigest()
 d.revoke(policy)
 assert call('nexus_search_content',{'query':'nexus'})['isError']
 print('EXE 0.2.1 status, deny, read, search, SHA256, revoke: PASS')
digest=hashlib.sha256(exe.read_bytes()).hexdigest()
(exe.parent/'SHA256SUMS.txt').write_text(digest+'  DesktopControlNexus.exe\n',encoding='ascii')
print('SHA256',digest,'BYTES',exe.stat().st_size)
