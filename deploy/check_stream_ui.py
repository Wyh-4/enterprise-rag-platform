"""验证 Gradio 传输层的流式：用 gradio_client 打真实接口，统计首块到达时间。"""
import sys
import time

sys.path.insert(0, "/app")

from gradio_client import Client  # noqa: E402

from rag import accounts, sessions, ui  # noqa: E402
from rag.config import get_settings  # noqa: E402

USER = "streamtest"
PWD = "streamtest123"

settings = get_settings()

# 1. 准备一个可用的账号与会话
print(ui._register(USER, PWD, PWD))
user = accounts.get_user_by_username(settings, USER)
if user is None:
    raise SystemExit("账号创建失败")
token = sessions.create_session(
    {"id": user["id"], "username": user["username"], "role": user.get("role", "user")}
)
state = {"token": token, "id": user["id"], "username": user["username"], "role": user.get("role", "user")}
print("会话令牌已生成：%s…" % token[:8])

# 2. 找到 chat 端点
client = Client("http://127.0.0.1:7860", verbose=False)
dump = client.view_api(return_format="dict")
api_names = [n for n in (dump.get("named_endpoints") or {}) if "chat" in n.lower()]
print("候选端点：", api_names)
if not api_names:
    print("未找到 chat 端点，全部端点：", list((dump.get("named_endpoints") or {}).keys()))
    raise SystemExit(1)

api_name = api_names[0]
print("使用端点：%s" % api_name)

# 3. 调用并统计每个分片到达时间
started = time.perf_counter()
job = client.submit("学校有哪些招聘公告", [], state, None, api_name=api_name)
first_at = None
ticks = []
try:
    for index, _out in enumerate(job.outputs()):
        now = time.perf_counter() - started
        ticks.append(round(now, 2))
        if first_at is None:
            first_at = now
except Exception as exc:  # noqa: BLE001
    print("调用异常：%s: %s" % (type(exc).__name__, str(exc)[:400]))
    try:
        print("job.status:", job.status())
    except Exception:  # noqa: BLE001
        pass

print("首块到达：%.2f s" % (first_at or -1))
print("分片/回调次数：%d" % len(ticks))
print("到达时间序列（前 10 个）：", ticks[:10])
if ticks:
    print("最后一个：%.2f s" % ticks[-1])
    print("结论：", "流式生效" if len(ticks) > 3 and first_at and ticks[-1] - first_at > 0.5 else "疑似一次性返回")
else:
    print("结论：未能拿到输出，需看上面的异常信息")
