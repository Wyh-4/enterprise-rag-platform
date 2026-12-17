"""内存预算验收（NFR-PER-03）：demo 规模（≥5k 块）服务常驻内存 < 800MB。

做法：构建 5500 文本块的知识库（稀疏索引 + 稠密 float16 索引，mmap 加载），
执行 20 次混合检索后采样 RSS，输出报告 server/scripts/memcheck-report.json。

用法：python server/scripts/memcheck.py [--chunks 5500] [--report 路径]
退出码：0 = 达标；1 = 超标。
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import tempfile
import time
from pathlib import Path

# 独立运行时（python server/scripts/memcheck.py）：保证仓库根在导入路径
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

BUDGET_BYTES = 800 * 1024 * 1024

# 通用企业场景模板（每块 ~200 字符，可分词；模板×领域 组合出数千词汇）
_TEMPLATES = [
    "第{index}条 企业知识管理平台支持{field}模块的检索与问答，管理员可以在管理后台配置相关权限。",
    "产品手册记载：{field}服务需要在企业内网部署，数据存储于本地服务器并每日自动备份。",
    "管理制度规定，{field}相关操作必须由授权人员执行，并记录完整的审计日志以备核查。",
    "运维手册说明：{field}故障应先检查网络连通性，再检查服务进程状态与磁盘余量。",
    "培训材料指出，{field}流程分为需求确认、方案评审、实施交付三个阶段。",
    "接口文档描述：调用{field}前需携带访问令牌，超时时间建议设置为三十秒并配置重试策略。",
    "安全规范要求，{field}涉及的数据必须加密存储，密钥由部署环境注入且定期轮换。",
    "部署手册写明：{field}依赖的中间件需要至少四个核心与十六吉字节内存的服务器。",
    "测试报告显示，{field}在并发两百用户下响应时延中位数为一百二十毫秒。",
    "发布说明记录：本次版本为{field}新增了批量导入与进度通知能力。",
    "会议纪要明确，{field}项目由研发中心牵头，交付周期为六个迭代。",
    "客服手册提示：遇到{field}相关问题时，请先查阅知识库中的对应条目再提交工单。",
    "财务制度规定，{field}产生的费用需附发票并在五个工作日内完成报销申请。",
    "合规清单要求，{field}业务必须保留操作留痕，审计日志默认保存九十天。",
    "架构评审结论：{field}模块采用适配器模式，替换底层实现不需要改动调用方。",
    "性能基准表明，{field}索引构建采用流式扫描，内存占用与文档总量解耦。",
    "灾备预案约定，{field}数据每日零点全量备份，每周执行一次恢复演练。",
    "权限矩阵显示，{field}功能对编辑者开放，查看者仅具有只读权限。",
    "变更管理流程要求，{field}上线前必须经过评审并在测试环境验证通过。",
    "数据字典定义，{field}记录的主键为自增整数，时间字段统一存储协调世界时。",
    "接口约定：{field}端点支持分页参数，单页上限一百条并按创建时间倒序返回。",
    "监控告警规则：{field}队列积压超过阈值时向管理员推送通知并记录指标。",
    "隐私声明强调，{field}数据仅在企业内部使用，不向任何第三方提供。",
    "升级指南说明：{field}版本升级采用滚动发布，服务全程保持可用。",
    "故障案例记载：{field}模块曾因连接池耗尽导致超时，修复方案是增加重试上限。",
    "容量规划建议：{field}按每年三成增长预留存储与计算资源。",
    "代码规范要求，{field}模块的注释使用中文并解释设计决策而非复述代码。",
    "评审记录显示：{field}接口的幂等性由请求编号保证，重复提交返回相同结果。",
    "用户手册说明：{field}页面支持深色主题，快捷键列表见帮助中心。",
    "运维值班表规定，{field}系统的响应等级为一级，故障十五分钟内必须响应。",
    "供应商协议要求，{field}数据托管必须满足等保三级要求并出具检测报告。",
    "产品路线图显示，{field}将在下个季度支持多语言与离线模式。",
    "测试用例覆盖：{field}上传的空文件、超长文件名与伪造扩展名均被正确拒绝。",
    "审计报告结论：{field}操作的日志完整率百分之百，未发现越权访问。",
    "培训考核题目：{field}的检索结果融合采用加权倒数排名融合算法。",
    "办公指引提示：{field}文档请使用统一模板并署明编制人与生效日期。",
    "应急预案规定，{field}服务中断时优先切换备用实例并通知全员。",
    "竞品分析显示：{field}能力是平台的核心差异点，需要持续投入研发。",
    "法务意见指出，{field}相关的用户协议需明确数据所有权归属企业。",
    "会议通知：{field}专题评审定于周五下午在会议室进行，请提前准备材料。",
]
_FIELDS = [
    "文档上传", "混合检索", "权限控制", "流式问答", "审计日志",
    "向量嵌入", "关键词索引", "会话管理", "设备登录", "系统监控",
    "知识库", "用户管理", "统计报表", "数据备份", "恢复演练",
    "接口网关", "消息推送", "单点登录", "组织架构", "工单系统",
    "审批流程", "文件预览", "水印策略", "版本管理", "灰度发布",
    "容灾切换", "证书管理", "加密存储", "访问控制", "操作留痕",
    "敏感词过滤", "批量导入", "全文检索引擎", "自然语言处理", "图表可视化",
    "移动端适配", "离线缓存", "同步策略", "通知中心", "个人中心",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="内存预算实测（NFR-PER-03，<800MB）")
    parser.add_argument("--chunks", type=int, default=5500, help="文本块数量（≥5000）")
    parser.add_argument("--report", type=str,
                        default=str(Path(__file__).resolve().parent / "memcheck-report.json"))
    args = parser.parse_args()
    chunk_total = max(5000, args.chunks)

    data_dir = Path(tempfile.mkdtemp(prefix="rag-memcheck-"))
    os.environ["APP_DATA_DIR"] = str(data_dir / "data")
    os.environ["DATABASE_URL"] = ""
    os.environ["EMBEDDING_BASE_URL"] = ""

    from server.app.core.config import reset_settings_cache

    reset_settings_cache()
    from server.app.core.security import ensure_secrets
    from server.app.db.session import init_engine, run_migrations

    ensure_secrets()
    init_engine()
    run_migrations()

    from server.app.core import security
    from server.app.db.models import Chunk, Document, KnowledgeBase, User
    from server.app.db.session import SessionLocal
    from server.app.services.ingestion.chunking import content_hash

    # 1. 造数：5500 块（流式批量写入，content_hash 幂等）
    with SessionLocal() as session:
        user = User(username="memcheck", password_hash=security.hash_password("MemcheckPass1"))
        session.add(user)
        session.commit()
        kb = KnowledgeBase(name="内存实测知识库", owner_id=user.id)
        session.add(kb)
        session.commit()
        doc = Document(
            kb_id=kb.id, stored_name="demo.txt", original_name="demo.txt",
            file_kind="txt", mime_type="text/plain", file_size=0,
            sha256="0" * 64, status="ready", chunk_count=chunk_total,
            created_by=user.id,
        )
        session.add(doc)
        session.commit()
        batch = []
        for index in range(1, chunk_total + 1):
            template = _TEMPLATES[(index - 1) % len(_TEMPLATES)]
            field = _FIELDS[(index - 1) % len(_FIELDS)]
            text = template.format(index=index, field=field)
            batch.append(
                {
                    "kb_id": kb.id,
                    "doc_id": doc.id,
                    "chunk_index": index,
                    "content": text,
                    "content_hash": content_hash(text),
                    "heading_path": "[]",
                    "page": 0,
                }
            )
            if len(batch) >= 500:
                session.bulk_insert_mappings(Chunk, batch)
                session.commit()
                batch = []
        if batch:
            session.bulk_insert_mappings(Chunk, batch)
            session.commit()
        kb_id, _owner_id = kb.id, user.id

    # 2. 构建稀疏 + 稠密（float16）索引
    from server.app.services.indexing.builder import rebuild_all

    rebuild_all(kb)
    # 无嵌入服务时用合成向量补齐稠密索引（128 维 float16），验证 mmap 加载路径
    import numpy as np

    from server.app.core.paths import kb_dense_dir
    from server.app.services.indexing.dense import DenseIndex

    with SessionLocal() as session:
        chunk_ids = [
            row.id for row in session.query(Chunk).filter(Chunk.kb_id == kb_id).all()
        ]
    if not DenseIndex.exists(kb_dense_dir(kb_id)):
        rng = np.random.default_rng(0)
        synthetic = rng.standard_normal((len(chunk_ids), 128)).astype(np.float32)
        DenseIndex.build(chunk_ids, synthetic, model="synthetic-128d").save(kb_dense_dir(kb_id))
    gc.collect()

    # 3. mmap 加载并执行检索
    from server.app.core.paths import kb_index_dir
    from server.app.services.indexing.sparse import SparseIndex
    from server.app.services.retrieval.hybrid import HybridRetriever, RetrievalParams

    sparse = SparseIndex.load(kb_index_dir(kb_id), mmap=True)
    dense = DenseIndex.load(kb_dense_dir(kb_id), mmap=True)
    retriever = HybridRetriever(kb, sparse, dense, RetrievalParams(top_k=5, w_dense=0.0))
    queries = ["混合检索 权限控制", "数据备份 恢复演练", "设备登录 审计日志",
               "文档上传 流程", "系统监控 故障排查"]
    for _round_index in range(4):
        for query in queries:
            outcome = retriever.search(query, top_k=5)
            assert outcome.hits, f"检索无命中：{query}"
    gc.collect()

    # 4. 采样 RSS
    import psutil

    process = psutil.Process()
    rss = int(process.memory_info().rss)
    index_size = _dir_size(kb_index_dir(kb_id)) + _dir_size(kb_dense_dir(kb_id))

    report = {
        "chunks": chunk_total,
        "rss_bytes": rss,
        "rss_mb": round(rss / 1024 / 1024, 1),
        "budget_bytes": BUDGET_BYTES,
        "budget_mb": BUDGET_BYTES // 1024 // 1024,
        "pass": rss < BUDGET_BYTES,
        "index_size_bytes": index_size,
        "sparse_terms": sparse.n_terms,
        "dense_dim": dense.dim,
        "searches": 20,
        "sampled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "notes": "进程内实测：mmap 加载稀疏/稠密索引 + 20 次检索后采样 RSS",
    }
    Path(args.report).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"知识库 {chunk_total} 块：RSS = {report['rss_mb']} MB"
        f"（预算 {report['budget_mb']} MB，稀疏词表 {sparse.n_terms} 词，"
        f"稠密 {dense.dim} 维，索引落盘 {index_size // 1024 // 1024} MB）"
    )
    print(f"报告已写入：{args.report}")
    import shutil

    shutil.rmtree(data_dir, ignore_errors=True)  # 收尾清理（tempfile 残留）
    if not report["pass"]:
        print("FAIL：超过 800MB 内存预算")
        return 1
    print("PASS：内存预算达标（< 800MB）")
    return 0


def _dir_size(directory: Path) -> int:
    if not directory.exists():
        return 0
    return sum(path.stat().st_size for path in directory.glob("*") if path.is_file())


if __name__ == "__main__":
    sys.exit(main())
