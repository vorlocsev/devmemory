"""Reproducible, synthetic search quality and latency benchmark; no production DB."""
import argparse
import json
import math
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import Store

TOPICS=[
    ('kernel','Сборка ядра Linux','Проверка прошивки и драйверов'),
    ('display','Display compositor','Rendering surface and framebuffer'),
    ('gnss','GNSS calibration','Satellite fix and receiver telemetry'),
    ('backup','Резервная копия SQLite','Восстановление базы памяти'),
    ('tls','MCP authentication','Certificate verification and token scope'),
]
CASES=[
    ('kernel_exact','Сборка ядра','kernel'),
    ('kernel_typo','прошивкка','kernel'),
    ('display_exact','Display compositor','display'),
    ('display_typo','compositro','display'),
    ('gnss_exact','GNSS calibration','gnss'),
    ('backup_partial','Резервная отсутствует','backup'),
    ('tls_exact','MCP authentication','tls'),
    ('absent','zzqxvzzq',''),
]
def run(records,rounds):
    with tempfile.TemporaryDirectory(prefix='devmemory-search-bench-') as tmp:
        store=Store(Path(tmp)/'memory.sqlite3')
        for project in ('fixture','other'): store.add_project({'slug':project,'name':project})
        labels={}
        # Insert noise first, then the labelled recent fixtures so the limited
        # trigram candidate window is exercised rather than bypassed.
        for i in range(records):
            store.add(dict(project='fixture',kind='note',status='reported',title=f'Build trace {i:06d}',
                           body=' '.join(f'artifact{i:06d} item{j:04d} checksum stage pipeline' for j in range(40))))
        for label,title,body in TOPICS:
            for project in ('fixture','other'):
                id=store.add(dict(project=project,kind='note',status='reported',title=title,body=body))['id']
                if project=='fixture':labels[id]=label
        report={}
        for mode in ('exact','hybrid'):
            durations=[]; cases=[]
            for name,query,expected in CASES:
                ranks=[]
                for _ in range(rounds):
                    start=time.perf_counter()
                    rows=store.entries('fixture',query,limit=10,mode=mode)
                    durations.append((time.perf_counter()-start)*1000)
                    assert all(r['project']=='fixture' for r in rows),'cross-project result'
                    assert len(rows)==len({r['id'] for r in rows}),'duplicate result'
                    rank=next((i for i,r in enumerate(rows,1) if expected and labels.get(r['id'])==expected),None)
                    ranks.append(rank)
                assert len(set(ranks))==1,'unstable rank on fixed corpus'
                cases.append({'case':name,'rank':ranks[0],'expected_empty':not expected,'returned':len(rows)})
            ordered=sorted(durations)
            positives=[c for c in cases if not c['expected_empty']]
            report[mode]={'median_ms':round(statistics.median(durations),3),
                          'p95_ms':round(ordered[math.ceil(0.95*len(ordered))-1],3),
                          'max_ms':round(max(durations),3),
                          'recall_at_10':sum(c['rank'] is not None for c in positives)/len(positives),
                          'mrr_at_10':sum(1/c['rank'] if c['rank'] else 0 for c in positives)/len(positives),
                          'cases':cases}
        # Quality gate on labelled fixtures, not a timing gate across heterogeneous CPUs.
        for c in report['hybrid']['cases']:
            if c['expected_empty']:assert c['returned']==0,c
            else:assert c['rank'] is not None,c
        return {'platform':platform.platform(),'machine':platform.machine(),'python':platform.python_version(),
                'sqlite':sqlite3.sqlite_version,'noise_records':records,'labelled_records':len(TOPICS),
                'rounds_per_query':rounds,'synthetic_only':True,'results':report}
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--records',type=int,default=1000)
    parser.add_argument('--rounds',type=int,default=3)
    args=parser.parse_args()
    if not 128<=args.records<=10000 or not 1<=args.rounds<=20:parser.error('records 128..10000; rounds 1..20')
    print(json.dumps(run(args.records,args.rounds),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
