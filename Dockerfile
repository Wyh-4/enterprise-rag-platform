# ============================================================
# 企业知识库平台 - 服务端镜像（FastAPI + web/dist 同源托管）
#
# 构建（在仓库根目录）：
#   docker compose build app
#   国内网络：docker compose build --build-arg PYTHON_IMAGE=docker.1panel.live/library/python:3.13-slim \
#                                   --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
#
# 说明：
#   - 镜像内不含任何密钥；.env 由运行时环境变量注入（SECURITY.md §9）；
#   - web/dist 由 t4 构建产出，构建镜像时拷贝进 server/static 同源托管；
#   - 以非 root 用户运行；数据目录 /app/data 由 compose 挂载。
# ============================================================
ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE} AS base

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
       fi \
    # OCR 依赖 rapidocr-onnxruntime 默认带 opencv-python（GUI 版），slim 镜像缺 libxcb/libGL 系统库；
    # 换成 opencv-python-headless（同名 cv2 API，无 GUI 依赖），保证扫描件 OCR 在容器内可用
    && pip uninstall -y opencv-python \
    && pip install opencv-python-headless \
    && python -c "import cv2; import rapidocr_onnxruntime; print('OCR 依赖就绪')"

# 业务代码与前端产物（web/dist 同源托管 → server/static）
COPY server/ ./server/
COPY web/dist/ ./server/static/
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

# 应用以非 root 用户（uid 10001）运行；入口脚本先以 root 修正数据卷属主再降权（见 docker/entrypoint.sh）
RUN useradd --create-home --uid 10001 raguser \
    && sed -i 's/\r$//' /usr/local/bin/entrypoint.sh \
    && chown -R raguser:raguser /app \
    && chmod +x /usr/local/bin/entrypoint.sh

ENV HOME=/home/raguser \
    DATA_DIR=/app/data \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request as u; raise SystemExit(0 if u.urlopen('http://127.0.0.1:8000/api/health', timeout=5).status == 200 else 1)"

# 多 worker（与 WORKERS 环境变量联动，默认 4；内存紧张可调低）
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["sh", "-c", "python -m uvicorn server.app.main:app --host ${APP_HOST:-0.0.0.0} --port ${APP_PORT:-8000} --workers ${WORKERS:-4}"]
