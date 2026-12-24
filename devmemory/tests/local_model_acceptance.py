"""Real-model acceptance, only on explicitly provisioned local files."""
import argparse,json,math,platform,resource,sys,tempfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_minilm import LocalMiniLM
from server import Store
from vector_index import VectorIndex
from semantic_search import fuse
from semantic_service import SemanticService
from mcp_server import MemoryTools,ToolError

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model-dir',required=True)
    args=parser.parse_args()
    start=time.perf_counter()
    provider=LocalMiniLM(args.model_dir)
    load_ms=(time.perf_counter()-start)*1000
    with tempfile.TemporaryDirectory() as temp:
        store=Store(Path(temp)/'memory.sqlite3')
        for p in ('fixture','other'):store.add_project({'slug':p,'name':p})
        texts=[('kernel','Linux kernel compilation and device drivers'),
               ('backup','SQLite database backup and restore'),
               ('weather','Sunny weather at the beach')]
        ids={}
        for key,text in texts:
            ids[key]=store.add(dict(project='fixture',kind='note',status='reported',title=text,body=text))['id']
        store.add(dict(project='other',kind='note',status='reported',title=texts[0][1],body=texts[0][1]))
        index=VectorIndex(store)
        start=time.perf_counter()
        state=index.index_batch('fixture',provider)
        index_ms=(time.perf_counter()-start)*1000
        assert state['indexed']==3
        queries=[('kernel','Компиляция ядра Linux и драйверов устройств'),
                 ('backup','Резервное копирование и восстановление базы SQLite')]
        results=[]
        for expected,query in queries:
            start=time.perf_counter()
            rows=index.search('fixture',provider,query)
            elapsed=(time.perf_counter()-start)*1000
            assert len(rows)==3 and {r['id'] for r in rows}==set(ids.values())
            assert rows[0]['id']==ids[expected], (expected,rows)
            assert all(math.isfinite(r['score']) for r in rows)
            combined=fuse(store,index,'fixture',provider,query)
            assert combined['rows'][0]['id']==ids[expected], (expected,combined['rows'])
            assert combined['coverage']['indexed']==3
            results.append({'case':expected,'top1':True,'query_ms':round(elapsed,2)})
        model_id=provider.model_id
        del provider
        service=SemanticService(temp,args.model_dir)
        tools=MemoryTools(store,['fixture'],semantic_service=service)
        result=tools.call('search_semantic',{'project':'fixture','query':queries[0][1],'limit':3})
        assert result['rows'][0]['id']==ids['kernel']
        try:tools.call('search_semantic',{'project':'other','query':queries[0][1]})
        except ToolError:pass
        else:raise AssertionError('Cross-project MCP access')
        print(json.dumps({'machine':platform.machine(),'model_id':model_id,'mcp_worker_top1':True,
            'model_load_ms':round(load_ms,2),'index_three_ms':round(index_ms,2),
            'peak_rss_kib_linux':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'cases':results},indent=2))
if __name__=='__main__':main()
