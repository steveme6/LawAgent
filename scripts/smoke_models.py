"""Real service smoke check; run from the project root after filling .env."""

from time import perf_counter
import os

from app.origin_agent import OriginAgent
from app.faiss_embedding import FaissEmbeddings


def main():
    agent = OriginAgent(database_url=":memory:", config_url="unused")
    started = perf_counter()
    answer = agent.chain.invoke({"input": "请只回复：连接成功"})
    if not answer.strip():
        raise RuntimeError("Chat service returned an empty answer")
    print(f"Chat response ({perf_counter() - started:.2f}s): {answer}")

    started = perf_counter()
    store = FaissEmbeddings("unused", os.environ.get("FAISS_INDEX_DIR", "app/faiss_db"), "law_index")
    vector = store.embeddings.embed_query("不动产登记")
    if len(vector) != store.vectorstore.index.d:
        raise RuntimeError(f"Embedding dimension {len(vector)} != index dimension {store.vectorstore.index.d}")
    print(f"Embedding dimension matches: {len(vector)} ({perf_counter() - started:.2f}s)")
    print("This dimension check does not prove that the embedding model matches the original index.")


if __name__ == "__main__":
    main()
