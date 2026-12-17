"""对比实验：同一个索引，分别按「原行为」和「时效偏好」检索，比较资料年份。

要点：只加载一次索引（两个 RagPipeline 会各占一份 ~200MB，容易 OOM）。
"""
import sys

sys.path.insert(0, "/app")

from rag.config import Settings  # noqa: E402
from rag.pipeline import RagPipeline  # noqa: E402

QUESTION = "最近有哪些招聘公告"

settings = Settings.load()
pipeline = RagPipeline(settings)
retriever = pipeline.retriever          # 只加载这一次

augmented = pipeline._augment_query(QUESTION)

cases = [
    ("原行为（纯词法相关度）", QUESTION, 0),
    ("时效偏好（近 %d 年 + 年份拼入查询）" % settings.recent_years, augmented, settings.recent_years),
]

for label, query, years in cases:
    hits = retriever.search(
        query,
        top_k=settings.top_k,
        threshold=settings.score_threshold,
        prefer_recent_years=years,
    )
    print("=" * 64)
    print(label)
    print("检索词：%s" % query)
    print("-" * 64)
    for index, hit in enumerate(hits, start=1):
        print("%d. %-10s 分数=%.3f  《%s》" % (index, hit.date or "无日期", hit.score, hit.title[:32]))
    recent = sum(1 for h in hits if h.date and int(h.date[:4]) >= 2025)
    print("→ 2025 年及以后：%d / %d 条" % (recent, len(hits)))
