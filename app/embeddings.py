"""Embedding backends used by indexing and online retrieval."""

from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

from app.model_config import model_connection

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _load_local_model(path: str, device: str, use_fp16: bool):
    # Inference uses downloaded weights only; never send documents to a model hub.
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    from FlagEmbedding import BGEM3FlagModel
    return BGEM3FlagModel(path, devices=[device], use_fp16=use_fp16,
                         normalize_embeddings=True)


class LocalBGEEmbeddings(Embeddings):
    dimensions = 1024

    def __init__(self):
        path = Path(os.environ.get('EMBEDDING_MODEL_PATH', '.cache/models/bge-m3'))
        self.model_path = (ROOT / path).resolve()
        if not (self.model_path / 'config.json').exists():
            raise ValueError('Download BAAI/bge-m3 to EMBEDDING_MODEL_PATH before local inference')
        self.device = os.environ.get('EMBEDDING_DEVICE', 'cuda:0')
        self.use_fp16 = os.environ.get('EMBEDDING_USE_FP16', 'true').lower() == 'true'
        self.batch_size = int(os.environ.get('EMBEDDING_BATCH_SIZE', '8'))
        self.max_length = int(os.environ.get('EMBEDDING_MAX_LENGTH', '8192'))
        if self.batch_size <= 0 or not 1 <= self.max_length <= 8192:
            raise ValueError('Invalid local embedding batch size or max length')

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = _load_local_model(str(self.model_path), self.device, self.use_fp16)
        result = model.encode(texts, batch_size=self.batch_size, max_length=self.max_length,
                              return_dense=True, return_sparse=False, return_colbert_vecs=False)
        return result['dense_vecs'].tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def create_embeddings():
    load_dotenv(ROOT / '.env')
    backend = os.environ.get('EMBEDDING_BACKEND', 'openai')
    if backend == 'flagembedding':
        return LocalBGEEmbeddings()
    if backend != 'openai':
        raise ValueError('EMBEDDING_BACKEND must be openai or flagembedding')
    return OpenAIEmbeddings(**model_connection('EMBEDDING'), check_embedding_ctx_length=False,
                            model_kwargs={'encoding_format': 'float'}, timeout=60, max_retries=2)
