"""Optional local vector index. Provider supplied explicitly; no model/network at import."""
import hashlib
import math
import re
import secrets
import struct
from typing import Protocol

MAX_VECTORS=2048
MAX_DIMENSIONS=1024
MAX_BATCH=16
MAX_TEXT_CHARS=4096
MAX_QUERY_CHARS=500
MODEL_ID=re.compile(r'[a-f0-9]{64}\Z')
PROJECT_ID=re.compile(r'[a-z0-9][a-z0-9_-]{0,63}\Z')

class EmbeddingProvider(Protocol):
    # Fingerprint includes model files, tokenizer and preprocessing contract.
    model_id: str
    dimensions: int
    def embed_documents(self,texts: list[str]) -> list[list[float]]: ...
    def embed_query(self,text: str) -> list[float]: ...

def normalized(value,dimensions):
    if not isinstance(value,(list,tuple)) or len(value)!=dimensions:
        raise ValueError('Invalid embedding dimensions')
    if any(type(x) not in (int,float) for x in value):
        raise ValueError('Embedding must contain numbers')
    try:
        values=[float(x) for x in value]
    except (OverflowError,ValueError) as e:
        raise ValueError('Invalid embedding number') from e
    if not all(math.isfinite(x) for x in values):
        raise ValueError('Embedding must be finite')
    scale=max(abs(x) for x in values)
    if not scale: raise ValueError('Zero embedding')
    scaled=[x/scale for x in values]
    length=math.sqrt(sum(x*x for x in scaled))
    return [x/length for x in scaled]

def pack_vector(value,dimensions):
    return struct.pack('<'+'f'*dimensions,*normalized(value,dimensions))

def document_text(title,body):
    return (title+'\n'+body)[:MAX_TEXT_CHARS]

def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

class VectorIndex:
    def __init__(self,store):
        self.store=store
        with store.db() as c:
            c.executescript("""CREATE TABLE IF NOT EXISTS vector_models(
                project TEXT PRIMARY KEY REFERENCES projects(slug) ON DELETE CASCADE,
                model_id TEXT NOT NULL, dimensions INTEGER NOT NULL, generation TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS entry_vectors(
                entry_id TEXT PRIMARY KEY REFERENCES entries(id) ON DELETE CASCADE,
                project TEXT NOT NULL REFERENCES vector_models(project) ON DELETE CASCADE,
                text_sha TEXT NOT NULL, embedding BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS entry_vectors_project ON entry_vectors(project);""")
    @staticmethod
    def validate(project,provider):
        if not isinstance(project,str) or not PROJECT_ID.fullmatch(project):
            raise ValueError('Invalid project')
        if not isinstance(provider.model_id,str) or not MODEL_ID.fullmatch(provider.model_id):
            raise ValueError('Model fingerprint required')
        if type(provider.dimensions) is not int or not 1<=provider.dimensions<=MAX_DIMENSIONS:
            raise ValueError('Invalid model dimensions')
    def state(self,c,project,provider,create=False):
        if not c.execute('SELECT 1 FROM projects WHERE slug=?',(project,)).fetchone():
            raise ValueError('Unknown project')
        row=c.execute('SELECT * FROM vector_models WHERE project=?',(project,)).fetchone()
        if row is None:
            if not create:return None
            generation=secrets.token_hex(16)
            c.execute('INSERT INTO vector_models VALUES (?,?,?,?)',(project,provider.model_id,provider.dimensions,generation))
            return generation
        if row['model_id']!=provider.model_id or row['dimensions']!=provider.dimensions:
            raise ValueError('Model changed; clear this project index before rebuilding')
        return row['generation']
    def status(self,project):
        if not isinstance(project,str) or not PROJECT_ID.fullmatch(project):
            raise ValueError('Invalid project')
        with self.store.db() as c:
            c.execute('BEGIN')
            if not c.execute('SELECT 1 FROM projects WHERE slug=?',(project,)).fetchone():raise ValueError('Unknown project')
            row=c.execute('SELECT model_id,dimensions FROM vector_models WHERE project=?',(project,)).fetchone()
            total=c.execute('SELECT COUNT(*) FROM entries WHERE project=?',(project,)).fetchone()[0]
            count=c.execute('SELECT COUNT(*) FROM entry_vectors WHERE project=?',(project,)).fetchone()[0]
            return {'project':project,'model':dict(row) if row else None,'indexed':count,'total':total,'limit':MAX_VECTORS}
    def clear(self,project):
        # Explicit project-local rebuild; cascades only derived vectors.
        self.status(project)
        with self.store.db() as c:
            c.execute('DELETE FROM vector_models WHERE project=?',(project,))
    def index_batch(self,project,provider,batch=MAX_BATCH):
        self.validate(project,provider)
        if type(batch) is not int or not 1<=batch<=MAX_BATCH:raise ValueError('Invalid batch size')
        with self.store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            generation=self.state(c,project,provider,create=True)
            count=c.execute('SELECT COUNT(*) FROM entry_vectors WHERE project=?',(project,)).fetchone()[0]
            rows=list(c.execute("""SELECT e.id,e.title,substr(e.body,1,?) AS body FROM entries e
                WHERE e.project=? AND NOT EXISTS(SELECT 1 FROM entry_vectors v WHERE v.entry_id=e.id)
                ORDER BY e.created DESC,e.id DESC LIMIT ?""",(MAX_TEXT_CHARS,project,max(0,min(batch,MAX_VECTORS-count)))))
        if not rows:return self.status(project)
        texts=[document_text(r['title'],r['body']) for r in rows]
        # Never hold a SQLite transaction while the model runs.
        vectors=provider.embed_documents(texts)
        if not isinstance(vectors,(list,tuple)) or len(vectors)!=len(rows):
            raise ValueError('Invalid embedding batch')
        packed=[pack_vector(v,provider.dimensions) for v in vectors]
        with self.store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if self.state(c,project,provider)!=generation:
                raise ValueError('Index changed during embedding; retry')
            count=c.execute('SELECT COUNT(*) FROM entry_vectors WHERE project=?',(project,)).fetchone()[0]
            for row,txt,blob in zip(rows,texts,packed):
                if count>=MAX_VECTORS:break
                current=c.execute('SELECT title,substr(body,1,?) AS body FROM entries WHERE id=? AND project=?',(MAX_TEXT_CHARS,row['id'],project)).fetchone()
                if current is None or document_text(current['title'],current['body'])!=txt:continue
                result=c.execute('INSERT OR IGNORE INTO entry_vectors VALUES (?,?,?,?)',(row['id'],project,digest(txt),blob))
                count+=result.rowcount
        return self.status(project)
    def search(self,project,provider,query,limit=20):
        self.validate(project,provider)
        if not isinstance(query,str) or not query.strip() or len(query)>MAX_QUERY_CHARS:
            raise ValueError('Invalid query')
        if type(limit) is not int or not 1<=limit<=20:raise ValueError('Invalid limit')
        with self.store.db() as c:
            generation=self.state(c,project,provider)
        if generation is None:return []
        vector=normalized(provider.embed_query(query),provider.dimensions)
        scores=[]
        with self.store.db() as c:
            c.execute('BEGIN')
            if self.state(c,project,provider)!=generation:
                raise ValueError('Index changed during embedding; retry')
            rows=c.execute("""SELECT v.entry_id,v.embedding FROM entry_vectors v
                JOIN entries e ON e.id=v.entry_id AND e.project=v.project
                WHERE v.project=? ORDER BY v.entry_id LIMIT ?""",(project,MAX_VECTORS+1))
            for i,row in enumerate(rows):
                if i>=MAX_VECTORS:raise ValueError('Vector index exceeds capacity')
                blob=row['embedding']
                if not isinstance(blob,bytes) or len(blob)!=4*provider.dimensions:
                    raise ValueError('Invalid stored vector; rebuild index')
                values=struct.unpack('<'+'f'*provider.dimensions,blob)
                if not all(math.isfinite(x) for x in values) or not 0.999<=math.sqrt(sum(x*x for x in values))<=1.001:
                    raise ValueError('Invalid stored vector; rebuild index')
                score=max(-1.0,min(1.0,sum(a*b for a,b in zip(vector,values))))
                scores.append((score,row['entry_id']))
            top=sorted(scores,key=lambda item:(-item[0],item[1]))[:limit]
            return [{'id':id,'score':score} for score,id in top]
