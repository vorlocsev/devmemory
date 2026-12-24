"""Bounded local lexical/character search. No model or network dependency."""
import re
import unicodedata
from bisect import bisect_left
from collections import defaultdict, Counter

CANDIDATES=128
BODY_CHARS=4096
WORD_LIMIT=20
TOKEN_CHARS=64

def words(value):
    return [w[:TOKEN_CHARS] for w in re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',value).casefold())]

def grams(word):
    value='^'+word+'$'
    return {value[i:i+3] for i in range(len(value)-2)}

class WordIndex:
    """Build each field's trigram postings once, not once per query word."""
    def __init__(self,value):
        self.words=sorted(set(words(value)))
        self.postings=defaultdict(list)
        self.sizes={}
        for word in self.words:
            if len(word)<3: continue
            g=grams(word)
            self.sizes[word]=len(g)
            for gram in g:
                self.postings[gram].append(word)
    def similarity(self,query,q):
        # Binary search finds a prefix without scanning the whole field.
        i=bisect_left(self.words,query)
        if i<len(self.words) and self.words[i].startswith(query): return 1.0
        if len(query)<4: return 0.0
        counts=Counter(word for gram in q for word in self.postings.get(gram,()))
        best=max((2*n/(len(q)+self.sizes[w]) for w,n in counts.items() if n>=2),default=0.0)
        return best if best>=0.5 else 0.0

def rank_hybrid(connection,project,query,limit,offset):
    raw_terms=re.findall(r'[^\W_]+',query,re.UNICODE)[:WORD_LIMIT]
    terms=list(dict.fromkeys(words(' '.join(raw_terms))[:WORD_LIMIT]))
    if not terms: return []
    # Exact FTS ranks first; partial FTS and a bounded recent window
    # supply candidates for approximate matching. Never read another project.
    base="""SELECT e.id,e.title,substr(e.body,1,?) AS preview,e.created
        FROM search_index s JOIN entries e ON e.id=s.id
        WHERE search_index MATCH ? AND e.project=?
        ORDER BY rank,e.created DESC,e.id DESC LIMIT ?"""
    expr=['"'+w+'"*' for w in raw_terms]
    exact=list(connection.execute(base,(BODY_CHARS,' AND '.join(expr),project,CANDIDATES)))
    partial=list(connection.execute(base,(BODY_CHARS,' OR '.join(expr),project,CANDIDATES)))
    recent=list(connection.execute(
        'SELECT id,title,substr(body,1,?) AS preview,created FROM entries WHERE project=? ORDER BY created DESC,id DESC LIMIT ?',
        (BODY_CHARS,project,CANDIDATES)))
    query_grams={q:grams(q) for q in terms}
    partial_ids={r['id'] for r in partial}
    seen={r['id'] for r in exact}
    results=[r['id'] for r in exact]
    scored=[]
    for row in partial+recent:
        if row['id'] in seen: continue
        seen.add(row['id'])
        title=WordIndex(row['title'])
        body=WordIndex(row['preview'])
        values=[max(title.similarity(q,query_grams[q]),0.8*body.similarity(q,query_grams[q])) for q in terms]
        score=sum(values)/len(terms)
        # Full-body FTS can find a partial match past the preview boundary.
        # Keep that candidate, but rank it below matches in the scored preview.
        if score==0 and row['id'] in partial_ids: score=0.01
        if score>0:
            scored.append((score,row['created'],row['id']))
    results.extend(r[2] for r in sorted(scored,reverse=True))
    ids=results[offset:offset+limit]
    if not ids: return []
    placeholders=','.join('?' for _ in ids)
    rows={r['id']:dict(r) for r in connection.execute(
        'SELECT * FROM entries WHERE project=? AND id IN ('+placeholders+')',(project,*ids))}
    return [rows[id] for id in ids]
