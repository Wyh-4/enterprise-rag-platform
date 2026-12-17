# ============================================================
# 无人机法规 RAG 问答系统 - 容器镜像
# 构建： docker build -t rag-drone .
# 运行： docker compose up -d --build   （推荐，会自带 MySQL）
# 说明： 镜像内不含 .env；密钥与数据库口令由运行时环境变量注入
#
# 可选构建参数（国内网络拉不到基础镜像 / 装依赖慢时使用）：
#   --build-arg PYTHON_IMAGE=<镜像站>/library/python:3.12-slim
#   --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
# ============================================================
ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 先只拷贝依赖清单，让 pip 层可以被缓存复用
COPY requirements.txt ./
ARG PIP_INDEX_URL=""
RUN python -m pip install --upgrade pip \
    && if [ -n "$PIP_INDEX_URL" ]; then \
         pip install -r requirements.txt -i "$PIP_INDEX_URL"; \
       else \
         pip install -r requirements.txt; \
       fi

# 业务代码与数据
COPY rag/ ./rag/
COPY scripts/ ./scripts/
COPY sql/ ./sql/
COPY app.py ./
COPY xjy_corpus.txt ./
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# 以非 root 用户运行（顺便兜底把 CRLF 换行改成 LF，避免 entrypoint 报 $'\r' 错误）
RUN useradd --create-home --uid 10001 raguser \
    && sed -i 's/\r$//' /usr/local/bin/entrypoint.sh \
    && chown -R raguser:raguser /app \
    && chmod +x /usr/local/bin/entrypoint.sh
USER raguser

ENV HOME=/home/raguser \
    GRADIO_TEMP_DIR=/tmp/gradio \
    GRADIO_SERVER_NAME=0.0.0.0 \
    GRADIO_SERVER_PORT=7860 \
    AUTO_BUILD_INDEX=true

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request as u; raise SystemExit(0 if u.urlopen('http://127.0.0.1:7860/', timeout=5).status == 200 else 1)"

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python", "app.py"]
