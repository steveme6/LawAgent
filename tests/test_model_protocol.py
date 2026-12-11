import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from langchain_openai import ChatOpenAI, OpenAIEmbeddings

from app.model_config import model_connection
from app.origin_agent import OriginAgent
from app.search_agent import SearchAgent
from main import MultipleAgent


class ModelProtocolTests(unittest.IsolatedAsyncioTestCase):
    def test_missing_configuration_names_only(self):
        with patch.dict("os.environ", {}, clear=True), patch("app.model_config.load_dotenv"):
            with self.assertRaisesRegex(ValueError, "LLM_BASE_URL, LLM_API_KEY, LLM_MODEL"):
                model_connection("LLM")

    def test_dashscope_parameters_and_document_split(self):
        from langchain_core.documents import Document
        from scripts.rebuild_index import prepare_documents
        environment = {'LLM_BASE_URL': 'https://example.test/v1', 'LLM_API_KEY': 'test',
                       'LLM_MODEL': 'qwen-plus', 'LLM_EXTRA_BODY': '{"enable_thinking": false}',
                       'EMBEDDING_BASE_URL': 'https://example.test/v1', 'EMBEDDING_API_KEY': 'test',
                       'EMBEDDING_MODEL': 'text-embedding-v4', 'EMBEDDING_DIMENSIONS': '1024',
                       'EMBEDDING_BATCH_SIZE': '10'}
        with patch.dict('os.environ', environment, clear=True), patch('app.model_config.load_dotenv'):
            self.assertEqual(model_connection('LLM')['extra_body'], {'enable_thinking': False})
            self.assertEqual(model_connection('EMBEDDING')['dimensions'], 1024)
            self.assertEqual(model_connection('EMBEDDING')['chunk_size'], 10)
        store = Mock()
        store.search.return_value = Document(page_content='甲' * 10000, metadata={'article_number': '第一条'})
        documents = prepare_documents(store, {0: 'source-id'}, None)
        self.assertGreater(len(documents), 1)
        self.assertEqual(documents[0][1].metadata['source_doc_id'], 'source-id')
        self.assertTrue(all(len(d.page_content.encode('utf-8')) <= 8000 for _, d in documents))
        reconstructed = documents[0][1].page_content + ''.join(d.page_content[100:] for _, d in documents[1:])
        self.assertEqual(reconstructed, '甲' * 10000)

    async def test_plain_chat_stream_and_text_embeddings(self):
        requests = []

        def respond(request):
            body = json.loads(request.content)
            requests.append((request.url.path, body))
            if request.url.path.endswith("/embeddings"):
                return httpx.Response(200, json={
                    "object": "list", "model": body["model"],
                    "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
                })
            if body.get("stream"):
                data = {"id": "test", "object": "chat.completion.chunk", "created": 0,
                        "model": body["model"], "choices": [
                            {"index": 0, "delta": {"role": "assistant", "content": "普通答案"},
                             "finish_reason": None}]}
                return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                      text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n")
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "created": 0,
                "model": body["model"], "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "普通答案"}}],
            })

        connection = {"base_url": "https://private.example/v1", "api_key": "test-key", "model": "test"}
        transport = httpx.MockTransport(respond)
        with httpx.Client(transport=transport) as client:
            async with httpx.AsyncClient(transport=transport) as async_client:
                def chat(**kwargs):
                    return ChatOpenAI(**kwargs, http_client=client, http_async_client=async_client)

                with patch("app.origin_agent.model_connection", return_value=connection), \
                        patch("app.origin_agent.ChatOpenAI", side_effect=chat):
                    agent = OriginAgent(database_url=":memory:", config_url="unused")
                self.assertEqual(await agent.chain.ainvoke({"input": "测试"}), "普通答案")
                chunks = [c async for c in agent.chain.astream({"input": "测试"})]
                self.assertEqual("".join(chunks), "普通答案")

                # Exercise the actual async SQLite history used by ask_agent.
                from app.embeddings import ROOT
                from langchain_core.runnables.history import RunnableWithMessageHistory
                (ROOT / '.cache').mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(dir=ROOT / '.cache') as directory:
                    self.assertTrue(Path(directory).resolve().is_relative_to(ROOT / '.cache'))
                    agent.database = str(Path(directory) / 'history.sqlite3')
                    history = agent.get_session_history('test-session')
                    agent.runnable_with_history = RunnableWithMessageHistory(agent.chain, lambda _: history)
                    try:
                        chunks = [c async for c in agent.ask_agent('带历史的测试')]
                        self.assertEqual(''.join(chunks), '普通答案')
                        self.assertEqual(len(await history.aget_messages()), 2)
                    finally:
                        await history.async_engine.dispose()

                # Exercise the actual application constructor without loading an index.
                from app.faiss_embedding import FaissEmbeddings

                def embeddings(**kwargs):
                    return OpenAIEmbeddings(**kwargs, http_client=client, http_async_client=async_client)

                with patch("app.embeddings.model_connection", return_value=connection), \
                        patch.dict('os.environ', {'EMBEDDING_BACKEND': 'openai'}), \
                        patch("app.embeddings.OpenAIEmbeddings", side_effect=embeddings), \
                        patch("app.faiss_embedding.FAISS.load_local", return_value=Mock()):
                    store = FaissEmbeddings("unused", "test-index", "law_index")
                self.assertEqual(store.embeddings.embed_query("中文法条"), [0.1, 0.2])

        self.assertEqual(requests[-1][0], "/v1/embeddings")
        self.assertEqual(requests[-1][1]["input"], ["中文法条"])
        self.assertEqual(requests[-1][1]["encoding_format"], "float")
        for path, body in requests[:-1]:
            self.assertEqual(path, "/v1/chat/completions")
            self.assertNotIn("think", body)
            self.assertNotIn("reasoning_effort", body)

    async def test_full_query_preserved_after_keyword_extraction(self):
        with patch("app.search_agent.FaissEmbeddings"), patch("app.search_agent.OriginAgent"):
            agent = SearchAgent("unused", "unused", "unused", "unused")
        chain = Mock()
        chain.ainvoke = AsyncMock(return_value="  民法典  ")
        agent.origin.return_chain.return_value = chain
        agent.embedding.research.return_value = []
        self.assertEqual(await agent.search("测试"), [[], []])
        self.assertEqual(agent.embedding.research.call_args.args[0], "测试")
        for output in ("nosearch", "  "):
            chain.ainvoke.return_value = output
            agent.embedding.research.reset_mock()
            self.assertEqual(await agent.search("测试"), [])
            agent.embedding.research.assert_not_called()

    async def test_summary_receives_plain_answer(self):
        async def answer(_):
            yield "正文答案"

        async def summary():
            yield "总结答案"

        with patch("main.OriginAgent") as origin, patch("main.SearchAgent") as search, \
                patch("main.AgentDB") as database, patch("main.FinalAgent") as final:
            search.return_value.search = AsyncMock(return_value=[
                ['evidence-0', 'evidence-1', 'evidence-2'],
                ['excluded-3', 'excluded-4', 'excluded-5'],
            ])
            database.return_value.select_query.return_value = []
            origin.return_value.ask_agent.side_effect = answer
            final.return_value.conclusion.side_effect = summary
            agent = MultipleAgent()
            output = "".join([chunk async for chunk in agent.run("测试", "test-session")])
            self.assertIn("正文答案", output)
            self.assertIn("总结答案", output)
            self.assertEqual(final.call_args.kwargs["last_result"], "正文答案")
            self.assertIn('evidence-2', agent.search_results)
            self.assertNotIn('excluded-3', agent.search_results)


if __name__ == "__main__":
    unittest.main()
