"""Validate the completed local index and a fixed retrieval case; no cloud calls."""

import json
import os
from pathlib import Path
import sqlite3
from time import perf_counter

from dotenv import load_dotenv
import faiss
import numpy as np

from app.embeddings import ROOT
from app.faiss_embedding import FaissEmbeddings


def main():
    load_dotenv(ROOT / '.env')
    directory = Path(os.environ.get('FAISS_INDEX_DIR', 'app/faiss_db_bge_m3'))
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('backend') != 'flagembedding':
        raise ValueError('Expected a locally built FlagEmbedding index')
    started = perf_counter()
    store = FaissEmbeddings('unused', str(directory), 'law_index')
    index = store.vectorstore.index
    index_load_seconds = perf_counter() - started
    mapping = store.vectorstore.index_to_docstore_id
    if index.ntotal != manifest['chunks'] or index.d != manifest['dimensions']:
        raise RuntimeError('Index count or dimensions do not match the manifest')
    if len(mapping) != index.ntotal or len(set(mapping.values())) != index.ntotal:
        raise RuntimeError('Index mapping has missing or duplicate IDs')
    if index.metric_type != faiss.METRIC_L2:
        raise RuntimeError('Expected squared L2 distance for normalized dense vectors')
    docs = [store.vectorstore.docstore.search(mapping[i]) for i in range(index.ntotal)]
    sources = {doc.metadata['source_doc_id'] for doc in docs}
    if len(sources) != manifest['source_documents']:
        raise RuntimeError('Source document coverage does not match the manifest')
    with sqlite3.connect(directory / 'vectors.sqlite3') as cache:
        cached = cache.execute('SELECT COUNT(*) FROM vectors').fetchone()[0]
    if cached != index.ntotal:
        raise RuntimeError('Checkpoint cache count differs from index count')
    norm_min, norm_max = float('inf'), 0.0
    for offset in range(0, index.ntotal, 10000):
        vectors = index.reconstruct_n(offset, min(10000, index.ntotal - offset))
        if not np.isfinite(vectors).all():
            raise RuntimeError('Index contains non-finite values')
        norms = np.linalg.norm(vectors, axis=1)
        norm_min, norm_max = min(norm_min, float(norms.min())), max(norm_max, float(norms.max()))
    if norm_min < 0.98 or norm_max > 1.02:
        raise RuntimeError('Expected approximately unit-length vectors')
    question = '金融机构国有股权董事在审议议案时应考虑哪些因素？'
    store.research(question, k=3)  # Warm up the local model separately from timing.
    started = perf_counter()
    hits = store.research(question, k=3)
    result = {'source_documents': len(sources), 'chunks': index.ntotal, 'dimensions': index.d,
              'cached_vectors': cached, 'empty_chunks': sum(not d.page_content.strip() for d in docs),
              'norm_min': norm_min, 'norm_max': norm_max,
              'index_load_seconds': round(index_load_seconds, 3),
              'single_warm_retrieval_seconds': round(perf_counter() - started, 3),
              'question': question, 'hits': [{'score': float(score), 'law_name': doc.metadata.get('law_name'),
                    'article_number': doc.metadata.get('article_number')} for doc, score in hits]}
    Path('.cache/full_index_validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
