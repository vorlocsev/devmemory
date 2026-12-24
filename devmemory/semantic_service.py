"""Opt-in local semantic worker bridge; no ML imports in HTTP process."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading

SLUG=re.compile(r'[a-z0-9][a-z0-9_-]{0,63}\Z')
MAX_RESPONSE=512*1024
TIMEOUT=60

class SemanticBusy(Exception):pass
class SemanticUnavailable(Exception):pass
class SemanticMemoryLow(SemanticUnavailable):pass

def memory_headroom():
    """Best-effort Linux preflight, not a memory reservation or hard limit."""
    try:
        with open('/proc/meminfo',encoding='ascii') as stream:
            available=next(int(line.split()[1])*1024 for line in stream if line.startswith('MemAvailable:'))
        root=Path('/sys/fs/cgroup')
        for limit_path,usage_path in ((root/'memory.max',root/'memory.current'),
                (root/'memory/memory.limit_in_bytes',root/'memory/memory.usage_in_bytes')):
            if limit_path.exists():
                raw=limit_path.read_text(encoding='ascii').strip()
                if raw!='max':
                    available=min(available,max(0,int(raw)-int(usage_path.read_text(encoding='ascii').strip())))
        return available
    except (OSError,ValueError,StopIteration,IndexError):
        return 0

class SemanticService:
    def __init__(self,data,model_dir,*,python_executable=None,min_free_mib=0):
        self.data=Path(data).resolve()
        self.model_dir=Path(model_dir).resolve()
        self.python_executable=str(python_executable or sys.executable)
        self.min_free_mib=min_free_mib
        self.slot=threading.BoundedSemaphore(1)
    @staticmethod
    def validate(command,body):
        if not isinstance(body,dict):raise ValueError('Object required')
        required={'project','query'} if command=='search' else {'project'}
        allowed=required|({'limit'} if command=='search' else set())
        if command not in ('status','index','search') or not required<=set(body)<=allowed:
            raise ValueError('Invalid semantic operation fields')
        p=body['project']
        if not isinstance(p,str) or not SLUG.fullmatch(p):raise ValueError('Invalid project')
        if command=='search':
            q=body['query']; limit=body.get('limit',10)
            if not isinstance(q,str) or not q.strip() or len(q)>500:raise ValueError('Invalid query')
            if type(limit) is not int or not 1<=limit<=20:raise ValueError('Invalid limit')
    def run(self,command,body):
        self.validate(command,body)
        if not self.slot.acquire(blocking=False):raise SemanticBusy()
        try:
            if command!='status' and self.min_free_mib and memory_headroom()<self.min_free_mib*1024*1024:
                raise SemanticMemoryLow()
            script=Path(__file__).resolve().with_name('semantic_worker.py')
            # No client-controlled executable, path, CLI flags or environment secrets.
            # Query text is passed via stdin, not the process command line.
            payload=json.dumps(dict(body,command=command),ensure_ascii=True)
            env={k:os.environ[k] for k in ('PATH','LANG','LC_ALL','SYSTEMROOT','TMPDIR') if k in os.environ}
            env['PYTHONDONTWRITEBYTECODE']='1'
            try:
                result=subprocess.run([self.python_executable,str(script),str(self.data),str(self.model_dir)],
                    input=payload.encode('utf-8'),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    env=env,timeout=TIMEOUT,check=False)
            except (OSError,subprocess.TimeoutExpired) as e:raise SemanticUnavailable() from e
            if result.returncode==3:raise SemanticBusy()
            if result.returncode!=0 or len(result.stdout)>MAX_RESPONSE:raise SemanticUnavailable()
            try: value=json.loads(result.stdout)
            except (ValueError,UnicodeError,RecursionError) as e:raise SemanticUnavailable() from e
            if not isinstance(value,dict) or value.get('project')!=body['project']:raise SemanticUnavailable()
            if command=='search':
                rows=value.get('rows')
                if not isinstance(rows,list) or len(rows)>body.get('limit',10) or any(not isinstance(r,dict) or r.get('project')!=body['project'] for r in rows):
                    raise SemanticUnavailable()
            return value
        finally:self.slot.release()
