"""Bounded local rank fusion. No model initialization or network access here."""
from vector_index import VectorIndex, MAX_QUERY_CHARS

RANK_K=60
CANDIDATES=20
# Provisional heuristic, not a calibrated relevance/confidence probability.
MIN_COSINE=0.30
PREVIEW_CHARS=1000

def fuse(store,index,project,provider,query,limit=20):
    index.validate(project,provider)
    if not isinstance(query,str) or not query.strip() or len(query)>MAX_QUERY_CHARS:
        raise ValueError('Invalid query')
    if type(limit) is not int or not 1<=limit<=20:
        raise ValueError('Invalid limit')
    coverage=index.status(project)
    lexical=store.entries(project,query,limit=CANDIDATES,mode='hybrid')
    semantic=index.search(project,provider,query,limit=CANDIDATES)
    ranks={}
    for i,row in enumerate(lexical,1):
        ranks[row['id']]={'lexical_rank':i,'semantic_rank':None,'cosine':None}
    for i,row in enumerate(semantic,1):
        if row['score']<MIN_COSINE:continue
        item=ranks.setdefault(row['id'],{'lexical_rank':None,'semantic_rank':None,'cosine':None})
        item.update(semantic_rank=i,cosine=row['score'])
    def score(item):
        return sum(1/(RANK_K+item[k]) for k in ('lexical_rank','semantic_rank') if item[k] is not None)
    ranked=sorted(ranks,key=lambda id:(-score(ranks[id]),id))
    rows={}
    if ranked:
        with store.db() as c:
            marks=','.join('?' for _ in ranked)
            for row in c.execute('SELECT id,project,kind,status,title,substr(body,1,?) AS preview,source,sha,created FROM entries WHERE project=? AND id IN ('+marks+')',(PREVIEW_CHARS,project,*ranked)):
                rows[row['id']]=dict(row)
    results=[dict(rows[id],**ranks[id],fusion_score=score(ranks[id])) for id in ranked if id in rows][:limit]
    return {'project':project,'coverage':coverage,'minimum_cosine':MIN_COSINE,'rows':results,
            'notice':'Bounded candidate ranks, not proof of relevance or current verification. Index coverage is a snapshot; concurrent changes may affect results.'}
