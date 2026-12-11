简体中文|[English](./README.md)  
本项目提供了一个用于法律的智能体，可以提供知识问答，采用faiss向量检索以及langchain。

# 当前模型接入方式

当前研发配置采用 **本地 FlagEmbedding + BAAI/bge-m3**，生成使用百炼 `qwen-plus-2025-07-14`，显式关闭思考。原 nomic 索引保留；本地新索引独立存放。法规向量化不调用云端 embedding；将检索法条发送给百炼的端到端问答仍需遵守用户的数据外发授权。

本地依赖使用 Python 3.12（当前依赖范围为 3.12～3.13）、FlagEmbedding 1.3.5、Transformers 4.51.3、PyTorch 2.7.1 CUDA 12.8；CUDA 运行库随 PyTorch wheel 安装，仍需兼容的 NVIDIA 驱动。优先使用 `uv sync --locked --python 3.12`，PyTorch 的官方 CUDA 源已在 `pyproject.toml` 中显式指定。

本地模型准备与建库（不调用百炼、不上传法规正文）：

```powershell
.\.venv\Scripts\python.exe -m scripts.download_bge
# 在 .env 配置 EMBEDDING_BACKEND=flagembedding，以及 .env.example 中的本地参数
.\.venv\Scripts\python.exe -m scripts.rebuild_index --limit 100 --output app/faiss_db_bge_m3_smoke
# 小样本验证后，在独立目录构建全量索引；已完成的批次会缓存以便续建
.\.venv\Scripts\python.exe -m scripts.rebuild_index --output app/faiss_db_bge_m3
```

在线查询与建库均使用相同的本地权重、归一化方式和 1024 维 dense 向量；模型按进程缓存。默认 FP16、batch size 8、max length 8192。只计算 dense 输出，尚未启用 sparse 或 ColBERT。模型权重下载完后，本地推理启用 Hugging Face 离线模式。运行时的云端问答依然需要网络。

生成使用 OpenAI 兼容接口；embedding 可在本地 FlagEmbedding 和 OpenAI 兼容服务之间选择。连接通过项目根目录 `.env` 或进程环境变量配置，进程环境变量优先。运行链路和 `load_file.py` 不再读取旧 INI 文件中的模型地址；保留的 `config_url` 参数仅用于兼容现有调用。

1. 将 `.env.example` 复制为 `.env`。
2. 填写 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`，选择**非思考模型**。`BASE_URL` 填到服务的 API 根路径（例如 `/v1`），不要填写完整 `/chat/completions` 路径。
3. 分别填写 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY`、`EMBEDDING_MODEL`。现有索引来自 nomic-embed-text、维度为 768；模型或编码方式变更需重建索引，维度相同也不能混用。
4. 在项目根目录执行下列命令进行真实服务冒烟验证（会调用所配置的服务，可能产生费用）：

```powershell
.\.venv\Scripts\python.exe -m scripts.smoke_models
```

冒烟脚本检查一次普通回答、一次查询向量及维度一致性；不能代替检索质量和端到端问答验收。必须使用真实服务验证后，才能声称已支持该服务。

第 3 步的地址和密钥仅适用于 `EMBEDDING_BACKEND=openai`；当前本地 FlagEmbedding 后端无需 embedding API 密钥，使用 `.env.example` 的本地路径参数即可。`scripts.smoke_models` 会调用生成服务；只想检查本地 GPU 编码时运行 `.\.venv\Scripts\python.exe -m scripts.smoke_local_embeddings`。

百炼可通过 `LLM_EXTRA_BODY={"enable_thinking": false}` 显式关闭混合模型的思考模式；切换其他服务时按需移除该扩展参数。`EMBEDDING_DIMENSIONS` 和 `EMBEDDING_BATCH_SIZE` 分别设置维度与批量大小，例如 text-embedding-v4 使用 1024、10。使用 `FAISS_INDEX_DIR` 指向单独重建的索引目录，不覆盖原 nomic 索引。

原索引内含完整文档，可用于重新编码，无需先下载全部原始 JSON。`scripts/rebuild_index.py` 支持预检查、限制原文档数量、分批缓存和中断后重跑；超过 8000 UTF-8 字节的输入拆成 2000 字符、重叠 100 字符的块，并保留来源 ID。**实际重建会将语料正文发送到配置的 embedding 服务；必须先取得相应授权。** 目前用户未授权语料外发，尚未执行小样本或全量云端重建。

不调用 API 的预检查示例：

```powershell
.\.venv\Scripts\python.exe -m scripts.rebuild_index --output app/faiss_db_dashscope_v4_1024 --dry-run
```

启动本地应用：

```powershell
# 项目根目录，先按 uv.lock 安装依赖
uv sync --locked --python 3.12
.\.venv\Scripts\python.exe -m uvicorn web.backend.server:app --host 127.0.0.1 --port 8000
# 另开终端
cd web/frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1
```

访问 `http://127.0.0.1:5173/`，开发代理将 `/api` 转发到本机后端。生产静态部署需自行配置该转发。

切换到私有 Ollama 时，同样使用其 `/v1` 接口，模型 ID 改为服务器已安装的非思考模型，例如 `qwen2.5:72b`；未启用鉴权的 Ollama 可将 API_KEY 填为 `ollama`。两类服务地址互相独立，切换前确认服务器模型可用。Ollama 只兼容 OpenAI API 的部分功能，结构化输出和扩展参数仍需逐服务验证：[官方兼容说明](https://docs.ollama.com/api/openai-compatibility)。

模型接入回归测试（使用模拟响应，不访问远程服务）：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`.env` 已加入忽略规则，请不要提交真实密钥。私有部署的数据是否出域，还取决于 embedding、生成、日志及其他外部调用的完整配置。

# 原始快速使用说明

以下是原仓库的历史说明；当前 FlagEmbedding + 百炼配置请使用上文步骤，无需安装 Ollama。
在使用之前请本地安装好ollama  
并且拉取一个LLM模型，Embedding模型，在config目录下修改api地址，以及模型名称。  
## 使用uv（推荐）

---
1. 安装 uv  
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

2. 安装 git lfs 并拉取大文件  
```bash
git lfs install
git lfs pull
```

3. 运行项目  
```bash
uv run run.py
# 安装 nvm
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
# 重启 bash
nvm install
cd web/frontend
npm install
npm run dev
```
---

## 使用 Python

1. 安装 Python 3.12  
2. 安装依赖  
```bash
pip install -r requirements.txt
```
3. 运行项目
```bash
python run.py
# 安装 nvm
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
# 重启 bash
nvm install
cd web/frontend
npm install
npm run dev
```
