import tempfile,unittest,sys,math
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store
from vector_index import VectorIndex,normalized,MAX_BATCH

class FixtureProvider:
    # Deterministic fixture only. Does not implement real semantic inference.
    model_id='a'*64
    dimensions=3
    def embed_documents(self,texts):
        return [[1,0,0] if 'kernel' in t else [0,1,0] for t in texts]
    def embed_query(self,text):return [1,0,0]

class VectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'db')
        for p in ('alpha','beta'):self.store.add_project({'slug':p,'name':p})
        self.index=VectorIndex(self.store);self.provider=FixtureProvider()
    def add(self,p,t):
        return self.store.add(dict(project=p,kind='note',status='reported',title=t,body='fixture'))['id']
    def test_scope_ranking_and_persistence(self):
        kernel=self.add('alpha','kernel');display=self.add('alpha','display')
        other=self.add('beta','kernel')
        self.assertEqual(self.index.search('alpha',self.provider,'query'),[])
        self.assertEqual(self.index.index_batch('alpha',self.provider,1)['indexed'],1)
        self.assertEqual(self.index.index_batch('alpha',self.provider)['indexed'],2)
        self.assertEqual(self.index.index_batch('alpha',self.provider)['indexed'],2)
        self.index.index_batch('beta',self.provider)
        rows=VectorIndex(Store(self.store.path)).search('alpha',self.provider,'query')
        self.assertEqual([r['id'] for r in rows],[kernel,display])
        self.assertAlmostEqual(rows[0]['score'],1)
        self.assertNotIn(other,[r['id'] for r in rows])
        self.assertEqual(self.index.status('beta')['indexed'],1)
        self.store.delete('alpha',kernel)
        self.assertEqual(self.index.status('alpha')['indexed'],1)
        self.assertEqual(self.index.search('alpha',self.provider,'query')[0]['id'],display)
        backup=self.store.backup()
        self.assertNotIn('entry_vectors',backup['payload'])
        dest=Store(Path(self.tmp.name)/'restored');dest.restore(backup)
        self.assertEqual(VectorIndex(dest).status('alpha')['indexed'],0)
    def test_fingerprint_mismatch_and_clear(self):
        self.add('alpha','kernel');self.index.index_batch('alpha',self.provider)
        other=FixtureProvider();other.model_id='b'*64
        with self.assertRaises(ValueError):self.index.search('alpha',other,'query')
        with self.assertRaises(ValueError):self.index.index_batch('alpha',other)
        self.index.clear('alpha')
        self.assertEqual(self.index.status('alpha')['total'],1)
        self.assertEqual(self.index.index_batch('alpha',other)['indexed'],1)
    def test_invalid_vectors_are_atomic(self):
        self.add('alpha','kernel');self.add('alpha','display')
        for invalid in ([0,0,0],[1,2],[math.nan,0,1],[math.inf,0,1],['1',0,0],[True,0,0]):
            with self.assertRaises(ValueError):normalized(invalid,3)
        with patch.object(self.provider,'embed_documents',return_value=[[1,0,0],[0,0,0]]):
            with self.assertRaises(ValueError):self.index.index_batch('alpha',self.provider)
        self.assertEqual(self.index.status('alpha')['indexed'],0)
        with self.assertRaises(ValueError):self.index.index_batch('alpha',self.provider,MAX_BATCH+1)
        with self.assertRaises(ValueError):self.index.search('alpha',self.provider,'')
        with self.assertRaises(ValueError):self.index.index_batch('missing',self.provider)
    def test_capacity_and_deleted_during_inference(self):
        for i in range(5):self.add('alpha',str(i))
        with patch('vector_index.MAX_VECTORS',3):
            self.assertEqual(self.index.index_batch('alpha',self.provider)['indexed'],3)
            self.assertEqual(self.index.index_batch('alpha',self.provider)['indexed'],3)
            self.assertEqual(len(self.index.search('alpha',self.provider,'query')),3)
        target=self.add('beta','kernel')
        def embed(texts):
            self.store.delete('beta',target);return [[1,0,0]]
        with patch.object(self.provider,'embed_documents',side_effect=embed):
            self.assertEqual(self.index.index_batch('beta',self.provider)['indexed'],0)
    def test_clear_invalidates_inflight_batch(self):
        self.add('alpha','kernel')
        def embed(texts):
            self.index.clear('alpha');return [[1,0,0]]
        with patch.object(self.provider,'embed_documents',side_effect=embed):
            with self.assertRaises(ValueError):self.index.index_batch('alpha',self.provider)
        self.assertEqual(self.index.status('alpha')['indexed'],0)
