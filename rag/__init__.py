"""无人机法规 RAG 问答系统。

包内模块：
    config      环境变量与全局配置
    text_utils  文本清洗、分句、分块、分词
    db          MySQL 连接与读写
    accounts    账号、个人知识库片段、对话历史（按用户隔离）
    retriever   BM25 + TF-IDF 混合检索
    llm         大模型 API 调用
    pipeline    检索增强问答主流程
    ui          Gradio 界面（登录 + 问答 + 数据管理）
"""

from .config import Settings, get_settings

__all__ = ["Settings", "get_settings", "__version__"]
__version__ = "2.0.0"
