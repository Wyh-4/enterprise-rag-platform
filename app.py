"""Gradio Web 界面入口。

启动：python app.py         （推荐用 run.bat / run.sh，会先激活虚拟环境）
自检：python scripts/check.py
"""

from __future__ import annotations

import logging
import os
import sys

from rag import accounts, sessions
from rag.config import get_settings, setup_logging
from rag.ui import CUSTOM_CSS, _build_theme, build_demo, get_pipeline

logger = logging.getLogger(__name__)


def main() -> int:
    setup_logging()
    settings = get_settings()

    # 启动前做最小校验：密钥缺失或知识库为空时给出明确指引
    try:
        settings.require_api_key()
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 1

    try:
        # 账号相关表与知识库表分离，幂等创建，不影响已有数据
        accounts.ensure_account_schema(settings)
        # 启动时校验本地 session 文件：清理过期、损坏及用户已删除/禁用的会话
        sessions.purge_invalid(settings)
        size = get_pipeline(settings).warm_up()
        logger.info("知识库就绪，共 %d 个文本块。", size)
    except Exception as exc:  # noqa: BLE001 - 启动阶段统一给出可读提示
        logger.error("启动失败：%s", exc)
        return 1

    logger.info(
        "启动 Web 界面：http://%s:%s", settings.server_name, settings.server_port
    )
    # 部署在 nginx 子路径（如 /rag/）时必须告诉 Gradio 前缀，
    # 否则前端请求的资源地址会缺少前缀而 404。
    root_path = (os.getenv("GRADIO_ROOT_PATH") or "").rstrip("/") or None
    # Gradio 6 起 css / theme 已从 Blocks() 移到 launch()，必须在这里传
    build_demo().launch(
        server_name=settings.server_name,
        server_port=settings.server_port,
        share=settings.share,
        show_error=True,
        root_path=root_path,
        css=CUSTOM_CSS,
        theme=_build_theme(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())