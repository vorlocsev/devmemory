"""Optional HA semantic service configuration; no downloads or model load on startup."""
import json
import platform
from pathlib import Path
from semantic_service import SemanticService

MODEL_PYTHON='/opt/devmemory-embeddings/bin/python'
MIN_FREE_MIB=768

def start_semantic(data,config_dir='/config',python_executable=MODEL_PYTHON):
    path=Path(data)/'options.json'
    try:
        if not path.exists():return None,'disabled'
        with path.open('rb') as stream:raw=stream.read(65537)
        if len(raw)>65536:raise ValueError()
        options=json.loads(raw)
        if not isinstance(options,dict):raise ValueError()
        enabled=options.get('semantic_enabled',False)
        if enabled is False:return None,'disabled'
        if enabled is not True:raise ValueError()
        if platform.machine().lower() not in ('aarch64','arm64'):
            return None,'unsupported_arch'
        directory=Path(config_dir)/'embeddings'
        if not Path(python_executable).is_file() or not all((directory/name).is_file() for name in ('model_qint8_arm64.onnx','tokenizer.json')):
            return None,'configuration_error'
        return SemanticService(data,directory,python_executable=python_executable,min_free_mib=MIN_FREE_MIB),'configured'
    except (OSError,ValueError,TypeError,RecursionError):
        return None,'configuration_error'
