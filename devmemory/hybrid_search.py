"""Bounded local lexical/character search. No model or network dependency."""
import re
import unicodedata

CANDIDATES=128
BODY_CHARS=4096
WORD_LIMIT=20
TOKEN_CHARS=64

def words(value):
    return [w[:TOKEN_CHARS] for w in re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',value).casefold())]

def grams(word):
    value='^'+word+'$'
    return {value[i:i+3] for i in range(len(value)-2)}

def similarity(query, candidate_words):
    # Prefix matching supports inflection; trigram overlap supports some typos.
    if any(w.startswith(query) for w in candidate_words): return 1.0
    if len(query)<4: return 0.0
    q=grams(query)
    best=0.0
    for word in candidate_words:
        if len(word)<3: continue
        g=grams(word)
        overlap=len(q&g)
        if overlap>=2:
            best=max(best,2*overlap/(len(q)+len(g)))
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
    seen={r['id'] for r in exact}
    results=[r['id'] for r in exact]
    scored=[]
    for row in partial+recent:
        if row['id'] in seen: continue
        seen.add(row['id'])
        title=set(words(row['title']))
        body=set(words(row['preview']))
        values=[max(similarity(q,title),0.8*similarity(q,body)) for q in terms]
        score=sum(values)/len(terms)
        if score>0:
            scored.append((score,row['created'],row['id']))
    results.extend(r[2] for r in sorted(scored,reverse=True))
    ids=results[offset:offset+limit]
    if not ids: return []
    placeholders=','.join('?' for _ in ids)
    rows={r['id']:dict(r) for r in connection.execute(
        'SELECT * FROM entries WHERE project=? AND id IN ('+placeholders+')',(project,*ids))}
    return [rows[id] for id in ids]
