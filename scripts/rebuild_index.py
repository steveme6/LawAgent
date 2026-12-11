"""Re-embed the trusted original corpus into a separate, resumable index."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import pickle
import sqlite3
from time import perf_counter

import faiss
import numpy as np
from langchain_community.docstore import InMemoryDocstore
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.model_config import model_connection
from app.embeddings import create_embeddings, ROOT
from dotenv import load_dotenv


def prepare_documents(store, mapping, limit):
    splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=100)
    documents = []
    for position in sorted(mapping)[:limit]:
        uid = mapping[position]
        source = store.search(uid)
        # Keep normal articles intact; bound long inputs before calling the service.
        parts = splitter.split_text(source.page_content) if len(source.page_content.encode('utf-8')) > 8000 else [source.page_content]
        for number, text in enumerate(parts):
            metadata = {**source.metadata, "source_doc_id": uid, "part_number": number}
            documents.append((f"{uid}:{number}", Document(page_content=text, metadata=metadata)))
    return documents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, help='Source document count; omit for the full corpus')
    parser.add_argument('--output', required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        parser.error('--limit must be positive')
    source_path = Path('app/faiss_db/law_index.pkl')
    output = Path(args.output).resolve()
    if output == source_path.parent.resolve():
        parser.error('Output must differ from the original index directory')
    # This pickle was downloaded from the original repository and checksum-verified.
    store, mapping = pickle.loads(source_path.read_bytes())
    documents = prepare_documents(store, mapping, args.limit)
    load_dotenv(ROOT / '.env')
    backend = os.environ.get('EMBEDDING_BACKEND', 'openai')
    if backend == 'flagembedding':
        model_path = ROOT / os.environ.get('EMBEDDING_MODEL_PATH', '.cache/models/bge-m3')
        connection = {'model': 'BAAI/bge-m3', 'base_url': 'local', 'dimensions': 1024,
                      'chunk_size': int(os.environ.get('EMBEDDING_BATCH_SIZE', '8'))}
    else:
        connection = model_connection('EMBEDDING')
    manifest = {
        'backend': backend,
        'model': connection['model'], 'base_url': connection['base_url'],
        'dimensions': connection.get('dimensions'),
        'source_sha256': hashlib.sha256(source_path.read_bytes()).hexdigest(),
        'source_documents': min(args.limit or len(mapping), len(mapping)),
        'chunks': len(documents), 'characters': sum(len(d.page_content) for _, d in documents),
        'utf8_bytes': sum(len(d.page_content.encode('utf-8')) for _, d in documents),
        'long_input_policy': 'over 8000 UTF-8 bytes: split to 2000 characters, overlap 100',
    }
    if backend == 'flagembedding':
        manifest['revision'] = (model_path / 'revision.txt').read_text().strip()
        manifest['max_length'] = int(os.environ.get('EMBEDDING_MAX_LENGTH', '8192'))
        manifest['fp16'] = os.environ.get('EMBEDDING_USE_FP16', 'true').lower() == 'true'
        manifest['normalize_embeddings'] = True
    print(json.dumps(manifest), flush=True)
    if args.dry_run:
        return
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / 'manifest.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding='utf-8')) != manifest:
        raise ValueError('Existing output belongs to a different build; select a new directory')
    if not manifest_path.exists() and (output / 'law_index.faiss').exists():
        raise ValueError('Refusing to overwrite an index without matching provenance')
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    embeddings = create_embeddings()
    batch_size = connection.get('chunk_size', 10)
    started = perf_counter()
    new_tokens = 0
    with sqlite3.connect(output / 'vectors.sqlite3') as cache:
        cache.execute('CREATE TABLE IF NOT EXISTS vectors (id TEXT PRIMARY KEY, vector BLOB NOT NULL)')
        for offset in range(0, len(documents), batch_size):
            batch = [(uid, doc) for uid, doc in documents[offset:offset + batch_size]
                     if cache.execute('SELECT 1 FROM vectors WHERE id=?', (uid,)).fetchone() is None]
            if not batch:
                continue
            if backend == 'flagembedding':
                vectors = embeddings.embed_documents([doc.page_content for _, doc in batch])
            else:
                options = {'dimensions': embeddings.dimensions} if embeddings.dimensions else {}
                response = embeddings.client.create(model=embeddings.model,
                    input=[doc.page_content for _, doc in batch], encoding_format='float', **options)
                ordered = sorted(response.data, key=lambda item: item.index)
                if [v.index for v in ordered] != list(range(len(batch))):
                    raise RuntimeError('Embedding response order mismatch')
                vectors = [item.embedding for item in ordered]
                new_tokens += response.usage.total_tokens
            if len(vectors) != len(batch):
                raise RuntimeError('Embedding response count mismatch')
            for (uid, _), values in zip(batch, vectors):
                vector = np.asarray(values, dtype=np.float32)
                if vector.ndim != 1 or not np.isfinite(vector).all() or (embeddings.dimensions and len(vector) != embeddings.dimensions):
                    raise RuntimeError('Invalid embedding vector')
                cache.execute('INSERT INTO vectors VALUES (?, ?)', (uid, vector.tobytes()))
            cache.commit()
            if offset % (batch_size * 50) == 0 or offset + batch_size >= len(documents):
                print(f'Embedded {min(offset + batch_size, len(documents))}/{len(documents)}; new_tokens={new_tokens}', flush=True)
        vectors = np.stack([np.frombuffer(cache.execute('SELECT vector FROM vectors WHERE id=?', (uid,)).fetchone()[0], dtype=np.float32) for uid, _ in documents])
    index = faiss.IndexFlatL2(vectors.shape[1])
    index.add(vectors)
    vectorstore = FAISS(embeddings, index, InMemoryDocstore(dict(documents)),
                        {i: uid for i, (uid, _) in enumerate(documents)})
    vectorstore.save_local(str(output), index_name='law_index')
    result = {'chunks': index.ntotal, 'dimensions': index.d, 'new_tokens': new_tokens,
              'seconds': round(perf_counter() - started, 3)}
    (output / 'build_result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
