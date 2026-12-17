"""按命令行参数提问一次，打印检索命中与最终回答（用于人工核对回答质量）。"""
import sys

sys.path.insert(0, "/app")

from rag.pipeline import RagPipeline  # noqa: E402

QUESTION = sys.argv[1] if len(sys.argv) > 1 else "谁是理事长"

pipeline = RagPipeline()
pipeline.warm_up()

print("问题：%s" % QUESTION)
print("--- 检索命中 ---")
for index, hit in enumerate(pipeline.retrieve(QUESTION), start=1):
    print("%d. %-10s 分数=%.3f  《%s》" % (index, hit.date or "无日期", hit.score, hit.title[:36]))
    print("   片段：%s" % hit.snippet(90))

print("--- 模型回答 ---")
answer = ""
for piece in pipeline.answer_stream(QUESTION):
    answer = piece
print(answer)
