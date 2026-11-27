"""Desktop Control Nexus Free — local, owner-authorized read-only MCP."""
import json, os, pathlib, re, sys, tempfile, time, shutil, subprocess, uuid, hashlib
from pathlib import Path
VERSION='0.2.3'
TEXT={'.txt','.md','.csv','.json','.xml','.html','.css','.js','.ts','.py','.log','.yaml','.yml'}
class Denied(ValueError):pass
def policy_path():
 base=Path(os.environ.get('LOCALAPPDATA',''))
 if not base.is_absolute():raise Denied('Windows profile unavailable')
 return base/'DesktopControlNexus'/'access.json'
def no_links(path):
 p=Path(path)
 try:
  if any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in (p,*p.parents)):raise Denied('Redirected path refused')
 except OSError as e:raise Denied('Path unavailable') from e
 return p
def validate_root(path):
 p=no_links(Path(path))
 if not p.is_absolute() or not p.is_dir() or p==Path(p.anchor) or p==Path.home():raise Denied('Choose a specific project folder, not an entire disk or profile')
 if any(x.lower() in ('windows','appdata','program files','program files (x86)','programdata','.ssh','.aws','.git') for x in p.parts):raise Denied('Protected folder')
 return p.resolve()
def grant(policy,root):
 p=validate_root(root);policy=no_links(policy);policy.parent.mkdir(parents=True,exist_ok=True)
 payload={'root':str(p),'grant':uuid.uuid4().hex,'granted_at':int(time.time())}
 with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=policy.parent,delete=False) as f:
  json.dump(payload,f);f.flush();os.fsync(f.fileno());tmp=Path(f.name)
 try:os.replace(tmp,policy)
 finally:tmp.unlink(missing_ok=True)
def revoke(policy):
 no_links(policy).unlink(missing_ok=True)
def authorization(policy):
 try:
  p=no_links(policy)
  if p.stat().st_size>8192:raise Denied('Invalid authorization')
  raw=json.loads(p.read_text(encoding='utf8'))
  if type(raw.get('grant')) is not str or not re.fullmatch('[a-f0-9]{32}',raw['grant']):raise Denied('Invalid authorization')
  return validate_root(raw['root']),raw['grant']
 except (OSError,KeyError,ValueError,TypeError) as e:raise Denied('Local owner permission required') from e
def same_grant(policy,root,token):
 if authorization(policy)!=(root,token):raise Denied('Permission changed')
def safe_segment(part):
 return bool(part and part not in ('.','..') and not part.startswith('.') and not part.endswith(('.', ' ')) and not re.search(r'[:<>|?*"\\\x00-\x1f]',part) and not re.search(r'(^|[_. -])(secret|secrets|credential|credentials|password|passwords|token|tokens|privatekey|id_rsa|id_ed25519|apikey|api_key)([_. -]|$)',part,re.I) and not re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:[.].*)?',part,re.I))
def file_path(root,relative):
 if type(relative) is not str or not 1<=len(relative)<=500:raise Denied('Invalid relative path')
 parts=relative.split('/')
 if not all(safe_segment(x) for x in parts):raise Denied('Protected path')
 p=no_links(root.joinpath(*parts))
 if not p.is_file() or not p.resolve().is_relative_to(root) or p.stat().st_nlink!=1:raise Denied('File not available')
 return p
def list_files(policy,query=''):
 if type(query) is not str or len(query)>100:raise Denied('Invalid query')
 root,token=authorization(policy);out=[];scanned=0
 for folder,dirs,files in os.walk(root,followlinks=False):
  dirs[:]=[n for n in dirs if safe_segment(n) and not (Path(folder)/n).is_symlink() and not getattr(Path(folder)/n,'is_junction',lambda:False)()]
  if scanned>=5000 or len(out)>=100:break
  for name in files:
   scanned+=1
   if scanned>5000 or len(out)>=100:break
   p=Path(folder)/name;rel=p.relative_to(root).as_posix()
   if query.casefold() not in rel.casefold():continue
   try:
    p=file_path(root,rel);out.append({'path':rel,'bytes':p.stat().st_size})
   except (Denied,OSError):continue
 same_grant(policy,root,token)
 return {'files':out,'truncated':scanned>=5000 or len(out)>=100}
def read_text(policy,relative):
 root,token=authorization(policy);p=file_path(root,relative)
 if p.suffix.lower() not in TEXT:raise Denied('Unsupported text type')
 with p.open('rb') as f:raw=f.read(65537)
 if len(raw)>65536 or b'\0' in raw:raise Denied('File too large or binary')
 try:s=raw.decode('utf-8-sig')
 except UnicodeError as e:raise Denied('UTF-8 text required') from e
 same_grant(policy,root,token)
 return {'path':relative,'text':s}
def search_content(policy,query):
 if type(query) is not str or not 1<=len(query.strip())<=100:raise Denied('Invalid query')
 root,token=authorization(policy);matches=[];listing=list_files(policy);truncated=listing['truncated'];deadline=time.monotonic()+5
 for item in listing['files']:
  if len(matches)>=50 or time.monotonic()>=deadline:truncated=True;break
  if Path(item['path']).suffix.lower() not in TEXT or item['bytes']>65536:continue
  same_grant(policy,root,token)
  try:data=read_text(policy,item['path'])
  except (Denied,OSError):continue
  for number,line in enumerate(data['text'].splitlines(),1):
   if query.casefold() in line.casefold():
    matches.append({'path':item['path'],'line':number,'text':line[:300]})
    if len(matches)>=50:truncated=True;break
 same_grant(policy,root,token)
 return {'matches':matches,'truncated':truncated}
def file_info(policy,relative):
 root,token=authorization(policy);path=file_path(root,relative)
 with path.open('rb') as f:
  meta=os.fstat(f.fileno())
  if meta.st_nlink!=1 or meta.st_size>4194304:raise Denied('Unsupported file size or link')
  raw=f.read(4194305)
 if len(raw)>4194304:raise Denied('File too large')
 same_grant(policy,root,token)
 return {'path':relative,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
TOOLS=[{'name':'nexus_status','description':'Local Free connector status; no private paths.','inputSchema':{'type':'object','properties':{},'additionalProperties':False}},{'name':'nexus_workspace','description':'List authorized workspace metadata.','inputSchema':{'type':'object','properties':{'query':{'type':'string','maxLength':100}},'additionalProperties':False}},{'name':'nexus_read_text','description':'Read UTF-8 text in the owner-selected workspace, max 64 KiB.','inputSchema':{'type':'object','properties':{'path':{'type':'string','maxLength':500}},'required':['path'],'additionalProperties':False}}]
TOOLS.extend([{'name':'nexus_search_content','description':'Find literal text in authorized project files, bounded to 100 files and 50 matches.','inputSchema':{'type':'object','properties':{'query':{'type':'string','minLength':1,'maxLength':100}},'required':['query'],'additionalProperties':False}},{'name':'nexus_file_info','description':'Return size and SHA-256 of authorized file, up to 4 MiB.','inputSchema':{'type':'object','properties':{'path':{'type':'string','maxLength':500}},'required':['path'],'additionalProperties':False}}])
for t in TOOLS:t['annotations']={'readOnlyHint':True}
def dispatch(req,policy):
 if not isinstance(req,dict) or 'id' not in req:return None
 rid=req['id'];method=req.get('method');params=req.get('params',{})
 def result(x):return {'jsonrpc':'2.0','id':rid,'result':x}
 def err(c,m):return {'jsonrpc':'2.0','id':rid,'error':{'code':c,'message':m}}
 if not isinstance(params,dict):return err(-32602,'Invalid params')
 if method=='initialize':
  v=params.get('protocolVersion','2025-11-25')
  if v not in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25'):v='2025-11-25'
  return result({'protocolVersion':v,'capabilities':{'tools':{}},'serverInfo':{'name':'desktop-control-nexus','version':VERSION}})
 if method=='ping':return result({})
 if method=='tools/list':return result({'tools':TOOLS})
 if method!='tools/call':return err(-32601,'Unknown method')
 def output(x,failed=False):return result({'content':[{'type':'text','text':json.dumps(x,ensure_ascii=False)}],'isError':failed})
 try:
  name=params.get('name');a=params.get('arguments',{})
  if not isinstance(a,dict):raise Denied('Invalid arguments')
  if name=='nexus_status' and not a:
   try:authorization(policy);active=True
   except Denied:active=False
   return output({'version':VERSION,'mode':'local_free','read_authorized':active})
  if name=='nexus_workspace' and set(a)<= {'query'}:return output(list_files(policy,a.get('query','')))
  if name=='nexus_read_text' and set(a)=={'path'}:return output(read_text(policy,a['path']))
  if name=='nexus_search_content' and set(a)=={'query'}:return output(search_content(policy,a['query']))
  if name=='nexus_file_info' and set(a)=={'path'}:return output(file_info(policy,a['path']))
  raise Denied('Unknown tool or arguments')
 except (Denied,OSError,TypeError,ValueError):return output({'error':'Access refused, unavailable or not authorized'},True)
def serve():
 policy=policy_path()
 while True:
  line=sys.stdin.buffer.readline(131073)
  if not line:break
  if len(line)>131072:break
  try:r=dispatch(json.loads(line),policy)
  except Exception:r={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid request'}}
  if r is not None:print(json.dumps(r,ensure_ascii=True),flush=True)
def candidate_digest(path):
 path=no_links(path)
 if not path.is_file() or path.stat().st_nlink!=1:raise Denied('Executable not available')
 with path.open('rb') as f:
  if f.read(2)!=b'MZ':raise Denied('Invalid executable header')
  f.seek(0)
  return hashlib.file_digest(f,'sha256').hexdigest()
def staged_copy(source,target):
 expected=candidate_digest(source)
 with tempfile.NamedTemporaryFile(dir=target.parent,suffix='.tmp',delete=False) as f:
  temp=Path(f.name)
 try:
  shutil.copyfile(source,temp)
  if candidate_digest(temp)!=expected:raise Denied('Copy integrity failure')
  return temp
 except Exception:
  temp.unlink(missing_ok=True);raise
def install_candidate(source,target,confirmed=False):
 source=no_links(source);target=no_links(target)
 digest=candidate_digest(source)
 target.parent.mkdir(parents=True,exist_ok=True)
 if target.exists() and candidate_digest(target)==digest:return None
 if target.exists() and confirmed is not True:raise Denied('Explicit local update confirmation required')
 backup=no_links(target.with_name(target.stem+'.previous.exe'))
 lock=no_links(target.with_suffix('.update.lock'))
 with lock.open('x'):
  pass
 temp=None;old=None;prior=None
 try:
  temp=staged_copy(source,target)
  if target.exists():
   if confirmed is not True:raise Denied('Explicit local update confirmation required')
   old=staged_copy(target,target)
   if backup.exists():prior=staged_copy(backup,target)
   os.replace(old,backup);old=None
   try:os.replace(temp,target);temp=None
   except OSError:
    if prior is not None:os.replace(prior,backup);prior=None
    else:backup.unlink(missing_ok=True)
    raise
   return backup
  os.replace(temp,target);temp=None
  return None
 finally:
  for path in (temp,old,prior):
   if path is not None:path.unlink(missing_ok=True)
  lock.unlink(missing_ok=True)
def restore_previous(target,confirmed=False):
 if confirmed is not True:raise Denied('Explicit local rollback confirmation required')
 target=no_links(target)
 backup=no_links(target.with_name(target.stem+'.previous.exe'))
 if not target.is_file():raise Denied('Current installation unavailable')
 return install_candidate(backup,target,confirmed=True)
def install_exe(confirmed=False):
 if not getattr(sys,'frozen',False):raise Denied('Use the Windows executable')
 target=no_links(policy_path().parent/'DesktopControlNexus.exe')
 src=Path(sys.executable)
 if src.resolve()!=target.resolve():install_candidate(src,target,confirmed=confirmed)
 return str(target)
def register(client):
 exe=install_exe();name='desktop-control-nexus'
 tool=shutil.which(client)
 if not tool:raise Denied('Client not installed or unavailable on PATH')
 if client=='code':
  args=['--add-mcp',json.dumps({'name':name,'type':'stdio','command':exe,'args':['--mcp']})]
 else:args=['mcp','add',name,'--',exe,'--mcp']
 r=subprocess.run([tool,*args],capture_output=True,text=True,timeout=30)
 if r.returncode:raise Denied('Client refused registration')
PUBLIC_REPO='https://github.com/isaiasmariano148-eng/DesktopControlNexus'
RELEASE_API='https://api.github.com/repos/isaiasmariano148-eng/DesktopControlNexus/releases?per_page=20'
def version_tuple(value):
 if type(value) is not str or not re.fullmatch(r'[0-9]{1,5}[.][0-9]{1,5}[.][0-9]{1,5}',value):raise Denied('Invalid version')
 return tuple(int(x) for x in value.split('.'))
def select_release(releases,current):
 current=version_tuple(current);best=None
 if not isinstance(releases,list):raise Denied('Invalid release response')
 for item in releases[:100]:
  if not isinstance(item,dict) or item.get('draft') is not False:continue
  tag=item.get('tag_name','')
  if type(tag) is not str or not tag.startswith('v'):continue
  try:v=version_tuple(tag[1:])
  except Denied:continue
  if v<=current or (best and v<=version_tuple(best['version'])):continue
  page=PUBLIC_REPO+'/releases/tag/'+tag
  if item.get('html_url')!=page:continue
  assets=item.get('assets')
  if not isinstance(assets,list):continue
  for asset in assets[:100]:
   if not isinstance(asset,dict) or asset.get('name')!='DesktopControlNexus.exe' or asset.get('state')!='uploaded':continue
   digest=asset.get('digest','')
   if type(digest) is not str or not re.fullmatch('sha256:[a-f0-9]{64}',digest):continue
   if asset.get('browser_download_url')!=PUBLIC_REPO+'/releases/download/'+tag+'/DesktopControlNexus.exe':continue
   best={'version':tag[1:],'page':page,'sha256':digest[7:],'prerelease':item.get('prerelease') is not False}
   break
 return best
def check_release(current=VERSION):
 import urllib.request
 req=urllib.request.Request(RELEASE_API,headers={'User-Agent':'DesktopControlNexus/'+VERSION,'Accept':'application/vnd.github+json'})
 with urllib.request.urlopen(req,timeout=10) as response:
  if response.geturl()!=RELEASE_API:raise Denied('Unexpected release service redirect')
  raw=response.read(1048577)
 if len(raw)>1048576:raise Denied('Release response too large')
 return select_release(json.loads(raw),current)
def gui():
 import tkinter as tk
 from tkinter import filedialog,messagebox,ttk
 app=tk.Tk();app.title('Desktop Control Nexus | Nexus IA by BeFree');app.geometry('660x660');app.configure(bg='#111b2c')
 frame=ttk.Frame(app,padding=22);frame.pack(fill='both',expand=True)
 asset=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'nexus.png'
 try:
  logo=tk.PhotoImage(file=str(asset));app.iconphoto(True,logo);ttk.Label(frame,image=logo).pack()
 except tk.TclError:pass
 ttk.Label(frame,text='Desktop Control Nexus',font=('Segoe UI',19,'bold')).pack()
 ttk.Label(frame,text='Nexus IA by BeFree · Free local · '+VERSION).pack()
 status=tk.StringVar()
 def refresh():
  try:root,_=authorization(policy_path());status.set('Acesso de leitura autorizado: '+str(root))
  except Denied:status.set('Acesso bloqueado. Escolha uma pasta de projeto.')
 ttk.Label(frame,textvariable=status,wraplength=540).pack(pady=12)
 def allow():
  path=filedialog.askdirectory(title='Escolha apenas a pasta que a IA pode ler')
  if path and messagebox.askyesno('Autorizar leitura','Permitir leitura de arquivos de texto e nomes nesta pasta? Não compartilhe segredos.'):
   try:grant(policy_path(),Path(path));refresh()
   except Exception as e:messagebox.showerror('Acesso recusado',str(e))
 def deny():
  try:revoke(policy_path());refresh()
  except Exception:messagebox.showerror('Erro','Não foi possível revogar.')
 ttk.Button(frame,text='Escolher pasta e autorizar',command=allow).pack(fill='x')
 ttk.Button(frame,text='Revogar acesso',command=deny).pack(fill='x',pady=5)
 ttk.Label(frame,text='Conectar ao cliente de IA instalado').pack(pady=8)
 row=ttk.Frame(frame);row.pack(fill='x')
 def connect(client):
  try:register(client);messagebox.showinfo('Conectado','Registro concluído. Reinicie o cliente se necessário.')
  except Exception as e:messagebox.showerror('Não conectado',str(e))
 for label,client in [('Codex','codex'),('Copilot','copilot'),('Antigravity','agy'),('VS Code','code')]:
  ttk.Button(row,text=label,command=lambda c=client:connect(c)).pack(side='left',expand=True)
 def update_local():
  if not messagebox.askyesno('Instalar ou atualizar','Instalar esta cópia local que você abriu? Feche os clientes de IA que usam a versão anterior. Baixe apenas da página oficial. Esta versão não possui assinatura digital.'):return
  try:install_exe(confirmed=True);messagebox.showinfo('Concluído','Cópia local instalada. A versão anterior, se existente, foi preservada.')
  except Exception as e:messagebox.showerror('Não atualizado',str(e))
 def rollback_local():
  if not messagebox.askyesno('Restaurar','Restaurar a cópia anterior? Feche os clientes de IA que usam o aplicativo.'):return
  try:restore_previous(policy_path().parent/'DesktopControlNexus.exe',confirmed=True);messagebox.showinfo('Concluído','Versão anterior restaurada.')
  except Exception as e:messagebox.showerror('Não restaurado',str(e))
 def check_update():
  import threading,webbrowser
  check_button.state(['disabled'])
  def work():
   try:
    result=check_release();error=None
   except Exception:
    result=None;error='Não foi possível consultar o catálogo oficial.'
   def complete():
    check_button.state(['!disabled'])
    if error:messagebox.showerror('Atualizações',error);return
    if not result:messagebox.showinfo('Atualizações','Nenhuma versão mais recente encontrada.');return
    label=' (prévia)' if result['prerelease'] else ''
    if messagebox.askyesno('Atualização disponível','Versão '+result['version']+label+'. Abrir a página oficial para baixar? Nenhum arquivo será executado automaticamente.'):
     webbrowser.open(result['page'])
   app.after(0,complete)
  threading.Thread(target=work,daemon=True).start()
 check_button=ttk.Button(frame,text='Verificar novas versões',command=check_update)
 check_button.pack(fill='x',pady=(8,2))
 ttk.Button(frame,text='Instalar / atualizar esta cópia' ,command=update_local).pack(fill='x',pady=(8,2))
 ttk.Button(frame,text='Restaurar versão anterior',command=rollback_local).pack(fill='x',pady=2)
 ttk.Label(frame,text='Leitura local apenas. Não permite controle de tela, terminal ou acesso pela nuvem.',wraplength=540).pack(pady=14)
 refresh();app.mainloop()
if __name__=='__main__':
 if sys.argv[1:]==['--mcp']:serve()
 else:gui()
