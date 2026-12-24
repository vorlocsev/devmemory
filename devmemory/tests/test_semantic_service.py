import json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store,make_server
from semantic_service import SemanticService,SemanticBusy,SemanticUnavailable

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.store=Store(self.root/'memory.sqlite3')
        self.store.add_project({'slug':'alpha','name':'Alpha'})
        self.service=SemanticService(self.root,self.root/'model')
    def test_real_worker_status_without_model(self):
        result=self.service.run('status',{'project':'alpha'})
        self.assertEqual(result['indexed'],0)
        self.assertEqual(result['project'],'alpha')
        # Missing model files fail closed; the worker slot is released.
        with self.assertRaises(SemanticUnavailable):
            self.service.run('search',{'project':'alpha','query':'kernel'})
        self.assertEqual(self.service.run('status',{'project':'alpha'})['indexed'],0)
    def test_timeout_busy_scope_and_stdin(self):
        data={'project':'alpha','query':'private query'}
        with patch('semantic_service.subprocess.run',return_value=subprocess.CompletedProcess([],0,b'{"project":"alpha","rows":[]}')) as run:
            self.service.run('search',data)
            args,kw=run.call_args
            self.assertNotIn(data['query'],str(args))
            self.assertEqual(json.loads(kw['input'])['query'],data['query'])
            self.assertNotIn('DEVMEMORY_TOKEN',kw['env'])
            self.assertEqual(kw['timeout'],60)
        with patch('semantic_service.subprocess.run',side_effect=subprocess.TimeoutExpired('worker',60)):
            with self.assertRaises(SemanticUnavailable):self.service.run('search',data)
        with patch('semantic_service.subprocess.run',return_value=subprocess.CompletedProcess([],0,b'{"project":"alpha","rows":[{"project":"beta"}]}')):
            with self.assertRaises(SemanticUnavailable):self.service.run('search',data)
        with patch('semantic_service.subprocess.run',return_value=subprocess.CompletedProcess([],3,b'')):
            with self.assertRaises(SemanticBusy):self.service.run('search',data)
        with self.service.slot:
            with self.assertRaises(SemanticBusy):self.service.run('search',data)
        for bad in (dict(data,limit=True),dict(data,model_dir='/tmp'),dict(data,query=''),dict(data,project='../../')):
            with self.assertRaises(ValueError):self.service.run('search',bad)
    def test_default_and_ingress_disabled(self):
        for mode in ('standalone','ingress'):
            server=make_server('127.0.0.1',0,self.root,mode,'x'*40)
            try:self.assertIsNone(server.semantic_service)
            finally:server.server_close()
        server=make_server('127.0.0.1',0,self.root,'ingress',semantic_model_dir=self.root/'model')
        try:self.assertIsNone(server.semantic_service)
        finally:server.server_close()
