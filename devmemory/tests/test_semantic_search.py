import tempfile,unittest,sys
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store
from vector_index import VectorIndex
from semantic_search import fuse
from semantic_cli import execute,parser,model_slot

class Provider:
    model_id='c'*64
    dimensions=3
    def __init__(self,*args,**kwargs):pass
    def embed_documents(self,texts):
        return [[1,0,0] if 'kernel' in t else [-1,0,0] if 'negative' in t else [0,1,0] for t in texts]
    def embed_query(self,text):return [1,0,0]

class FusionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.store=Store(self.root/'memory.sqlite3')
        for project in ('alpha','beta'):self.store.add_project({'slug':project,'name':project})
    def add(self,project,title,body='fixture'):
        return self.store.add(dict(project=project,kind='note',status='reported',title=title,body=body))['id']
    def test_fusion_scope_threshold_and_coverage(self):
        kernel=self.add('alpha','kernel');negative=self.add('alpha','negative')
        lexical=self.add('alpha','ядро','x'*2000)
        outside=self.add('beta','kernel')
        index=VectorIndex(self.store);provider=Provider()
        index.index_batch('alpha',provider);index.index_batch('beta',provider)
        newer=self.add('alpha','ядро new')
        out=fuse(self.store,index,'alpha',provider,'ядро')
        self.assertEqual(out['coverage']['indexed'],3)
        self.assertEqual(out['coverage']['total'],4)
        ids=[r['id'] for r in out['rows']]
        self.assertEqual(set(ids),{kernel,lexical,newer})
        self.assertEqual(len(ids),len(set(ids)))
        self.assertNotIn(outside,ids);self.assertNotIn(negative,ids)
        row=next(r for r in out['rows'] if r['id']==kernel)
        self.assertEqual(row['semantic_rank'],1);self.assertIsNone(row['lexical_rank'])
        row=next(r for r in out['rows'] if r['id']==lexical)
        self.assertEqual(len(row['preview']),1000)
        self.assertIsNone(row['semantic_rank'])
        both=fuse(self.store,index,'alpha',provider,'kernel')['rows'][0]
        self.assertEqual(both['id'],kernel)
        self.assertEqual(both['lexical_rank'],1);self.assertEqual(both['semantic_rank'],1)
        self.assertAlmostEqual(both['fusion_score'],2/61)
    def test_cli_explicit_and_no_model_for_status(self):
        self.add('alpha','kernel')
        prefix=['--data',str(self.root),'--project','alpha']
        provider=Mock(side_effect=Provider)
        def run(*tail):return execute(parser().parse_args(prefix+list(tail)),provider)
        self.assertEqual(run('status')['indexed'],0);provider.assert_not_called()
        self.assertEqual(run('index','--model-dir','fixture')['indexed'],1)
        self.assertEqual(len(run('search','--model-dir','fixture','--query','ядро')['rows']),1)
        with self.assertRaises(ValueError):run('clear')
        self.assertEqual(run('clear','--confirm')['total'],1)
        self.assertEqual(run('status')['indexed'],0)
        with model_slot(self.root):
            with self.assertRaisesRegex(ValueError,'active'):run('status')
    def test_empty_index_lexical_fallback(self):
        id=self.add('alpha','kernel')
        out=fuse(self.store,VectorIndex(self.store),'alpha',Provider(),'kernel')
        self.assertEqual(out['coverage']['indexed'],0)
        self.assertEqual(out['rows'][0]['id'],id)
