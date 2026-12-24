import json,sys,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from semantic_managed import start_semantic
from semantic_service import SemanticService,SemanticMemoryLow

class ManagedSemanticTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)
        self.config=self.data/'config';self.config.mkdir()
        self.python=self.data/'python';self.python.touch()
        self.model=self.config/'embeddings';self.model.mkdir()
    def options(self,value):
        (self.data/'options.json').write_text(json.dumps(value))
    def start(self):
        return start_semantic(self.data,self.config,self.python)
    def test_configuration_is_fail_closed(self):
        self.assertEqual(self.start(),(None,'disabled'))
        self.options({'semantic_enabled':False})
        self.assertEqual(self.start(),(None,'disabled'))
        self.options({'semantic_enabled':'true'})
        self.assertEqual(self.start(),(None,'configuration_error'))
        self.options({'semantic_enabled':True})
        with patch('semantic_managed.platform.machine',return_value='x86_64'):
            self.assertEqual(self.start(),(None,'unsupported_arch'))
        with patch('semantic_managed.platform.machine',return_value='aarch64'):
            self.assertEqual(self.start(),(None,'configuration_error'))
            for name in ('model_qint8_arm64.onnx','tokenizer.json'):(self.model/name).touch()
            service,state=self.start()
            self.assertEqual(state,'configured')
            self.assertEqual(service.model_dir,self.model.resolve())
            self.assertEqual(service.python_executable,str(self.python))
            self.assertEqual(service.min_free_mib,768)
    def test_memory_preflight_blocks_inference_not_status(self):
        service=SemanticService(self.data,self.model,python_executable=self.python,min_free_mib=768)
        result=subprocess.CompletedProcess([],0,b'{"project":"alpha","rows":[]}')
        with patch('semantic_service.memory_headroom',return_value=0),patch('semantic_service.subprocess.run',return_value=result) as run:
            with self.assertRaises(SemanticMemoryLow):service.run('search',{'project':'alpha','query':'kernel'})
            with self.assertRaises(SemanticMemoryLow):service.run('index',{'project':'alpha'})
            run.assert_not_called()
            service.run('status',{'project':'alpha'})
            self.assertEqual(run.call_args.args[0][0],str(self.python))
        with patch('semantic_service.memory_headroom',return_value=800*1024*1024),patch('semantic_service.subprocess.run',return_value=result):
            self.assertEqual(service.run('search',{'project':'alpha','query':'kernel'})['rows'],[])
