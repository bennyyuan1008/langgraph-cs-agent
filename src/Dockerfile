FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# 预下载 Chroma 内置 embedding 模型（all-MiniLM-L6-v2），避免首次启动时下载
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction; DefaultEmbeddingFunction()" 2>/dev/null || true
COPY . .
EXPOSE 8000
CMD ["python", "-m", "api.main"]
