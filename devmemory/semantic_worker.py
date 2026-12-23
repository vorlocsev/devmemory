"""Internal local worker; fixed server-supplied data/model paths, stdin JSON."""
import argparse
import json
import sys
from semantic_service import SemanticService
from semantic_cli import execute
from local_minilm import LocalMiniLM

def main():
    if len(sys.argv)!=3:return 2
    try:
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:return 2
        payload=json.loads(raw)
        if not isinstance(payload,dict):return 2
        command=payload.pop('command',None)
        SemanticService.validate(command,payload)
        args=argparse.Namespace(command=command,data=sys.argv[1],model_dir=sys.argv[2],
            project=payload['project'],threads=2,batches=1,batch_size=16,
            query=payload.get('query',''),limit=payload.get('limit',10))
        value=execute(args)
        print(json.dumps(value,ensure_ascii=True,allow_nan=False))
        return 0
    except Exception as e:
        # The bridge exposes neither model path, journal text nor diagnostic traces.
        if isinstance(e,ValueError) and str(e)=='Another local model operation is active':return 3
        return 2
if __name__=='__main__':sys.exit(main())
