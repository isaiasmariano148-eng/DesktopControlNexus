import json,hashlib,zipfile,pathlib,subprocess,tempfile,os
root=pathlib.Path(__file__).parent
exe=root/'dist'/'DesktopControlNexus.exe'
import desktop_control as d
version=d.VERSION
assert hashlib.sha256(exe.read_bytes()).hexdigest()==(exe.parent/'SHA256SUMS.txt').read_text(encoding='ascii').split()[0]
url='https://github.com/isaiasmariano148-eng/DesktopControlNexus'
name='io.github.isaiasmariano148-eng/desktop-control-nexus'
manifest={'manifest_version':'0.3','name':'desktop-control-nexus','display_name':'Desktop Control Nexus','version':version,'description':'Owner-authorized local file search and read-only tools for Windows.','long_description':'Free local edition. Open the separate desktop application and explicitly authorize a project folder first. No remote screen, shell, write access, background network listener or billing.','author':{'name':'Nexus IA by BeFree'},'repository':{'type':'git','url':url+'.git'},'homepage':url,'documentation':url+'#instalação','support':url+'/issues','icon':'icon.png','server':{'type':'binary','entry_point':'server/DesktopControlNexus.exe','mcp_config':{'command':'${__dirname}/server/DesktopControlNexus.exe','args':['--mcp']}},'tools':[{'name':n,'description':d} for n,d in [('nexus_status','Local authorization status'),('nexus_workspace','List authorized files'),('nexus_read_text','Read authorized text'),('nexus_search_content','Search authorized text'),('nexus_file_info','Get authorized file size and SHA-256')]],'compatibility':{'platforms':['win32']},'keywords':['files','windows','productivity','mcp']}
asset=root/'dist'/'DesktopControlNexus-win-x64.mcpb'
with zipfile.ZipFile(asset,'w',zipfile.ZIP_DEFLATED) as z:
 z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
 z.write(exe,'server/DesktopControlNexus.exe')
 z.write(root/'nexus.png','icon.png')
with tempfile.TemporaryDirectory(dir=root) as td:
 with zipfile.ZipFile(asset) as z:
  assert z.testzip() is None
  assert set(z.namelist())=={'manifest.json','server/DesktopControlNexus.exe','icon.png'}
  z.extractall(td)
 p=pathlib.Path(td)
 req={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}
 r=subprocess.run([str(p/'server'/'DesktopControlNexus.exe'),'--mcp'],input=json.dumps(req)+'\n',text=True,capture_output=True,check=True,timeout=45,env=dict(os.environ,LOCALAPPDATA=str(p/'profile')))
 assert {i['name'] for i in json.loads(r.stdout)['result']['tools']}=={i['name'] for i in manifest['tools']}
sha=hashlib.sha256(asset.read_bytes()).hexdigest()
server={'$schema':'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json','name':name,'title':'Desktop Control Nexus','description':'Windows local MCP: owner-authorized file search and read-only tools.','version':version,'repository':{'url':url,'source':'github'},'packages':[{'registryType':'mcpb','identifier':url+'/releases/download/v'+version+'/'+asset.name,'fileSha256':sha,'transport':{'type':'stdio'}}]}
(root/'server.json').write_text(json.dumps(server,indent=2)+'\n',encoding='utf8')
(root/'mcpb-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
print('MCPB smoke test PASS',sha,asset.stat().st_size,flush=True)
