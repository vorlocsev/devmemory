import hashlib,tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_minilm import LocalMiniLM,verify_files

class LocalModelTests(unittest.TestCase):
    def test_hash_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'model').write_bytes(b'fixture')
            with patch('local_minilm.FILES',{'model':hashlib.sha256(b'fixture').hexdigest()}):
                self.assertEqual(verify_files(root),root)
                (root/'model').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):verify_files(root)
    def test_no_model_is_not_required_at_import(self):
        self.assertEqual(LocalMiniLM.dimensions,384)
        self.assertEqual(len(LocalMiniLM.model_id),64)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):LocalMiniLM(tmp)
    def test_thread_limit(self):
        with self.assertRaises(ValueError):LocalMiniLM('.',threads=0)
