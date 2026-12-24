"""Opt-in local MiniLM ONNX provider; no imports of ML dependencies until constructed."""
import hashlib
from pathlib import Path
import threading
from vector_index import normalized, MAX_BATCH, MAX_TEXT_CHARS

REPOSITORY='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION='ae06c001a2546bef168b9bf8f570ccb1a16aaa27'
FILES={
    'model_qint8_arm64.onnx':'783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672',
    'tokenizer.json':'2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8',
}
DIMENSIONS=384
MAX_TOKENS=128
CONTRACT='minilm-mean-mask-l2-v1;max_tokens=128;dimensions=384;no_prefix'
def verify_files(directory):
    root=Path(directory)
    for name,expected in FILES.items():
        path=root/name
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):
                h.update(chunk)
        if h.hexdigest()!=expected:raise ValueError('Model file checksum mismatch: '+name)
    return root

class LocalMiniLM:
    dimensions=DIMENSIONS
    model_id=hashlib.sha256((CONTRACT+';'+REVISION+';'+';'.join(FILES.values())).encode('ascii')).hexdigest()
    def __init__(self,directory,threads=2):
        if type(threads) is not int or not 1<=threads<=4:raise ValueError('Invalid inference thread count')
        root=verify_files(directory)
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np=np
        self.lock=threading.Lock()
        self.tokenizer=Tokenizer.from_file(str(root/'tokenizer.json'))
        pad=self.tokenizer.token_to_id('<pad>')
        if pad is None:raise ValueError('Missing padding token')
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS,direction='right')
        self.tokenizer.enable_padding(pad_id=pad,pad_token='<pad>',direction='right')
        options=ort.SessionOptions()
        options.intra_op_num_threads=threads
        options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        self.session=ort.InferenceSession(str(root/'model_qint8_arm64.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
        self.inputs={x.name for x in self.session.get_inputs()}
        if not {'input_ids','attention_mask'}<=self.inputs or self.inputs-{'input_ids','attention_mask','token_type_ids'}:
            raise ValueError('Unsupported ONNX input contract')
        if 'last_hidden_state' not in {x.name for x in self.session.get_outputs()}:
            raise ValueError('Unsupported ONNX output contract')
    def embed_documents(self,texts):
        if not isinstance(texts,list) or not 1<=len(texts)<=MAX_BATCH or any(not isinstance(t,str) or not t.strip() or len(t)>MAX_TEXT_CHARS for t in texts):
            raise ValueError('Invalid inference batch')
        np=self.np
        # Run one item at a time: bound peak activation memory on small CPUs.
        with self.lock:
            out=[]
            for text in texts:
                encoding=self.tokenizer.encode(text)
                arrays={'input_ids':[encoding.ids],'attention_mask':[encoding.attention_mask],'token_type_ids':[encoding.type_ids]}
                inputs={k:np.asarray(arrays[k],dtype=np.int64) for k in self.inputs}
                hidden=self.session.run(['last_hidden_state'],inputs)[0]
                mask=inputs['attention_mask']
                if hidden.shape!=(1,mask.shape[1],self.dimensions) or not np.isfinite(hidden).all():
                    raise ValueError('Invalid model output')
                count=mask.sum()
                if count<=0:raise ValueError('Empty attention mask')
                pooled=(hidden*mask[:,:,None]).sum(axis=1)/count
                out.append(normalized(pooled[0].tolist(),self.dimensions))
            return out
    def embed_query(self,text):
        return self.embed_documents([text])[0]
