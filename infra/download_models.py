"""Download the ONNX embedding + reranker models into MODEL_CACHE_DIR at image build time (see Dockerfile.api)."""

import os

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

cache = os.environ.get("MODEL_CACHE_DIR", "/app/models")
TextEmbedding(os.environ.get("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"), cache_dir=cache)
TextCrossEncoder(os.environ.get("RERANKER_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2"), cache_dir=cache)
print(f"models cached in {cache}")
