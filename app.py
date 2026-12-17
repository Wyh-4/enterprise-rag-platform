"""兼容入口：`uvicorn app:app` 亦可用。

业务入口为 server/app/main.py（ARCHITECTURE.md §10.1）；本文件仅做转发，
便于旧启动方式与自检脚本引用，不包含任何业务逻辑。
"""

from server.app.main import app

__all__ = ["app"]
