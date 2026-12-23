import json, tempfile, threading, unittest, sys, http.client, hashlib, sqlite3
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store
from mcp_http import make_http_server, Sessions, MAX_SESSIONS, SESSION_IDLE, agent_credentials, AgentRegistry, AgentAudit, Handler
from mcp_server import MemoryTools

TOKEN='agent_test_'+'A'*40
OTHER='agent_test_'+'B'*40
VERSION='2025-11-25'
INIT={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':VERSION,'capabilities':{},'clientInfo':{'name':'fixture','version':'1'}}}
def call(name,args): return {'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':name,'arguments':args}}

class HTTPMCPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'memory.sqlite3')
        for p in ('alpha','beta'): self.store.add_project({'slug':p,'name':p})
        self.server=make_http_server(self.store,0,TOKEN,['alpha'],extra_agents=[{'id':'writer','token':OTHER,'projects':['beta'],'allow_write':True}])
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.stop)
    def stop(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
    def req(self,msg=None,key=None,method='POST',extra=None,auth=True):
        headers={'Accept':'application/json, text/event-stream','Content-Type':'application/json'}
        if auth: headers['Authorization']='Bearer '+TOKEN
        if key: headers.update({'Mcp-Session-Id':key,'MCP-Protocol-Version':VERSION})
        headers.update(extra or {})
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=3)
        try:
            c.request(method,'/mcp',body=json.dumps(msg) if msg is not None else None,headers=headers)
            r=c.getresponse();raw=r.read()
            return r.status,r.getheader('Mcp-Session-Id'),json.loads(raw) if raw else None
        finally:c.close()
    def start(self,extra=None):
        status,key,reply=self.req(INIT,extra=extra)
        self.assertEqual(status,200);self.assertEqual(reply['result']['protocolVersion'],VERSION)
        self.assertEqual(self.req({'jsonrpc':'2.0','method':'notifications/initialized'},key,extra=extra)[0],202)
        return key
    def test_auth_and_origin_host(self):
        self.assertEqual(self.req(INIT,auth=False)[0],401)
        self.assertEqual(self.req(INIT,extra={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.req(INIT,extra={'Host':'evil.example'})[0],403)
        with self.assertRaises(ValueError): make_http_server(self.store,0,TOKEN,[])
        with self.assertRaises(ValueError): make_http_server(self.store,0,'short',['alpha'])
    def test_session_lifecycle_and_scope(self):
        key=self.start()
        status,_,r=self.req(call('list_projects',{}),key)
        self.assertEqual(status,200)
        self.assertEqual([x['slug'] for x in json.loads(r['result']['content'][0]['text'])['rows']],['alpha'])
        self.assertTrue(self.req(call('get_context',{'project':'beta'}),key)[2]['result']['isError'])
        self.assertTrue(self.req(call('add_memory',{'project':'alpha'}),key)[2]['result']['isError'])
        self.assertEqual(self.req(call('list_projects',{}),key,auth=False)[0],401)
        self.assertEqual(self.req(call('list_projects',{}),key,extra={'MCP-Protocol-Version':'2025-06-18'})[0],400)
        self.assertEqual(self.req(key=key,method='GET')[0],405)
        self.assertEqual(self.req(key=key,method='DELETE')[0],204)
        self.assertEqual(self.req(call('list_projects',{}),key)[0],404)
    def test_independent_credentials_and_session_binding(self):
        extra={'Authorization':'Bearer '+OTHER}
        a=self.start(); b=self.start(extra)
        read={'jsonrpc':'2.0','id':3,'method':'tools/list'}
        names=lambda r:{x['name'] for x in r[2]['result']['tools']}
        self.assertNotIn('add_memory',names(self.req(read,a)))
        self.assertIn('add_memory',names(self.req(read,b,extra=extra)))
        rows=lambda r:json.loads(r[2]['result']['content'][0]['text'])['rows']
        self.assertEqual([x['slug'] for x in rows(self.req(call('list_projects',{}),b,extra=extra))],['beta'])
        self.assertTrue(self.req(call('get_context',{'project':'alpha'}),b,extra=extra)[2]['result']['isError'])
        args={'project':'beta','kind':'decision','title':'Scoped','body':'Fixture'}
        self.assertTrue(self.req(call('add_memory',args),a)[2]['result']['isError'])
        self.assertTrue(self.req(call('add_memory',dict(args,project='alpha')),b,extra=extra)[2]['result']['isError'])
        self.assertFalse(self.req(call('add_memory',args),b,extra=extra)[2]['result']['isError'])
        self.assertEqual(self.store.entries('beta')[0]['status'],'reported')
        self.assertEqual(self.store.entries('alpha'),[])
        for method,msg in [('POST',read),('GET',None),('DELETE',None)]:
            self.assertEqual(self.req(msg,a,method=method,extra=extra)[0],404)
            self.assertEqual(self.req(msg,b,method=method)[0],404)
        self.assertEqual(self.req(read,a)[0],200)
        self.assertEqual(self.req(read,b,extra=extra)[0],200)
        self.assertEqual(self.req(INIT,extra={'Authorization':'Bearer '+'Z'*40})[0],401)
    def test_managed_agent_create_revoke_and_persistence(self):
        admin=AgentRegistry(self.store,self.server)
        result=admin.create({'id':'dynamic','projects':['beta'],'allow_write':True})
        secret=result['token']; extra={'Authorization':'Bearer '+secret}
        self.assertNotIn(secret,json.dumps(admin.list()))
        self.assertNotIn(secret,json.dumps(self.store.backup()))
        with self.store.db() as c:
            row=dict(c.execute('SELECT * FROM mcp_agents').fetchone())
            self.assertNotIn(secret,str(row))
            self.assertEqual(len(row['digest']),32)
        key=self.start(extra)
        self.assertFalse(self.req(call('get_context',{'project':'beta'}),key,extra=extra)[2]['result']['isError'])
        self.assertTrue(self.req(call('get_context',{'project':'alpha'}),key,extra=extra)[2]['result']['isError'])
        # Simulate fresh listener configuration over the existing SQLite file.
        fresh=make_http_server(self.store,0,TOKEN,['alpha'])
        try:
            reloaded=AgentRegistry(self.store,fresh)
            self.assertEqual(reloaded.list()[-1],{k:v for k,v in result.items() if k!='token'})
            self.assertEqual(fresh.agent_credentials[-1][0],row['digest'])
        finally: fresh.server_close()
        with self.assertRaises(ValueError): admin.create({'id':'dynamic','projects':['alpha'],'allow_write':False})
        with self.assertRaises(ValueError): admin.create({'id':'missing','projects':['unknown'],'allow_write':False})
        self.assertFalse(admin.revoke('legacy'))
        self.assertTrue(admin.revoke('dynamic'))
        self.assertEqual(self.req(INIT,extra=extra)[0],401)
        self.assertEqual(self.req(call('list_projects',{}),key,extra=extra)[0],401)
        self.assertNotIn(key,self.server.sessions.items)
        replacement=admin.create({'id':'dynamic','projects':['alpha'],'allow_write':False})
        new={'Authorization':'Bearer '+replacement['token']}
        self.assertEqual(self.req(call('list_projects',{}),key,extra=new)[0],404)
        self.assertEqual(self.req(INIT,extra=extra)[0],401)
    def test_semantic_opt_in_agent_scopes_and_audit(self):
        from unittest.mock import Mock
        service=Mock()
        service.run.side_effect=lambda command,body:{'project':body['project'],'rows':[{'project':body['project'],'preview':'fixture'}]}
        enabled=make_http_server(self.store,0,TOKEN,['alpha'],extra_agents=[
            {'id':'writer','token':OTHER,'projects':['beta'],'allow_write':True}],semantic_service=service)
        self.addCleanup(enabled.server_close)
        admin=AgentRegistry(self.store,enabled)
        dynamic=admin.create({'id':'semantic-reader','projects':['alpha'],'allow_write':False})
        # Exercise actual HTTP requests on the separate opt-in listener.
        original=self.server
        thread=threading.Thread(target=enabled.serve_forever,daemon=True);thread.start()
        self.server=enabled
        try:
            extra={'Authorization':'Bearer '+dynamic['token']}
            key=self.start(extra)
            tools=self.req({'jsonrpc':'2.0','id':3,'method':'tools/list'},key,extra=extra)[2]['result']['tools']
            self.assertIn('search_semantic',[t['name'] for t in tools])
            self.assertNotIn('add_memory',[t['name'] for t in tools])
            self.assertTrue(self.req(call('search_semantic',{'project':'beta','query':'secret'}),key,extra=extra)[2]['result']['isError'])
            service.run.assert_not_called()
            self.assertFalse(self.req(call('search_semantic',{'project':'alpha','query':'kernel'}),key,extra=extra)[2]['result']['isError'])
            service.run.assert_called_once_with('search',{'project':'alpha','query':'kernel','limit':10})
            self.assertEqual(admin.activity()['rows'][0]['tool'],'search_semantic')
            self.assertNotIn('kernel',json.dumps(admin.activity()))
            self.assertTrue(admin.revoke('semantic-reader'))
            self.assertEqual(self.req(call('search_semantic',{'project':'alpha','query':'kernel'}),key,extra=extra)[0],401)
        finally:
            self.server=original
            enabled.shutdown();thread.join()
    def test_revocation_rechecked_at_dispatch_and_persisted(self):
        admin=AgentRegistry(self.store,self.server)
        result=admin.create({'id':'revoked','projects':['beta'],'allow_write':True})
        secret=result['token']; extra={'Authorization':'Bearer '+secret}
        key=self.start(extra)
        # Model a request whose first authorization check completed before revoke,
        # but whose body only became available afterwards.
        handler=object.__new__(Handler)
        handler.server=self.server; handler.digest=hashlib.sha256(secret.encode('ascii')).digest()
        with self.server.auth_lock:
            self.assertIsNotNone(handler.authenticate())
        self.assertTrue(admin.revoke('revoked'))
        args={'project':'beta','kind':'decision','title':'Not permitted','body':'Fixture'}
        self.assertEqual(handler.execute(key,VERSION,call('add_memory',args)),(401,None,None))
        self.assertEqual(handler.execute(None,VERSION,INIT),(401,None,None))
        self.assertEqual(self.store.entries('beta'),[])
        fresh=make_http_server(Store(self.store.path),0,TOKEN,['alpha'])
        try:
            reloaded=AgentRegistry(Store(self.store.path),fresh)
            self.assertNotIn('revoked',[r['id'] for r in reloaded.list()])
            handler.server=fresh
            self.assertEqual(handler.execute(None,VERSION,INIT),(401,None,None))
        finally: fresh.server_close()
    def test_activity_failure_does_not_repeat_or_mask_write(self):
        admin=AgentRegistry(self.store,self.server)
        result=admin.create({'id':'writer-audit','projects':['beta'],'allow_write':True})
        extra={'Authorization':'Bearer '+result['token']}
        key=self.start(extra)
        args={'project':'beta','kind':'decision','title':'Once','body':'Fixture'}
        with patch.object(self.server.audit,'prune',side_effect=sqlite3.OperationalError('fixture')):
            status,_,reply=self.req(call('add_memory',args),key,extra=extra)
        self.assertEqual(status,200)
        self.assertFalse(reply['result']['isError'])
        self.assertEqual(len(self.store.entries('beta')),1)
        self.assertTrue(admin.activity()['write_failed'])
        self.assertEqual(admin.activity()['rows'],[])
    def test_activity_metadata_scope_and_bounds(self):
        admin=AgentRegistry(self.store,self.server)
        result=admin.create({'id':'audit-agent','projects':['beta'],'allow_write':True})
        secret=result['token']; extra={'Authorization':'Bearer '+secret}
        key=self.start(extra)
        args={'project':'beta','kind':'decision','title':'private-title','body':'private-body'}
        self.assertFalse(self.req(call('add_memory',args),key,extra=extra)[2]['result']['isError'])
        self.assertTrue(self.req(call('get_context',{'project':'alpha'}),key,extra=extra)[2]['result']['isError'])
        self.assertTrue(self.req(call(secret,{'project':secret}),key,extra=extra)[2]['result']['isError'])
        self.assertEqual(self.req(call('list_projects',{}),key)[0],404)
        rows=admin.activity()['rows']
        self.assertEqual([(r['agent'],r['tool'],r['project'],r['outcome']) for r in rows],[
            ('legacy','list_projects','','rejected'),('audit-agent','unknown','','error'),
            ('audit-agent','get_context','','error'),('audit-agent','add_memory','beta','success')])
        serialized=json.dumps(rows)
        for value in (secret,key,'private-title','private-body','alpha'):
            self.assertNotIn(value,serialized)
        self.assertNotIn('mcp_activity',self.store.backup()['payload'])
        now=[int(__import__('time').time())]
        audit=AgentAudit(self.store,lambda:now[0]);audit.LIMIT=3
        tools=MemoryTools(self.store,['beta'])
        for _ in range(5):audit.record('audit-agent',tools,call('get_context',{'project':'beta'}),200,{'result':{'isError':False}})
        self.assertEqual(len(audit.recent()['rows']),3)
        now[0]+=audit.MAX_AGE+1
        self.assertEqual(audit.recent()['rows'],[])
    def test_agent_configuration_validation(self):
        agent={'id':'writer','token':OTHER,'projects':['beta'],'allow_write':True}
        for invalid in [dict(agent,id='legacy'),dict(agent,token=TOKEN),dict(agent,projects=[]),dict(agent,projects=['beta','beta']),dict(agent,projects='beta'),dict(agent,allow_write=1),dict(agent,token='short'),dict(agent,unknown=True)]:
            with self.assertRaises(ValueError): agent_credentials(self.store,TOKEN,['alpha'],False,[invalid])
        with self.assertRaises(ValueError): agent_credentials(self.store,TOKEN,['alpha'],False,[agent,agent])
        with self.assertRaises(ValueError): agent_credentials(self.store,TOKEN,['alpha'],False,[agent],(OTHER,))
        with self.assertRaises(ValueError): agent_credentials(self.store,TOKEN,['alpha'],False,[agent]*17)
    def test_headers_and_invalid_json_shape(self):
        self.assertEqual(self.req(INIT,extra={'Accept':'application/json'})[0],406)
        self.assertEqual(self.req(INIT,extra={'Content-Type':'text/plain'})[0],415)
        self.assertEqual(self.req([INIT])[0],400)
        self.assertEqual(self.req(call('list_projects',{}))[0],400)
        self.assertEqual(self.req(INIT,extra={'MCP-Protocol-Version':'2026-07-28'})[0],400)
    def test_session_limit_and_expiry(self):
        now=[100]
        sessions=Sessions(MemoryTools(self.store,['alpha']),lambda:now[0])
        for i in range(MAX_SESSIONS): self.assertEqual(sessions.create(INIT)[0],200)
        self.assertEqual(sessions.create(INIT)[0],503)
        now[0]+=SESSION_IDLE
        self.assertEqual(sessions.create(INIT)[0],200)
        self.assertEqual(len(sessions.items),1)
