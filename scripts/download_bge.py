"""Download pinned public weights; no local documents are read or uploaded."""

import os
import hashlib
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    os.environ['HF_HOME'] = str(root / '.cache/huggingface')
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '60'
    revision = '5617a9f61b028005a4858fdac845db406aefb181'
    expected_hash = 'b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38'
    destination = root / '.cache/models/bge-m3'
    required = ['pytorch_model.bin', 'config.json', 'tokenizer.json', 'tokenizer_config.json',
                'sentencepiece.bpe.model', 'colbert_linear.pt', 'sparse_linear.pt']

    def verify_weights():
        digest = hashlib.sha256()
        with (destination / 'pytorch_model.bin').open('rb') as weights:
            while chunk := weights.read(1024 * 1024):
                digest.update(chunk)
        if digest.hexdigest() != expected_hash:
            raise RuntimeError('bge-m3 weight SHA-256 mismatch')

    if all((destination / name).exists() for name in required):
        verify_weights()
        (destination / 'revision.txt').write_text(revision, encoding='utf-8')
        print(f'Verified local bge-m3 cache: {destination}')
        return
    from huggingface_hub import snapshot_download
    snapshot_download('BAAI/bge-m3', revision=revision, local_dir=destination,
                      allow_patterns=['*.json', '*.pt', 'pytorch_model.bin', 'sentencepiece.bpe.model'],
                      max_workers=4)
    verify_weights()
    (destination / 'revision.txt').write_text(revision, encoding='utf-8')
    print(f'Model downloaded to {destination}; revision={revision}')


if __name__ == '__main__':
    main()
