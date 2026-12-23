"""Opt-in loopback Streamable HTTP MCP (legacy lifecycle, JSON responses only)."""
import argparse, hashlib, hmac, json, os, re, secrets, threading, time, ssl, sqlite3
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from server import Store, BoundedHTTPServer, SLUG
from mcp_server import Session, MemoryTools, MAX_LINE, dump, READ_TOOLS, WRITE_TOOL, SEMANTIC_TOOL
from semantic_service import SemanticService

HTTP_VERSIONS=('2025-11-25','2025-06-18','2025-03-26')
MAX_SESSIONS=32
SESSION_IDLE=900
MAX_EXTRA_AGENTS=16
TOKEN_PATTERN=re.compile(r'[A-Za-z0-9_-]{32,256}\Z')
AGENT_PATTERN=re.compile(r'[a-z0-9][a-z0-9_-]{0,63}\Z')

class Sessions:
    def __init__(self,tools,clock=time.monotonic):
        self.tools=tools;self.clock=clock;self.items={};self.lock=threading.Lock()
    def prune(self):
        now=self.clock()
        for key in list(self.items):
            if now-self.items[key][2]>=SESSION_IDLE: del self.items[key]
    def create(self,msg,principal='legacy',tools=None):
        with self.lock:
            self.prune()
            if len(self.items)>=MAX_SESSIONS: return 503,None,None
            session=Session(self.tools if tools is None else tools)
            version=msg.get('params',{}).get('protocolVersion') if isinstance(msg.get('params'),dict) else None
            if version not in HTTP_VERSIONS: return 400,None,None
            reply=session.handle(msg)
            if not reply or 'result' not in reply: return 400,None,reply
            key=secrets.token_urlsafe(32)
            self.items[key]=(session,version,self.clock(),principal)
            return 200,key,reply
    def invalidate(self,principal):
        with self.lock:
            for key in list(self.items):
                if self.items[key][3]==principal: del self.items[key]
    def dispatch(self,key,version,msg=None,delete=False,principal='legacy'):
        with self.lock:
            self.prune()
            if key not in self.items: return 404,None
            session,negotiated,_,owner=self.items[key]
            if owner!=principal: return 404,None
            if version is not None and version!=negotiated: return 400,None
            if delete:
                del self.items[key];return 204,None
            self.items[key]=(session,negotiated,self.clock(),owner)
            if msg is None: return 405,None
            if msg.get('method')=='initialize': return 400,None
            if 'id' not in msg and msg.get('method')=='notifications/initialized' and session.phase!='initializing': return 400,None
            reply=session.handle(msg)
            return (202,None) if reply is None else (200,reply)

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        if isinstance(self.request,ssl.SSLSocket): self.request.do_handshake()
        super().setup();self.connection.settimeout(10)
    def log_message(self,*args): pass
    def respond(self,status,payload=None,session_id=None):
        raw=b'' if payload is None else dump(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Connection','close')
        if raw: self.send_header('Content-Type','application/json')
        if status==401: self.send_header('WWW-Authenticate','Bearer')
        if status==405: self.send_header('Allow','POST, DELETE')
        if session_id: self.send_header('Mcp-Session-Id',session_id)
        self.end_headers();self.close_connection=True
        if raw: self.wfile.write(raw)
    def guard(self):
        if self.path!='/mcp': self.respond(404);return False
        # Native clients only. Reject all browser origins, including null.
        if self.headers.get_all('Origin') or self.headers.get_all('Host')!=[self.headers.get('Host')] or (self.headers.get('Host') or '').lower() not in self.server.allowed_hosts:
            self.respond(403);return False
        values=self.headers.get_all('Authorization',[])
        if len(values)!=1 or not values[0].startswith('Bearer '):
            self.respond(401);return False
        token=values[0][7:]
        if not TOKEN_PATTERN.fullmatch(token):
            self.respond(401);return False
        self.digest=hashlib.sha256(token.encode('ascii')).digest()
        with self.server.auth_lock:
            match=self.authenticate()
        if match is None:
            self.respond(401);return False
        return True
    def authenticate(self):
        # Caller holds auth_lock. Recheck after reading a potentially slow request body.
        match=None
        for expected,principal,tools in self.server.agent_credentials:
            if hmac.compare_digest(self.digest,expected): match=(principal,tools)
        return match
    def execute(self,key,version,msg=None,delete=False):
        # Serialize authorization and tool dispatch with credential revocation.
        # Never hold this lock while reading or writing network data.
        with self.server.auth_lock:
            match=self.authenticate()
            if match is None: return 401,None,None
            principal,tools=match
            if key is None:
                status,created,reply=self.server.sessions.create(msg,principal,tools)
                return status,reply,created
            status,reply=self.server.sessions.dispatch(key,version,msg,delete=delete,principal=principal)
            if self.server.audit is not None and msg is not None and msg.get('method')=='tools/call':
                self.server.audit.record(self.server.agent_admin.label(principal),tools,msg,status,reply)
            return status,reply,None
    def session_headers(self):
        keys=self.headers.get_all('Mcp-Session-Id',[])
        versions=self.headers.get_all('MCP-Protocol-Version',[])
        if len(keys)>1 or len(versions)>1 or (keys and not re.fullmatch(r'[A-Za-z0-9_-]{43}',keys[0])) or (versions and versions[0] not in HTTP_VERSIONS):
            raise ValueError()
        return keys[0] if keys else None,versions[0] if versions else None
    def do_POST(self):
        if not self.guard(): return
        try:
            key,version=self.session_headers()
            accept={x.split(';')[0].strip().lower() for x in self.headers.get('Accept','').split(',')}
            if not {'application/json','text/event-stream'}<=accept:
                return self.respond(406)
            if self.headers.get_content_type()!='application/json': return self.respond(415)
            lengths=self.headers.get_all('Content-Length',[])
            if self.headers.get('Transfer-Encoding') or len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,7}',lengths[0]): raise ValueError()
            n=int(lengths[0])
            if not 0<n<=MAX_LINE: return self.respond(413)
            raw=self.rfile.read(n)
            if len(raw)!=n: raise ValueError()
            msg=json.loads(raw.decode('utf-8'))
            if not isinstance(msg,dict) or msg.get('jsonrpc')!='2.0' or not isinstance(msg.get('method'),str): raise ValueError()
            if 'id' in msg and type(msg['id']) not in (int,str): raise ValueError()
            if not key:
                if msg['method']!='initialize' or 'id' not in msg: return self.respond(400)
                if version is not None and (not isinstance(msg.get('params'),dict) or version!=msg['params'].get('protocolVersion')): return self.respond(400)
            status,reply,created=self.execute(key,version,msg)
            return self.respond(status,reply,created)
        except (ValueError,UnicodeError,RecursionError): return self.respond(400)
        except TimeoutError: return self.respond(408)
    def session_method(self,delete=False):
        if not self.guard(): return
        try: key,version=self.session_headers()
        except ValueError: return self.respond(400)
        if not key: return self.respond(400)
        status,_,_=self.execute(key,version,delete=delete)
        return self.respond(status)
    def do_GET(self): self.session_method()
    def do_DELETE(self): self.session_method(True)

def valid_authority(value):
    if not isinstance(value,str) or len(value)>259: return False
    match=re.fullmatch(r'([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(?::([0-9]{1,5}))?',value)
    return bool(match and '..' not in match[1] and (match[2] is None or 1<=int(match[2])<=65535))

class TLSHTTPServer(BoundedHTTPServer):
    def __init__(self,address,handler,context):
        self.context=context
        super().__init__(address,handler)
    def get_request(self):
        sock,addr=super().get_request()
        try:
            # Handshake occurs in a bounded request worker, not the accept loop.
            return self.context.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),addr
        except BaseException:
            sock.close()
            raise
    def handle_error(self,request,address):
        # TLS disconnects and malformed clients do not expose credentials or stack traces.
        pass

def agent_credentials(store,token,projects,allow_write,extra_agents=(),forbidden_tokens=(),*,semantic_service=None):
    if not isinstance(extra_agents,(list,tuple)) or len(extra_agents)>MAX_EXTRA_AGENTS:
        raise ValueError('Invalid agent configuration')
    credentials=[]; names=set(); digests=set()
    agents=[{'id':'legacy','token':token,'projects':projects,'allow_write':allow_write},*extra_agents]
    for agent in agents:
        if not isinstance(agent,dict) or set(agent)!={'id','token','projects','allow_write'}:
            raise ValueError('Invalid agent configuration')
        name,secret,scope,write=(agent[k] for k in ('id','token','projects','allow_write'))
        if not isinstance(name,str) or not AGENT_PATTERN.fullmatch(name) or name in names:
            raise ValueError('Invalid or duplicate agent ID')
        if not isinstance(secret,str) or not TOKEN_PATTERN.fullmatch(secret) or secret in forbidden_tokens:
            raise ValueError('Invalid or reused agent token')
        if not isinstance(scope,(list,tuple)) or not 1<=len(scope)<=32 or any(not isinstance(p,str) or not SLUG.fullmatch(p) for p in scope) or len(set(scope))!=len(scope) or type(write) is not bool:
            raise ValueError('Explicit project allowlist and boolean write permission required')
        digest=hashlib.sha256(secret.encode('ascii')).digest()
        if digest in digests: raise ValueError('Duplicate agent token')
        names.add(name);digests.add(digest)
        credentials.append((digest,name,MemoryTools(store,scope,write,semantic_service=semantic_service)))
    return tuple(credentials)

def make_http_server(store,port,token,projects,allow_write=False,*,tls=None,authority=None,extra_agents=(),forbidden_tokens=(),semantic_service=None):
    if tls is not None and semantic_service is not None:raise ValueError('Semantic MCP is currently loopback-only')
    credentials=agent_credentials(store,token,projects,allow_write,extra_agents,forbidden_tokens,semantic_service=semantic_service)
    if (tls is None)!=(authority is None): raise ValueError('TLS and explicit authority must be configured together')
    if tls is not None and not valid_authority(authority): raise ValueError('Invalid MCP host authority')
    server=TLSHTTPServer(('0.0.0.0',port),Handler,tls) if tls is not None else BoundedHTTPServer(('127.0.0.1',port),Handler)
    server.auth_lock=threading.RLock()
    server.audit=None
    server.semantic_service=semantic_service
    server.agent_credentials=credentials
    server.allowed_hosts={authority.lower()} if tls is not None else {'127.0.0.1:'+str(server.server_port),'localhost:'+str(server.server_port)}
    server.sessions=Sessions(credentials[0][2])
    return server



class AgentAudit:
    """Bounded, best-effort activity metadata, never arbitrary request content."""
    LIMIT=1000
    MAX_AGE=30*24*60*60
    TOOL_NAMES=frozenset(t['name'] for t in READ_TOOLS+[WRITE_TOOL,SEMANTIC_TOOL])
    def __init__(self,store,clock=time.time):
        self.store=store; self.clock=clock; self.lock=threading.Lock(); self.write_failed=False
        with store.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS mcp_activity (
                id INTEGER PRIMARY KEY, created INTEGER NOT NULL, agent TEXT NOT NULL,
                tool TEXT NOT NULL, project TEXT NOT NULL, outcome TEXT NOT NULL)""")
            self.prune(c,int(self.clock()))
    def prune(self,c,now):
        c.execute('DELETE FROM mcp_activity WHERE created<?',(now-self.MAX_AGE,))
        c.execute('DELETE FROM mcp_activity WHERE id IN (SELECT id FROM mcp_activity ORDER BY id DESC LIMIT -1 OFFSET ?)',(self.LIMIT,))
    def record(self,agent,tools,msg,status,reply):
        params=msg.get('params')
        params=params if isinstance(params,dict) else {}
        name=params.get('name')
        tool=name if isinstance(name,str) and name in self.TOOL_NAMES else 'unknown'
        args=params.get('arguments')
        candidate=args.get('project') if isinstance(args,dict) else None
        project=candidate if isinstance(candidate,str) and candidate in tools.projects else ''
        result=reply.get('result') if isinstance(reply,dict) else None
        outcome='success' if status==200 and isinstance(result,dict) and result.get('isError') is False else ('rejected' if status!=200 else 'error')
        with self.lock:
            try:
                now=int(self.clock())
                with self.store.db() as c:
                    c.execute('INSERT INTO mcp_activity(created,agent,tool,project,outcome) VALUES (?,?,?,?,?)',(now,agent,tool,project,outcome))
                    self.prune(c,now)
            except sqlite3.Error:
                # The tool may already have completed. Do not retry it or mask its result.
                self.write_failed=True
    def recent(self):
        with self.lock:
            with self.store.db() as c:
                self.prune(c,int(self.clock()))
                rows=[dict(r) for r in c.execute('SELECT created,agent,tool,project,outcome FROM mcp_activity ORDER BY id DESC LIMIT 100')]
            return {'rows':rows,'write_failed':self.write_failed}

class AgentRegistry:
    """Admin-only persistent credentials; static HA credentials stay read-only here."""
    LIMIT=16
    def __init__(self,store,server,forbidden_tokens=()):
        self.store=store; self.server=server; self.static=server.agent_credentials
        self.forbidden={hashlib.sha256(t.encode('utf-8')).digest() for t in forbidden_tokens if t}
        self.dynamic={}
        with server.auth_lock:
            with store.db() as c:
                c.execute("""CREATE TABLE IF NOT EXISTS mcp_agents (
                    id TEXT PRIMARY KEY, principal TEXT UNIQUE NOT NULL, digest BLOB UNIQUE NOT NULL,
                    projects TEXT NOT NULL, allow_write INTEGER NOT NULL CHECK(allow_write IN (0,1)))""")
                rows=c.execute('SELECT * FROM mcp_agents LIMIT ?', (self.LIMIT+1,)).fetchall()
                if len(rows)>self.LIMIT: raise ValueError('Too many managed agents')
                names={name for _,name,_ in self.static}
                digests={digest for digest,_,_ in self.static}|self.forbidden
                for row in rows:
                    name,principal,digest,projects,write=tuple(row)
                    scope=json.loads(projects)
                    self.validate(name,scope,write==1)
                    if name in names or not isinstance(principal,str) or not re.fullmatch(r'managed:[a-f0-9]{32}',principal) or not isinstance(digest,bytes) or len(digest)!=32 or digest in digests or write not in (0,1):
                        raise ValueError('Conflicting or invalid managed credential')
                    names.add(name);digests.add(digest)
                    self.dynamic[name]=(digest,principal,MemoryTools(store,scope,write==1,semantic_service=server.semantic_service))
            self.publish()
            server.audit=AgentAudit(store)
            server.agent_admin=self
    def label(self,principal):
        # Called under the authorization lock. IDs are validated configuration metadata.
        for name,(_,owner,_) in self.dynamic.items():
            if owner==principal: return name
        return principal
    def activity(self):
        return self.server.audit.recent()
    @staticmethod
    def validate(name,scope,write):
        if not isinstance(name,str) or not AGENT_PATTERN.fullmatch(name) or name=='legacy':
            raise ValueError('Invalid agent ID')
        if not isinstance(scope,list) or not 1<=len(scope)<=32 or any(not isinstance(p,str) or not SLUG.fullmatch(p) for p in scope) or len(set(scope))!=len(scope) or type(write) is not bool:
            raise ValueError('Explicit project allowlist and boolean write permission required')
    def publish(self):
        self.server.agent_credentials=self.static+tuple(self.dynamic.values())
    @staticmethod
    def metadata(name,tools,source):
        return {'id':name,'projects':sorted(tools.projects),'allow_write':tools.allow_write,'source':source}
    def list(self):
        with self.server.auth_lock:
            return [self.metadata(name,tools,'configuration') for _,name,tools in self.static]+[self.metadata(name,self.dynamic[name][2],'managed') for name in sorted(self.dynamic)]
    def create(self,data):
        if not isinstance(data,dict) or set(data)!={'id','projects','allow_write'}:
            raise ValueError('Invalid agent fields')
        name,scope,write=(data[k] for k in ('id','projects','allow_write'))
        self.validate(name,scope,write)
        with self.server.auth_lock:
            if name in self.dynamic or any(name==x[1] for x in self.static):
                raise ValueError('Agent ID already exists')
            if len(self.dynamic)>=self.LIMIT: raise ValueError('Managed agent limit reached')
            with self.store.db() as c:
                c.execute('BEGIN IMMEDIATE')
                if any(not c.execute('SELECT 1 FROM projects WHERE slug=?',(p,)).fetchone() for p in scope):
                    raise ValueError('Unknown project')
                secret=secrets.token_urlsafe(32)
                digest=hashlib.sha256(secret.encode('ascii')).digest()
                if digest in self.forbidden or any(hmac.compare_digest(digest,x[0]) for x in self.server.agent_credentials):
                    raise ValueError('Token collision; retry')
                principal='managed:'+secrets.token_hex(16)
                tools=MemoryTools(self.store,scope,write,semantic_service=self.server.semantic_service)
                c.execute('INSERT INTO mcp_agents VALUES (?,?,?,?,?)',(name,principal,digest,json.dumps(scope),int(write)))
            self.dynamic[name]=(digest,principal,tools)
            self.publish()
            return dict(self.metadata(name,tools,'managed'),token=secret)
    def revoke(self,name):
        if not isinstance(name,str) or not AGENT_PATTERN.fullmatch(name): raise ValueError('Invalid agent ID')
        with self.server.auth_lock:
            if name not in self.dynamic: return False
            _,principal,_=self.dynamic[name]
            with self.store.db() as c:
                c.execute('DELETE FROM mcp_agents WHERE id=?',(name,))
            del self.dynamic[name]
            self.publish()
            self.server.sessions.invalidate(principal)
            return True

def main():
    parser=argparse.ArgumentParser(description='Loopback-only MCP HTTP; use a trusted SSH tunnel for remote clients')
    parser.add_argument('--data',required=True)
    parser.add_argument('--port',type=int,default=8100)
    parser.add_argument('--project',action='append',required=True)
    parser.add_argument('--allow-write',action='store_true')
    parser.add_argument('--semantic-model-dir',help='Explicit trusted local MiniLM model directory (Linux only)')
    a=parser.parse_args()
    path=Path(a.data)/'memory.sqlite3'
    if not path.is_file(): parser.error('Existing memory.sqlite3 required')
    token=os.getenv('DEVMEMORY_AGENT_TOKEN','')
    if token and token in (os.getenv('DEVMEMORY_TOKEN'),os.getenv('DEVMEMORY_GITHUB_TOKEN')):
        parser.error('Use a distinct agent token')
    service=SemanticService(a.data,a.semantic_model_dir) if a.semantic_model_dir else None
    try: server=make_http_server(Store(path),a.port,token,a.project,a.allow_write,semantic_service=service)
    except ValueError as e: parser.error(str(e))
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=='__main__': main()
