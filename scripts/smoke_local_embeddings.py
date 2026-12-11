"""Verify local GPU encoding without cloud API calls."""

import json
from pathlib import Path
from time import perf_counter

import numpy as np

from app.embeddings import create_embeddings, LocalBGEEmbeddings


def main():
    import torch
    embeddings = create_embeddings()
    if not isinstance(embeddings, LocalBGEEmbeddings):
        raise ValueError('This check requires EMBEDDING_BACKEND=flagembedding')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA is unavailable; refusing to silently benchmark on CPU')
    torch.cuda.reset_peak_memory_stats()
    started = perf_counter()
    vectors = np.asarray(embeddings.embed_documents([
        '这是用于验证本地向量化服务的测试句子。',
        '苹果是一种水果。',
    ]))
    torch.cuda.synchronize()
    cold_seconds = perf_counter() - started
    if vectors.shape != (2, 1024) or not np.isfinite(vectors).all():
        raise RuntimeError('Invalid local vector output')
    if not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=0.01):
        raise RuntimeError('Expected normalized vectors')
    started = perf_counter()
    query = np.asarray(embeddings.embed_query('苹果是一种水果。'))
    torch.cuda.synchronize()
    if int(np.argmax(vectors @ query)) != 1:
        raise RuntimeError('Identical text did not rank first')
    result = {'torch': torch.__version__, 'cuda_runtime': torch.version.cuda,
              'gpu': torch.cuda.get_device_name(), 'dimensions': 1024,
              'fp16': embeddings.use_fp16, 'cold_two_texts_seconds': round(cold_seconds, 3),
              'warm_query_seconds': round(perf_counter() - started, 3),
              'peak_allocated_mib': round(torch.cuda.max_memory_allocated() / 2**20, 1)}
    Path('.cache/local_embedding_check.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
