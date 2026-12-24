"""Explicit Linux local developer CLI. No server API or automatic model download."""
import argparse
import contextlib
import json
from pathlib import Path
import sys
from server import Store
from vector_index import VectorIndex, MAX_BATCH, MAX_QUERY_CHARS, PROJECT_ID
from local_minilm import LocalMiniLM
from semantic_search import fuse

@contextlib.contextmanager
def model_slot(data):
    # All CLI operations share a nonblocking Linux lock per data directory.
    # This is not a process memory limit or a lock for arbitrary provider users.
    import fcntl
    with (data/'.devmemory-model.lock').open('a+b') as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as e:raise ValueError('Another local model operation is active') from e
        yield

def execute(args,provider_factory=LocalMiniLM):
    data=Path(args.data)
    db=data/'memory.sqlite3'
    if not db.is_file():raise ValueError('Existing memory.sqlite3 required')
    if not PROJECT_ID.fullmatch(args.project):raise ValueError('Invalid project')
    with model_slot(data):
        store=Store(db)
        # Reject unknown project before allocating the model.
        if not any(r['slug']==args.project for r in store.projects()):
            raise ValueError('Unknown project')
        index=VectorIndex(store)
        if args.command=='status':return index.status(args.project)
        if args.command=='clear':
            if not args.confirm:raise ValueError('Explicit --confirm required to clear derived vectors')
            index.clear(args.project)
            return index.status(args.project)
        if args.command=='search' and (not args.query.strip() or len(args.query)>MAX_QUERY_CHARS):
            raise ValueError('Invalid query')
        provider=provider_factory(args.model_dir,threads=args.threads)
        if args.command=='index':
            state=index.status(args.project)
            for _ in range(args.batches):
                after=index.index_batch(args.project,provider,args.batch_size)
                if after['indexed']==state['indexed']:return after
                state=after
                if state['indexed']>=min(state['total'],state['limit']):break
            return state
        return fuse(store,index,args.project,provider,args.query,args.limit)

def bounded_int(low,high):
    def convert(raw):
        value=int(raw)
        if not low<=value<=high:raise argparse.ArgumentTypeError(f'Expected {low}..{high}')
        return value
    return convert

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',required=True)
    p.add_argument('--project',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('status')
    sub.add_parser('clear').add_argument('--confirm',action='store_true')
    for command in ('index','search'):
        cmd=sub.add_parser(command)
        cmd.add_argument('--model-dir',required=True)
        cmd.add_argument('--threads',type=bounded_int(1,4),default=2)
        if command=='index':
            cmd.add_argument('--batch-size',type=bounded_int(1,MAX_BATCH),default=MAX_BATCH)
            cmd.add_argument('--batches',type=bounded_int(1,16),default=1)
        else:
            cmd.add_argument('--query',required=True)
            cmd.add_argument('--limit',type=bounded_int(1,20),default=10)
    return p

def main():
    args=parser().parse_args()
    try:result=execute(args)
    except (OSError,ValueError,ImportError) as e:
        print('Local model operation failed: '+str(e),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0
if __name__=='__main__':sys.exit(main())
