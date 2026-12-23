import json, tempfile, threading, unittest, sys, urllib.request, urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store,make_server,CONTEXT_CHARS,MAX_WORKERS,PAGE_SIZE,canonical,MAX_BACKUP
import hashlib, sqlite3

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.path=Path(self.tmp.name)/'db'; self.s=Store(self.path)
        for p in ['alpha','beta']: self.s.add_project({'slug':p,'name':p})
    def entry(self,**kw): return dict(project='alpha',kind='note',status='reported',title='Проверка ядра',body='Сборка прошивки',**kw)
    def test_backup_roundtrip(self):
        self.s.add(self.entry()); self.s.add(dict(self.entry(),project='beta',title='Other'))
        backup=self.s.backup(); dest=Store(Path(self.tmp.name)/'restored')
        self.assertEqual(dest.restore(backup),{'projects':2,'entries':2})
        self.assertEqual(dest.backup(),backup)
        self.assertEqual(dest.entries('alpha','провер'),self.s.entries('alpha','провер'))
        self.assertEqual(dest.entries('beta','провер'),[])
        with self.assertRaises(sqlite3.IntegrityError): dest.restore(backup)
        self.assertEqual(dest.backup(),backup)
    def test_legacy_backup_restore(self):
        self.s.add(self.entry())
        backup=self.s.backup()
        backup['format']='devmemory-backup-v1'
        del backup['payload']['github_bindings']
        backup['sha256']=hashlib.sha256(canonical(backup['payload'])).hexdigest()
        dest=Store(Path(self.tmp.name)/'legacy')
        self.assertEqual(dest.restore(backup),{'projects':2,'entries':1})
        self.assertEqual(dest.entries('alpha'),self.s.entries('alpha'))
        self.assertEqual(dest.github_binding('alpha')['repository'],'')
    def test_backup_binding_validation_atomic(self):
        self.s.bind_github({'project':'alpha','repository':'owner/repo'})
        backup=self.s.backup()
        backup['payload']['github_bindings'].append({'project':'missing','repository':'owner/repo'})
        backup['sha256']=hashlib.sha256(canonical(backup['payload'])).hexdigest()
        dest=Store(Path(self.tmp.name)/'invalid')
        with self.assertRaises(ValueError): dest.restore(backup)
        self.assertEqual(dest.projects(),[])
    def test_backup_corruption_and_invalid_rows(self):
        self.s.add(self.entry()); backup=self.s.backup()
        dest=Store(Path(self.tmp.name)/'restored')
        backup['payload']['entries'][0]['project']='missing'
        with self.assertRaisesRegex(ValueError,'checksum'): dest.restore(backup)
        backup['sha256']=hashlib.sha256(canonical(backup['payload'])).hexdigest()
        with self.assertRaises(ValueError): dest.restore(backup)
        self.assertEqual(dest.projects(),[])
    def test_backup_duplicate_id_atomic(self):
        self.s.add(self.entry()); backup=self.s.backup()
        backup['payload']['entries']*=2
        backup['sha256']=hashlib.sha256(canonical(backup['payload'])).hexdigest()
        dest=Store(Path(self.tmp.name)/'restored')
        with self.assertRaises(ValueError): dest.restore(backup)
        self.assertEqual(dest.projects(),[])
    def test_backup_size_bound(self):
        for i in range(22): self.s.add(dict(self.entry(),body='😀'*50000))
        with self.assertRaisesRegex(ValueError,'4 MiB'): self.s.backup()
    def test_cyrillic_search(self):
        self.s.add(self.entry()); self.assertEqual(len(self.s.entries('alpha','провер ядра')),1)
    def test_hybrid_search(self):
        def add(project,title,body='fixture'):
            return self.s.add(dict(project=project,kind='note',status='reported',title=title,body=body))['id']
        exact=add('alpha','прошивка ядра')
        typo=add('alpha','прошивка дисплея')
        other=add('beta','прошивка ядра')
        unrelated=add('alpha','network adapter')
        self.assertEqual(self.s.entries('alpha','прошивка ядра')[0]['id'],exact)
        rows=self.s.entries('alpha','прошивка ядра',mode='hybrid')
        self.assertEqual(rows[0]['id'],exact)
        self.assertIn(typo,[r['id'] for r in rows])
        self.assertNotIn(other,[r['id'] for r in rows])
        self.assertNotIn(unrelated,[r['id'] for r in rows])
        self.assertEqual(self.s.entries('alpha','прошивкка'),[])
        self.assertIn(exact,[r['id'] for r in self.s.entries('alpha','прошивкка',mode='hybrid')])
        self.assertEqual(self.s.entries('alpha','прошивка ядра',limit=1,offset=1,mode='hybrid'),rows[1:2])
        self.assertEqual(self.s.entries('alpha','***',mode='hybrid'),[])
        self.assertEqual(self.s.entries('alpha','',mode='hybrid'),self.s.entries('alpha'))
        with self.assertRaises(ValueError):self.s.entries('alpha','q',mode='invalid')
        self.s.delete('alpha',exact)
        self.assertNotIn(exact,[r['id'] for r in self.s.entries('alpha','прошивка',mode='hybrid')])
    def test_hybrid_deep_partial_and_dedup(self):
        target=self.s.add(dict(self.entry(),title='Long record',body='padding '*700+' distinctivekeyword'))['id']
        rows=self.s.entries('alpha','distinctivekeyword missingterm',mode='hybrid')
        self.assertIn(target,[r['id'] for r in rows])
        self.assertEqual(len(rows),len({r['id'] for r in rows}))
    def test_hybrid_index_equivalence(self):
        from hybrid_search import WordIndex,grams,words
        corpus=['Проверка ядра прошивки','firmware kernel builder','ab abc abcd abcdef','repeated repeated repeat','ＦＩＲＭＷＡＲＥ café']
        for field in corpus:
            index=WordIndex(field)
            candidates=set(words(field))
            for q in ['проверкаа','провер','прошивкка','firmwre','firm','kernel','abcd','ab','repeat','cafe','none']:
                g=grams(q)
                expected=0.0
                if any(w.startswith(q) for w in candidates): expected=1.0
                elif len(q)>=4:
                    for w in candidates:
                        if len(w)<3:continue
                        wg=grams(w);overlap=len(g&wg)
                        if overlap>=2:expected=max(expected,2*overlap/(len(g)+len(wg)))
                    if expected<0.5:expected=0.0
                self.assertEqual(index.similarity(q,g),expected,(field,q))
    def test_project_isolation(self):
        self.s.add(self.entry()); self.assertEqual(self.s.entries('beta','ядра'),[])
    def test_persistence(self):
        self.s.add(self.entry()); self.assertEqual(len(Store(self.path).entries('alpha')),1)
    def test_verification_fields(self):
        d=self.entry(); d.update(kind='evidence',status='verified')
        with self.assertRaises(ValueError): self.s.add(d)
        d['source']='https://example.com/run';
        with self.assertRaises(ValueError): self.s.add(d)
        d['sha']='a'*40; self.assertIn('id',self.s.add(d))
    def test_project_setup_atomic(self):
        self.assertEqual(self.s.add_project({'slug':'gamma','name':'Gamma','repository':'Owner/Repo','interval_minutes':60}),{'slug':'gamma','name':'Gamma'})
        self.assertEqual(self.s.github_binding('gamma')['repository'],'owner/repo')
        settings=self.s.github_settings('gamma')
        self.assertEqual(settings['interval_minutes'],60)
        self.assertGreater(settings['next_due'],0)
        self.assertEqual(settings['history'],[])
        self.s.add_project({'slug':'manual','name':'Manual','repository':'Owner/Other'})
        self.assertEqual(self.s.github_settings('manual')['interval_minutes'],0)
        before=self.s.backup()
        for bad in [{'repository':'https://example.com'},{'interval_minutes':60},{'repository':'owner/repo','interval_minutes':True},{'repository':'owner/repo','interval_minutes':15},{'repository':None}]:
            with self.assertRaises(ValueError): self.s.add_project(dict(slug='bad',name='Bad',**bad))
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.add_project({'slug':'gamma','name':'Different','repository':'other/repo','interval_minutes':120})
        self.assertEqual(self.s.backup(),before)
        self.assertEqual(self.s.github_settings('gamma')['interval_minutes'],60)
        self.assertEqual(self.s.entries('gamma'),[])
    def test_invalid_slug(self):
        with self.assertRaises(ValueError): self.s.add_project({'slug':'../bad','name':'bad'})
    def test_unknown_project(self):
        d=self.entry();d['project']='missing'
        with self.assertRaises(ValueError): self.s.add(d)
    def test_delete_fts(self):
        id=self.s.add(self.entry())['id']; self.assertFalse(self.s.delete('beta',id)); self.assertTrue(self.s.delete('alpha',id)); self.assertEqual(self.s.entries('alpha','ядра'),[])
    def test_context_labels(self):
        self.s.add(self.entry()); t=self.s.context('alpha'); self.assertIn('Historical memory',t); self.assertIn('reported',t)
    def test_context_budget(self):
        d=self.entry(); d['body']='я'*50000
        self.s.add(d); ctx=self.s.context('alpha')
        self.assertLessEqual(len(ctx),CONTEXT_CHARS)
        self.assertIn('[Context limited;',ctx)
    def test_pagination(self):
        for i in range(PAGE_SIZE+2): self.s.add(self.entry())
        first=self.s.entries('alpha'); second=self.s.entries('alpha',offset=PAGE_SIZE)
        self.assertEqual(len(first),PAGE_SIZE); self.assertEqual(len(second),2)
        self.assertFalse({x['id'] for x in first}&{x['id'] for x in second})
    def test_fts_syntax(self):
        self.s.add(self.entry()); self.assertEqual(self.s.entries('alpha','"***'),[])

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.token='x'*40; self.s=make_server('127.0.0.1',0,self.tmp.name,'standalone',self.token); self.t=threading.Thread(target=self.s.serve_forever,daemon=True); self.t.start();self.addCleanup(self.stop)
    def stop(self): self.s.shutdown();self.s.server_close();self.t.join()
    def request(self,path,body=None,token=True,marker=True):
        h={};
        if token:h['Authorization']='Bearer '+self.token
        if body is not None:
            h['Content-Type']='application/json'
            if marker:h['X-DevMemory']='1'
        req=urllib.request.Request('http://127.0.0.1:'+str(self.s.server_port)+path, data=json.dumps(body).encode() if body is not None else None,headers=h)
        try: return urllib.request.urlopen(req,timeout=3).status
        except urllib.error.HTTPError as e: return e.code
    def test_semantic_admin_api(self):
        from unittest.mock import Mock
        from semantic_service import SemanticBusy,SemanticUnavailable
        path='/api/semantic/search'
        data={'project':'demo','query':'kernel'}
        self.assertEqual(self.request(path,data,token=False),403)
        self.assertEqual(self.request(path,data,marker=False),400)
        self.assertEqual(self.request(path,data),409)
        self.assertEqual(self.request(path),405)
        self.assertEqual(self.request(path,dict(data,model_dir='/tmp')),400)
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201)
        service=Mock()
        self.s.semantic_service=service
        self.assertEqual(self.request(path,dict(data,project='unknown')),400)
        service.run.assert_not_called()
        service.run.return_value={'project':'demo','rows':[]}
        self.assertEqual(self.request(path,data),200)
        service.run.assert_called_once_with('search',data)
        service.run.side_effect=SemanticBusy()
        self.assertEqual(self.request(path,data),503)
        service.run.side_effect=SemanticUnavailable()
        self.assertEqual(self.request(path,data),503)
        self.assertEqual(self.request('/api/semantic/config',token=False),403)
    def test_health_mode(self):
        with urllib.request.urlopen('http://127.0.0.1:'+str(self.s.server_port)+'/health',timeout=3) as r:
            data=json.load(r)
        self.assertEqual(data,{'status':'ok','version':'0.4.3','mode':'standalone'})
    def test_backup_api_auth_and_restore(self):
        self.assertEqual(self.request('/api/backup',token=False),403)
        self.assertEqual(self.request('/api/restore',{},token=False),403)
        self.assertEqual(self.request('/api/restore',{},marker=False),400)
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201)
        req=urllib.request.Request('http://127.0.0.1:'+str(self.s.server_port)+'/api/backup',headers={'Authorization':'Bearer '+self.token})
        with urllib.request.urlopen(req,timeout=3) as r: backup=json.load(r)
        self.assertEqual(self.request('/api/restore',backup),409)
        self.assertEqual(self.request('/api/restore',{}),400)
    def test_github_binding_api(self):
        self.assertEqual(self.request('/api/github/binding?project=demo',token=False),403)
        self.assertEqual(self.request('/api/github/sync',{'project':'demo'},token=False),403)
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201)
        self.assertEqual(self.request('/api/github/binding',{'project':'demo','repository':'https://example.com'},),400)
        self.assertEqual(self.request('/api/github/binding',{'project':'demo','repository':'owner/repo'}),200)
        self.assertEqual(self.request('/api/github/binding?project=demo'),200)
    def test_agent_admin_api(self):
        from mcp_http import AgentRegistry, make_http_server
        path='/api/mcp/agents'
        p={'id':'reader','projects':['demo'],'allow_write':False}
        self.assertEqual(self.request(path),409)
        self.s.store.add_project({'slug':'demo','name':'Demo'})
        listener=make_http_server(self.s.store,0,'A'*40,['demo'])
        self.addCleanup(listener.server_close)
        self.s.agent_admin=AgentRegistry(self.s.store,listener)
        self.assertEqual(self.request('/api/mcp/activity',token=False),403)
        self.assertEqual(self.request('/api/mcp/activity'),200)
        self.assertEqual(self.request('/api/mcp/activity',{}),405)
        self.assertEqual(self.request(path,token=False),403)
        self.assertEqual(self.request(path,p,token=False),403)
        self.assertEqual(self.request(path,p,marker=False),400)
        self.assertEqual(self.request(path,p),201)
        self.assertEqual(self.request(path,p),400)
        credential=self.s.agent_admin.create({'id':'agent-only','projects':['demo'],'allow_write':True})
        # A scoped MCP bearer must never authorize the independent REST admin surface.
        for endpoint,body in [(path,None),('/api/mcp/activity',None),(path,p),(path+'/revoke',{'id':'reader'}),('/api/backup',None)]:
            req=urllib.request.Request('http://127.0.0.1:'+str(self.s.server_port)+endpoint,
                data=json.dumps(body).encode() if body is not None else None,
                headers={'Authorization':'Bearer '+credential['token'],'Content-Type':'application/json','X-DevMemory':'1'})
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(req,timeout=3)
            self.assertEqual(err.exception.code,403)
        self.assertIn('reader',[a['id'] for a in self.s.agent_admin.list()])
        self.assertEqual(self.request(path+'/revoke',{'id':'reader'},token=False),403)
        self.assertEqual(self.request(path+'/revoke',{'id':'reader'},marker=False),400)
        self.assertEqual(self.request(path+'/revoke',{'id':'legacy'}),404)
        self.assertEqual(self.request(path+'/revoke',{'id':'reader'}),200)
        self.assertEqual(self.request(path+'/revoke',{'id':'reader'}),404)
    def test_codex_setup_download(self):
        path='/api/mcp/codex-setup'
        self.assertEqual(self.request(path,token=False),403)
        self.assertEqual(self.request(path),409)
        self.s.mcp_status={'state':'enabled','authority':'devmemory.example.local:8100','projects':['demo'],'allow_write':False}
        req=urllib.request.Request('http://127.0.0.1:'+str(self.s.server_port)+path,headers={'Authorization':'Bearer '+self.token})
        with urllib.request.urlopen(req,timeout=3) as r: script=r.read().decode()
        self.assertIn("[string]$Url = 'https://devmemory.example.local:8100/mcp'",script)
        self.assertNotIn(self.token,script)
        self.assertIn('AllowAutoRedirect = $false',script)
        self.assertIn('codex mcp add devmemory',script)
        self.s.mcp_status['authority']="bad';command"
        self.assertEqual(self.request(path),409)
    def test_api_auth(self): self.assertEqual(self.request('/api/projects',token=False),403)
    def test_auth_required_at_start(self):
        with self.assertRaises(ValueError): make_server('127.0.0.1',0,self.tmp.name,'standalone','short')
    def test_project_setup_api(self):
        p={'slug':'setup','name':'Setup','repository':'Owner/Repo','interval_minutes':120}
        self.assertEqual(self.request('/api/projects',p,token=False),403)
        self.assertEqual(self.request('/api/projects',p,marker=False),400)
        self.assertEqual(self.s.store.projects(),[])
        self.assertEqual(self.request('/api/projects',dict(p,repository='invalid')),400)
        self.assertEqual(self.s.store.projects(),[])
        self.assertEqual(self.request('/api/projects',p),201)
        self.assertEqual(self.request('/api/projects',dict(p,repository='other/repo')),409)
        self.assertEqual(self.s.store.github_binding('setup')['repository'],'owner/repo')
        self.assertEqual(self.s.store.github_settings('setup')['interval_minutes'],120)
    def test_search_mode_api(self):
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201)
        self.assertEqual(self.request('/api/entries?project=demo&q=fixture&mode=hybrid'),200)
        self.assertEqual(self.request('/api/entries?project=demo&q=fixture&mode=invalid'),400)
        self.assertEqual(self.request('/api/entries?project=demo&q=fixture&mode=hybrid',token=False),403)
    def test_api_create(self):
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201);self.assertEqual(self.request('/api/projects'),200)
        self.assertEqual(self.request('/api/entries',{'project':'demo','kind':'note','status':'reported','title':'Hello','body':'World'}),201)
        self.assertEqual(self.request('/api/entries?project=demo&q=World'),200);self.assertEqual(self.request('/api/context?project=demo'),200)
    def test_write_marker(self): self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'},marker=False),400)
    def test_ingress_deny_direct(self): self.s.mode='ingress'; self.assertEqual(self.request('/'),403)
    def test_static(self): self.assertEqual(self.request('/',token=False),200);self.assertEqual(self.request('/app.js',token=False),200)
    def test_worker_limit(self):
        self.assertEqual(MAX_WORKERS,8)
        # Exhaust the exact same semaphore used by process_request.
        for _ in range(MAX_WORKERS): self.assertTrue(self.s.slots.acquire(blocking=False))
        try: self.assertFalse(self.s.slots.acquire(blocking=False))
        finally:
            for _ in range(MAX_WORKERS): self.s.slots.release()
    def test_large_unicode_record(self):
        self.assertEqual(self.request('/api/projects',{'slug':'demo','name':'Demo'}),201)
        self.assertEqual(self.request('/api/entries',{'project':'demo','kind':'note','status':'reported','title':'Unicode','body':'😀'*50000}),201)
    def test_bad_json_shape(self): self.assertEqual(self.request('/api/projects',[]),400)
if __name__=='__main__': unittest.main()
