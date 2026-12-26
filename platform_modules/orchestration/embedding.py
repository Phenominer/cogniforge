"""Offline BGE adapter. Explicit installation is the only network operation."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data" / "bge"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
FILES = {
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "onnx/model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
}


def verified(path, expected):
    if not path.exists():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def install():
    from urllib.request import urlopen
    from shutil import copyfileobj
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        path = ROOT / Path(name).name
        if not verified(path, expected):
            tmp = path.with_suffix(".part")
            with urlopen(f"https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/{REVISION}/{name}",
                         timeout=120) as response, tmp.open("wb") as f:
                copyfileobj(response, f)
            if not verified(tmp, expected):
                raise ValueError("Unexpected BGE artifact")
            tmp.replace(path)


class BGE:
    version = "bge-small-en-v1.5-" + REVISION + "-cls-l2-384-catalog1"
    dimension = 384
    limit = 512

    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        for name, expected in FILES.items():
            if not verified(ROOT / Path(name).name, expected):
                raise ValueError("Install verified BGE weights")
        self.tokenizer = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tokenizer.truncation = None
        self.tokenizer.padding = None
        self.tokenizer = self.tokenizer.compile()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(str(ROOT / "model.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        if self.session.get_outputs()[0].shape[-1] != self.dimension:
            raise ValueError("Incompatible model")

    def count(self, text):
        return len(self.tokenizer.encode(text).ids)

    def encode(self, texts, query=False):
        import numpy as np
        prefix = "Represent this sentence for searching relevant passages: " if query else ""
        rows = [self.tokenizer.encode(prefix + t).ids for t in texts]
        width = max(map(len, rows))
        if width > self.limit:
            raise ValueError("Input exceeds BGE context")
        ids = np.zeros((len(rows), width), dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, row in enumerate(rows):
            ids[i, :len(row)] = row
            mask[i, :len(row)] = 1
        vectors = self.session.run(None, dict(input_ids=ids, attention_mask=mask,
                                               token_type_ids=np.zeros_like(ids)))[0][:, 0]
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).tolist()


if __name__ == "__main__":
    install()
