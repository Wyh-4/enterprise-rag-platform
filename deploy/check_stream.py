"""流式输出验收脚本：跑一遍 answer_stream，统计首字延迟与总耗时。

用法（容器内）：python /app/deploy/check_stream.py
"""
import sys
import time

sys.path.insert(0, "/app")

from rag.pipeline import RagPipeline  # noqa: E402

QUESTION = "学校有哪些招聘公告"

pipeline = RagPipeline()
pipeline.warm_up()                      # 先把索引加载掉，避免计入首字延迟

print("问题：%s" % QUESTION)
started = time.perf_counter()
first_at = None
chunks = 0
text = ""

for piece in pipeline.answer_stream(QUESTION):
    chunks += 1
    if first_at is None:
        first_at = time.perf_counter() - started
        print("首字延迟：%.2f s" % first_at)
    text = piece

total = time.perf_counter() - started
print("分片数：%d" % chunks)
print("总耗时：%.2f s" % total)
print("最终长度：%d 字" % len(text))
print("---- 开头 120 字 ----")
print(text[:120])
print("---- 结尾 200 字（应含参考来源）----")
print(text[-200:])
