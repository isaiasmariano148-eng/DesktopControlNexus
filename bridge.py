"""Local stdio MCP bridge. No network listener, execution or permission changes."""
import json, os, pathlib, sys
TOOLS=[{'name':'nexus_status','description':'Read signed Nexus native agent status; no secrets.','inputSchema':{'type':'object','properties':{},'additionalProperties':False},'annotations':{'readOnlyHint':True}}, {'name':'nexus_workspace','description':'List metadata in Nexus authorized workspace, only with active local read consent.','inputSchema':{'type':'object','properties':{'query':{'type':'string','maxLength':100}},'additionalProperties':False},'annotations':{'readOnlyHint':True}}]
def configured_path(key):
    value=os.environ.get(key,'')
    path=pathlib.Path(value)
    if not value or not path.is_absolute() or not path.is_dir():
        raise RuntimeError('Explicit existing absolute Nexus folder required: '+key)
    if any(x.is_symlink() or getattr(x,'is_junction',lambda:False)() for x in (path,*path.parents)):
        raise RuntimeError('Redirected Nexus folder refused')
    return path
class Native:
    def __init__(self):
        self.studio=None
    def connect(self):
        if self.studio is None:
            if os.name!='nt':raise RuntimeError('Requires authorized Windows Nexus installation')
            root=configured_path('NEXUS_STUDIO_ROOT')
            sys.path.insert(0,str(root))
            import studio
            self.studio=studio
        return self.studio
    def status(self):
        s=self.connect(); return s.Controller(s.ROOT,pathlib.Path(os.environ['LOCALAPPDATA'])/'NexusIA'/'RemoteAgent').status()
    def inventory(self,q):
        self.connect()
        from workspace_tools import inventory
        return inventory(configured_path('NEXUS_WORKSPACE_ROOT'),q)
def read_allowed(s):
    p=s.get('permission',{})
    return s.get('verified') is True and s.get('online') is True and s.get('paused') is False and p.get('active') is True and 'read' in p.get('scopes',[])

def dispatch(req,native):
    if not isinstance(req,dict) or 'id' not in req:return None
    rid=req['id']; method=req.get('method'); params=req.get('params',{})
    def result(x):return {'jsonrpc':'2.0','id':rid,'result':x}
    def error(code,msg):return {'jsonrpc':'2.0','id':rid,'error':{'code':code,'message':msg}}
    if not isinstance(params,dict):return error(-32602,'Invalid params')
    if method=='initialize':
        version=params.get('protocolVersion','2024-11-05')
        if not isinstance(version,str):return error(-32602,'Invalid protocol version')
        if version not in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25'):version='2025-11-25'
        return result({'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':'nexus-remote-local','version':'0.1.4'}})
    if method=='ping':return result({})
    if method=='tools/list':return result({'tools':TOOLS})
    if method!='tools/call':return error(-32601,'Method not found')
    def output(data,failed=False):return result({'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False)}],'isError':failed})
    try:
        name=params.get('name'); args=params.get('arguments',{})
        if not isinstance(args,dict):raise ValueError()
        if name=='nexus_status' and not args:
            s=native.status(); p=s.get('permission',{})
            return output({'verified':s.get('verified') is True,'online':s.get('online') is True,'paused':s.get('paused') is True,'release':s.get('release'),'permission':{'active':p.get('active') is True,'scopes':[x for x in p.get('scopes',[]) if x in ('read','write','screen')]}})
        if name=='nexus_workspace' and set(args)<= {'query'}:
            q=args.get('query','');
            if not isinstance(q,str) or len(q)>100:raise ValueError()
            if not read_allowed(native.status()):
                return output({'error':'Local read consent and healthy verified agent required'},True)
            data=native.inventory(q)
            if not read_allowed(native.status()):
                return output({'error':'Local read consent revoked or agent unavailable'},True)
            return output(data)
        return output({'error':'Unsupported tool or arguments'},True)
    except Exception:return output({'error':'Local Nexus unavailable or request refused'},True)
def main():
    native=Native()
    for line in sys.stdin:
        try:r=dispatch(json.loads(line),native)
        except Exception:r={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid request'}}
        if r is not None:print(json.dumps(r,ensure_ascii=True),flush=True)
if __name__=='__main__':main()
