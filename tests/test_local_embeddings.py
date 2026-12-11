import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.embeddings import LocalBGEEmbeddings, create_embeddings


class LocalEmbeddingTests(unittest.TestCase):
    def test_local_backend_never_constructs_remote_client(self):
        with patch('app.embeddings.Path.exists', return_value=True):
            model = Mock()
            model.encode.return_value = {'dense_vecs': np.zeros((2, 1024), dtype=np.float32)}
            with patch.dict('os.environ', {'EMBEDDING_BACKEND': 'flagembedding',
                            'EMBEDDING_MODEL_PATH': '.cache/test-model', 'EMBEDDING_BATCH_SIZE': '2'}), \
                    patch('app.embeddings.OpenAIEmbeddings') as remote, \
                    patch('app.embeddings._load_local_model', return_value=model):
                embeddings = create_embeddings()
                self.assertIsInstance(embeddings, LocalBGEEmbeddings)
                self.assertEqual(len(embeddings.embed_documents(['甲', '乙'])), 2)
                model.encode.assert_called_once_with(['甲', '乙'], batch_size=2, max_length=8192,
                    return_dense=True, return_sparse=False, return_colbert_vecs=False)
                self.assertEqual(embeddings.embed_documents([]), [])
                remote.assert_not_called()

    def test_missing_weights_fail_locally(self):
        with patch('app.embeddings.Path.exists', return_value=False):
            with self.assertRaisesRegex(ValueError, 'Download BAAI/bge-m3'):
                LocalBGEEmbeddings()
