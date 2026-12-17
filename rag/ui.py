"""Gradio 界面：登录 + 站点资讯问答 + 对话历史 + 个人知识库 + 账号管理。

设计要点：
1. 登录态保存在每个浏览器会话独立的 ``gr.State`` 中，不写 Cookie、不跨会话共享；
2. 所有个人数据的读写都通过 ``rag.accounts`` 并带上当前用户 ID，界面层只做展示；
3. 公共知识库检索逻辑保持不变，个人知识库片段仅做管理、不参与问答检索。
"""

from __future__ import annotations

import logging

import gradio as gr

from . import accounts, sessions
from .banner_css import BANNER_CSS
from .config import Settings, get_settings
from .db import DatabaseError
from .llm import LLMError
from .pipeline import RagPipeline

logger = logging.getLogger(__name__)

EXAMPLES = [
    "学院最近举办过哪些人工智能相关的讲座？",
    "有哪些教师招聘或人才引进的公告？",
    "关于产教融合、校企合作有哪些新闻？",
    "学生竞赛获奖的消息有哪些？",
]

TITLE = "xjy 站点资讯问答助手（BM25 + TF-IDF 混合检索 · RAG）"

_PIPELINE: RagPipeline | None = None


def get_pipeline(settings: Settings) -> RagPipeline:
    """进程内复用同一条流水线，避免每次提问都重建索引。"""
    global _PIPELINE
    if _PIPELINE is None:
        _PIPELINE = RagPipeline(settings)
    return _PIPELINE


def _role_label(role: str) -> str:
    return "管理员" if role == "admin" else "普通用户"


def _user_info(user: dict) -> str:
    return f"当前用户：**{user['username']}**（{_role_label(user['role'])}）"


def _conv_choices(user: dict | None) -> list[tuple[str, int]]:
    if not user:
        return []
    try:
        items = accounts.list_conversations(get_settings(), user["id"])
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("读取会话列表失败：%s", exc)
        return []
    return [
        (f"{item['title']}（{item['message_count']} 条）", item["id"])
        for item in items
    ]


def _snippet_choices(user: dict | None) -> list[tuple[str, int]]:
    if not user:
        return []
    try:
        items = accounts.list_snippets(get_settings(), user["id"])
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("读取片段列表失败：%s", exc)
        return []
    return [(f"#{item['id']} {item['title']}", item["id"]) for item in items]


def _snippet_rows(user: dict | None) -> list[list]:
    if not user:
        return []
    try:
        items = accounts.list_snippets(get_settings(), user["id"])
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("读取片段列表失败：%s", exc)
        return []
    return [[item["id"], item["title"], item["source"], item["update_time"]] for item in items]


def _user_rows() -> list[list]:
    settings = get_settings()
    try:
        items = accounts.list_users(settings)
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("读取用户列表失败：%s", exc)
        return []
    return [
        [
            item["id"],
            item["username"],
            _role_label(item["role"]),
            "启用" if item["is_active"] else "禁用",
            item["create_time"],
            item["last_login"] or "-",
        ]
        for item in items
    ]


def _pick_user(evt: gr.SelectData) -> tuple:
    """在用户表中点选一行 → 记住**用户名**。

    刻意用用户名而不是行号/ID：行号会随刷新变化，用户 ID 也可能因为增删而对不上，
    用户名在系统内唯一且不变，作为操作目标是稳定的。
    """
    rows = _user_rows()
    index = evt.index
    if isinstance(index, (list, tuple)):
        index = index[0] if index else None
    try:
        index = int(index)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "", "未选中用户，请点击表格中的某一行。"

    if not (0 <= index < len(rows)):
        return "", "未选中用户，请点击表格中的某一行。"

    row = rows[index]
    return (
        str(row[1]),
        f"已选中：**{row[1]}**（ID {row[0]}，{row[2]}，{row[3]}）",
    )


def _session_user(state: dict | None) -> dict | None:
    """校验本地 session 文件，并返回数据库中的最新用户信息。

    校验项：令牌格式、文件是否存在、是否过期、账号是否仍存在且未被禁用。
    角色与用户名以数据库为准，避免旧会话沿用过期权限。
    """
    if not isinstance(state, dict):
        return None
    token = str(state.get("token") or "")
    session = sessions.load_session(token)
    if session is None:
        return None

    try:
        user = accounts.get_user(get_settings(), session.user_id)
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("校验登录会话失败：%s", exc)
        return None
    if user is None or not user["is_active"]:
        sessions.delete_session(token)
        return None
    return {**user, "token": token}


def _login_fail(message: str, clear_token: bool = False) -> tuple:
    """统一的登录失败/登出返回值，保证输出数量与登录成功一致。"""
    return (
        None,
        gr.update(visible=True),
        gr.update(visible=False),
        "",
        gr.update(visible=False),
        [],
        None,
        message,
        gr.update(choices=[], value=None),
        gr.update(choices=[], value=None),
        [],
        [],
        "" if clear_token else gr.update(),
    )


def _login_success(user: dict, token: str) -> tuple:
    """登录成功后的统一界面状态（同时把令牌写回浏览器 localStorage）。"""
    return (
        user,
        gr.update(visible=False),
        gr.update(visible=True),
        _user_info(user),
        gr.update(visible=user["role"] == "admin"),
        [],
        None,
        f"[成功] 欢迎回来，{user['username']}。",
        gr.update(choices=_conv_choices(user), value=None),
        gr.update(choices=_snippet_choices(user), value=None),
        gr.update(value=_snippet_rows(user)),
        gr.update(value=_user_rows() if user["role"] == "admin" else []),
        token,
    )


def _login(username: str, password: str) -> tuple:
    """登录：密码校验通过后创建本地 session 文件，并切换主界面。"""
    settings = get_settings()
    try:
        user = accounts.authenticate(settings, username, password)
    except (accounts.AccountError, DatabaseError) as exc:
        return _login_fail(f"[失败] {exc}")
    if user is None:
        return _login_fail("[失败] 用户名或密码错误。")

    token = sessions.create_session(user, ttl=sessions.ttl_seconds(settings))
    return _login_success({**user, "token": token}, token)


def _restore_session(token: str) -> tuple:
    """页面加载时根据浏览器保存的令牌恢复登录态（服务重启后同样有效）。"""
    if not token:
        return _login_fail("")
    user = _session_user({"token": token})
    if user is None:
        sessions.delete_session(token)
        return _login_fail("[失败] 登录已过期或账号已失效，请重新登录。", clear_token=True)
    return _login_success(user, user["token"])


def _register(username: str, password: str, confirm: str) -> str:
    """注册新账号；库中第一个账号自动成为管理员。"""
    if password != confirm:
        return "[失败] 两次输入的密码不一致。"
    try:
        user = accounts.create_user(get_settings(), username, password)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}"
    hint = "（库中第一个账号，已自动设为管理员）" if user["role"] == "admin" else ""
    return f"[成功] 注册成功{hint}，请切换到「登录」页登录。"


def _logout(user_state: dict | None) -> tuple:
    """退出登录：删除服务端 session 文件并清空浏览器令牌。"""
    user = _session_user(user_state)
    if user is not None:
        sessions.delete_session(user["token"])
    return _login_fail("已退出登录。", clear_token=True)


def _chat(message: str, history: list | None, user: dict | None, conv_id: int | None):
    """一问一答（流式）：边生成边推给界面，最后一次才落库。

    作为生成器被 Gradio 调用，每次 yield 四个输出：
    聊天窗口、输入框（清空）、会话 id、状态文字。
    """
    user = _session_user(user)
    history = list(history or [])
    message = (message or "").strip()
    if not user:
        yield history, "", conv_id, "请先登录。"
        return
    if not message:
        yield history, "", conv_id, "请输入问题。"
        return

    settings = get_settings()

    # 先把用户消息和占位气泡放上去，让用户马上看到反馈
    base = history + [{"role": "user", "content": message}]
    yield (
        base + [{"role": "assistant", "content": "_正在检索资料…_"}],
        "",
        conv_id,
        "正在检索…",
    )

    answer = ""
    failed = False
    try:
        for partial in get_pipeline(settings).answer_stream(message, history):
            answer = partial
            yield (
                base + [{"role": "assistant", "content": answer}],
                "",
                conv_id,
                "生成中…",
            )
    except LLMError as exc:
        logger.error("大模型调用失败：%s", exc)
        answer = (
            f"[失败] 大模型调用失败：{exc}\n\n"
            "请检查 .env 中的 DEEPSEEK_API_KEY、LLM_API_URL 是否正确，以及网络是否可访问该接口。"
        )
        failed = True
    except DatabaseError as exc:
        logger.error("数据库异常：%s", exc)
        answer = f"[失败] 数据库异常：{exc}"
        failed = True
    except RuntimeError as exc:
        logger.error("运行环境异常：%s", exc)
        answer = f"[失败] {exc}"
        failed = True
    except Exception as exc:  # noqa: BLE001 - 兜底，避免页面直接抛栈
        logger.exception("处理提问时发生未预期错误")
        answer = f"[失败] 服务内部错误：{exc}\n详情请查看控制台日志。"
        failed = True

    final = base + [{"role": "assistant", "content": answer or "（没有生成内容）"}]

    if failed:
        yield final, "", conv_id, "回答生成失败，本轮未保存到对话历史。"
        return

    status = "已保存到对话历史。"
    try:
        if conv_id is None:
            conv_id = accounts.create_conversation(settings, user["id"], title=message[:40])
        accounts.append_message(settings, user["id"], conv_id, "user", message)
        accounts.append_message(settings, user["id"], conv_id, "assistant", answer)
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("保存对话历史失败：%s", exc)
        status = f"回答已生成，但历史保存失败：{exc}"
    yield final, "", conv_id, status


def _new_chat() -> tuple:
    return [], None, "已新建空白会话，发送问题后会自动保存。"


def _refresh_conversations(user: dict | None) -> tuple:
    user = _session_user(user)
    choices = _conv_choices(user)
    return gr.update(choices=choices, value=None), f"共 {len(choices)} 个会话。"


def _view_conversation(user: dict | None, conv_id: int | None) -> str:
    user = _session_user(user)
    if not user:
        return "请先登录。"
    if conv_id is None:
        return "请先在上方选择一个会话。"
    settings = get_settings()
    try:
        conversation = accounts.get_conversation(settings, user["id"], conv_id)
        messages = accounts.list_messages(settings, user["id"], conv_id)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}"
    if conversation is None:
        return "会话不存在或无权查看。"

    lines = [
        f"### #{conversation['id']} {conversation['title']}",
        f"最近更新：{conversation['update_time']}",
        "",
    ]
    for item in messages:
        speaker = "我" if item["role"] == "user" else "助手"
        lines.append(f"**{speaker}**：{item['content']}\n")
    return "\n".join(lines)


def _load_conversation(user: dict | None, conv_id: int | None) -> tuple:
    user = _session_user(user)
    if not user or conv_id is None:
        return [], None, "请先刷新并选择一个会话。"
    try:
        messages = accounts.list_messages(get_settings(), user["id"], conv_id)
    except (accounts.AccountError, DatabaseError) as exc:
        return [], None, f"[失败] {exc}"
    history = [{"role": item["role"], "content": item["content"]} for item in messages]
    return history, conv_id, f"已载入会话 #{conv_id}（{len(history) // 2} 轮问答）。"


def _rename_conversation(user: dict | None, conv_id: int | None, title: str) -> tuple:
    user = _session_user(user)
    if not user or conv_id is None:
        return "请先选择一个会话。", gr.update()
    title = (title or "").strip()
    if not title:
        return "新标题不能为空。", gr.update()
    try:
        accounts.rename_conversation(get_settings(), user["id"], conv_id, title)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update()
    return (
        f"[成功] 已重命名为「{title}」。",
        gr.update(choices=_conv_choices(user), value=conv_id),
    )


def _delete_conversation(
    user: dict | None, conv_id: int | None, current_conv: int | None
) -> tuple:
    """删除会话；返回 (状态, 列表更新, 聊天窗口, 当前会话 id)。"""
    user = _session_user(user)
    if not user or conv_id is None:
        return "请先选择一个会话。", gr.update(), gr.update(), current_conv
    try:
        accounts.delete_conversation(get_settings(), user["id"], conv_id)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update(), gr.update(), current_conv

    if conv_id == current_conv:
        return (
            "[成功] 已删除当前会话，问答窗口已清空。",
            gr.update(choices=_conv_choices(user), value=None),
            [],
            None,
        )
    return (
        "[成功] 已删除会话。",
        gr.update(choices=_conv_choices(user), value=None),
        gr.update(),
        current_conv,
    )


def _load_snippet(user: dict | None, snippet_id: int | None) -> tuple:
    user = _session_user(user)
    if not user or snippet_id is None:
        return "", "", ""
    try:
        snippet = accounts.get_snippet(get_settings(), user["id"], snippet_id)
    except (accounts.AccountError, DatabaseError) as exc:
        logger.warning("读取片段失败：%s", exc)
        return "", "", ""
    if snippet is None:
        return "", "", ""
    return snippet["title"], snippet["source"], snippet["content"]


def _refresh_snippets(user: dict | None) -> tuple:
    user = _session_user(user)
    return (
        gr.update(choices=_snippet_choices(user), value=None),
        gr.update(value=_snippet_rows(user)),
        f"共 {len(_snippet_choices(user))} 条片段。",
    )


def _create_snippet(user: dict | None, title: str, source: str, content: str) -> tuple:
    user = _session_user(user)
    if not user:
        return "请先登录。", gr.update(), gr.update()
    try:
        accounts.create_snippet(get_settings(), user["id"], title, content, source)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update(), gr.update()
    return (
        "[成功] 已新增片段。",
        gr.update(choices=_snippet_choices(user), value=None),
        gr.update(value=_snippet_rows(user)),
    )


def _update_snippet(
    user: dict | None, snippet_id: int | None, title: str, source: str, content: str
) -> tuple:
    user = _session_user(user)
    if not user:
        return "请先登录。", gr.update(), gr.update()
    if snippet_id is None:
        return "请先在下拉框中选择要修改的片段。", gr.update(), gr.update()
    try:
        accounts.update_snippet(get_settings(), user["id"], snippet_id, title, content, source)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update(), gr.update()
    return (
        f"[成功] 已更新片段 #{snippet_id}。",
        gr.update(choices=_snippet_choices(user), value=snippet_id),
        gr.update(value=_snippet_rows(user)),
    )


def _delete_snippet(user: dict | None, snippet_id: int | None) -> tuple:
    user = _session_user(user)
    if not user:
        return "请先登录。", gr.update(), gr.update(), gr.update(), gr.update(), gr.update()
    if snippet_id is None:
        return "请先在下拉框中选择要删除的片段。", gr.update(), gr.update(), gr.update(), gr.update(), gr.update()
    try:
        accounts.delete_snippet(get_settings(), user["id"], snippet_id)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update(), gr.update(), gr.update(), gr.update(), gr.update()
    return (
        f"[成功] 已删除片段 #{snippet_id}。",
        gr.update(choices=_snippet_choices(user), value=None),
        gr.update(value=_snippet_rows(user)),
        "",
        "",
        "",
    )


def _change_password(
    user: dict | None, old_password: str, new_password: str, confirm: str
) -> str:
    user = _session_user(user)
    if not user:
        return "请先登录。"
    if new_password != confirm:
        return "两次输入的新密码不一致。"
    try:
        accounts.change_password(get_settings(), user["id"], old_password, new_password)
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}"
    # 改密后让其他设备上的旧会话立即失效，当前设备保留
    sessions.delete_user_sessions(user["id"], keep_token=user["token"])
    return "[成功] 密码已修改，下次登录请使用新密码；其他设备的登录已失效。"


def _admin_set_active(user: dict | None, target_name: str, active: bool) -> tuple:
    user = _session_user(user)
    if not user or user["role"] != "admin":
        return "[失败] 需要管理员权限。", gr.update()
    target_name = (target_name or "").strip()
    if not target_name:
        return "请先在用户表格中点击一行选中用户。", gr.update()
    settings = get_settings()
    try:
        target = accounts.get_user_by_username(settings, target_name)
        if target is None:
            return "用户不存在。", gr.update()
        if target["id"] == user["id"]:
            return "不能修改自己的启用状态。", gr.update()
        accounts.set_user_active(settings, target["id"], active)
        if not active:
            sessions.delete_user_sessions(target["id"])
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update()
    action = "启用" if active else "禁用"
    return f"[成功] 已{action}用户「{target['username']}」。", gr.update(value=_user_rows())


def _admin_enable(user: dict | None, target_name: str) -> tuple:
    return _admin_set_active(user, target_name, True)


def _admin_disable(user: dict | None, target_name: str) -> tuple:
    return _admin_set_active(user, target_name, False)


def _admin_delete_user(user: dict | None, target_name: str) -> tuple:
    user = _session_user(user)
    if not user or user["role"] != "admin":
        return "[失败] 需要管理员权限。", gr.update()
    target_name = (target_name or "").strip()
    if not target_name:
        return "请先在用户表格中点击一行选中用户。", gr.update()
    settings = get_settings()
    try:
        target = accounts.get_user_by_username(settings, target_name)
        if target is None:
            return "用户不存在。", gr.update()
        if target["id"] == user["id"]:
            return "不能删除自己的账号。", gr.update()
        accounts.delete_user(settings, target["id"])
        sessions.delete_user_sessions(target["id"])
    except (accounts.AccountError, DatabaseError) as exc:
        return f"[失败] {exc}", gr.update()
    return f"[成功] 已删除用户「{target['username']}」及其全部个人数据。", gr.update(value=_user_rows())


CUSTOM_CSS = BANNER_CSS + """
/* rag-ui custom styles */
:root { --rag-radius: 14px; --rag-line: #e5eaf0; }

/* 页面容器：限宽居中，四周留白，避免元素边贴边 */
.gradio-container {
    max-width: 1100px !important;
    margin: 0 auto !important;
    padding: 22px 18px 56px !important;
    font-family: -apple-system, "Segoe UI", "Microsoft YaHei", system-ui, sans-serif !important;
}

/* 所有块统一圆角，取消默认直角 */
.gradio-container .block,
.gradio-container .form,
.gradio-container .panel,
.gradio-container .gr-box,
.gradio-container .gr-group,
.gradio-container .tabs {
    border-radius: var(--rag-radius) !important;
}

.gradio-container input,
.gradio-container textarea,
.gradio-container select {
    border-radius: 10px !important;
}

.gradio-container button {
    border-radius: 10px !important;
    min-height: 40px !important;
    font-weight: 500 !important;
}

/* ---- 固定版式：所有页面宽度一致，不随内容多少伸缩 ---- */
.gradio-container {
    width: min(1080px, 96vw) !important;
    max-width: min(1080px, 96vw) !important;
}

/* 横幅尺寸固定，不随页面/内容变化 */
.gradio-container .xjy-banner {
    width: 100% !important;
    height: 180px !important;
    background-size: cover !important;
    background-position: center !important;
}

/* 每个标签页给同样的最小高度，避免"一页缩、一页撑" */
.gradio-container .tabitem,
.gradio-container .tabs > div > div {
    min-height: 700px !important;
    width: 100% !important;
    padding-top: 10px !important;
}

/* 面板内容撑满容器宽度 */
.gradio-container .tabitem > .column,
.gradio-container .tabitem > .form,
.gradio-container .tabitem > div {
    width: 100% !important;
}

/* 登录/注册：居中但不挤成一小团，输入框有足够宽度 */
.gradio-container .auth-panel {
    width: 100% !important;
    max-width: 760px !important;
    margin: 0 auto !important;
    min-height: 460px !important;
}
.gradio-container .auth-panel input,
.gradio-container .auth-panel textarea {
    width: 100% !important;
}
.gradio-container .auth-panel button {
    width: 100% !important;
}

/* ---- 问答页：左会话栏 + 右对话区（参照 DeepSeek 布局）---- */
.gradio-container .chat-layout {
    align-items: flex-start !important;
    gap: 16px !important;
}

/* 左栏：会话列表以纵向列表展开，不用下拉框 */
.gradio-container .conv-sidebar {
    background: #fbfcfe !important;
    border: 1px solid var(--rag-line) !important;
    border-radius: var(--rag-radius) !important;
    padding: 12px !important;
    min-height: 620px !important;
}

.gradio-container .conv-list {
    max-height: 420px !important;
    overflow-y: auto !important;
    padding-right: 4px !important;
}
/* Radio 渲染成一列可点选的会话项，而不是横排 */
.gradio-container .conv-list .wrap {
    display: flex !important;
    flex-direction: column !important;
    gap: 6px !important;
}
.gradio-container .conv-list label {
    display: flex !important;
    align-items: center !important;
    gap: 8px !important;
    padding: 8px 10px !important;
    border-radius: 10px !important;
    border: 1px solid transparent !important;
    cursor: pointer !important;
    font-size: 13.5px !important;
    line-height: 1.4 !important;
    word-break: break-all !important;
}
.gradio-container .conv-list label:hover {
    background: #eef3fa !important;
    border-color: var(--rag-line) !important;
}

/* 右栏对话区占满剩余宽度 */
.gradio-container .chat-layout > .column:last-child {
    min-width: 0 !important;
}

/* 组件间距：避免相互挨在一起造成重叠观感 */
.gradio-container .gap,
.gradio-container .flex {
    gap: 14px !important;
}
.gradio-container .form > * + * { margin-top: 12px !important; }

/* 对话区：圆角 + 内边距 + 裁掉溢出，气泡不贴边 */
.gradio-container .rag-chat {
    border-radius: var(--rag-radius) !important;
    overflow: hidden !important;
}
.gradio-container .rag-chat .message,
.gradio-container .rag-chat .bubble {
    border-radius: 12px !important;
    margin: 6px 4px !important;
    line-height: 1.78 !important;
}

/* Tab 头部做成导航条 */
.gradio-container .tab-nav {
    border-bottom: 1px solid var(--rag-line) !important;
    gap: 6px !important;
    padding-bottom: 6px !important;
}
.gradio-container .tab-nav button {
    border-radius: 10px 10px 0 0 !important;
    padding: 8px 16px !important;
}

/* 隐藏 Gradio 页脚，防止与内容区挤在一起 */
footer { display: none !important; }

/* ---- 蓝色基调（白天模式）---- */
body { background: #f2f6fb !important; }

/* ---- 夜间模式：跟随 html/body 上的 .dark 类切换 ---- */
.dark body,
body.dark { background: #11161c !important; }
.dark .gradio-container .conv-sidebar {
    background: #1a212a !important;
    border-color: #2b343f !important;
}
.dark .gradio-container .conv-list label { color: #d5dee8 !important; }
.dark .gradio-container .conv-list label:hover {
    background: #232c37 !important;
    border-color: #33404d !important;
}
.dark .gradio-container .xjy-banner { filter: brightness(.78) saturate(.92) !important; }
.dark .gradio-container .xjy-sub { color: #93a6bb !important; }
.dark .gradio-container .user-table tbody tr:hover { background: #232c37 !important; }

/* 主题切换按钮：靠右，不占宽度 */
.gradio-container .theme-row {
    justify-content: flex-end !important;
    margin: -8px 0 12px 0 !important;
}
.gradio-container #theme-toggle { max-width: 130px !important; }
.gradio-container .theme-spacer { height: 0 !important; }

/* 用户表：行可点选，给出悬停反馈 */
.gradio-container .user-table table { width: 100% !important; }
.gradio-container .user-table tbody tr {
    cursor: pointer !important;
    transition: background .12s !important;
}
.gradio-container .user-table tbody tr:hover { background: #eef3fa !important; }

/* 小屏：收窄边距，单列排布 */
@media (max-width: 720px) {
    .gradio-container { padding: 14px 12px 36px !important; }
    .gradio-container .gap,
    .gradio-container .flex { gap: 10px !important; }
    /* 手机上不强制等高，否则要滚很久 */
    .gradio-container .tabitem,
    .gradio-container .tabs > div > div { min-height: auto !important; }
    .gradio-container .xjy-banner { height: 120px !important; }
    .gradio-container .auth-panel { max-width: 100% !important; }
}
"""


def _build_theme():
    """柔和的圆角主题；取不到就退回默认主题，保证不影响启动。"""
    try:
        return gr.themes.Soft(primary_hue="blue", neutral_hue="slate")
    except Exception:  # noqa: BLE001 - 主题只是外观，失败不该阻断启动
        logger.warning("无法加载 Soft 主题，使用默认主题")
        return None


def build_demo() -> gr.Blocks:
    settings = get_settings()

    with gr.Blocks(title=TITLE) as demo:
        # State 必须创建在 Blocks 上下文内，否则不会被注册为状态组件，
        # 运行时会把写入的 dict 当成组件对象并报 has no attribute 'stateful'
        user_state = gr.State(None)
        conv_state = gr.State(None)
        # 令牌存入浏览器 localStorage，服务重启后可凭它恢复登录态
        session_token = gr.BrowserState("", storage_key="rag_session_token")

        # 顶部横幅：用 xjy.png 作为背景图，代替原来的大段文字标题
        gr.HTML('<div class="xjy-banner"></div><div class="xjy-sub">西安交通工程学院 · 站点资讯问答</div>')
        with gr.Row(elem_classes=["theme-row"]):
            fill = gr.HTML('<div class="theme-spacer"></div>', scale=4)
            theme_btn = gr.Button("夜间 / 白天", size="sm", scale=1, elem_id="theme-toggle")

        # ---------------- 登录 / 注册 ----------------
        with gr.Column(visible=True, elem_classes=["auth-panel"]) as auth_panel:
            gr.Markdown("首次使用请先在「注册」页创建账号；知识库中的第一个账号自动成为管理员。")
            with gr.Tabs():
                with gr.Tab("登录"):
                    login_name = gr.Textbox(label="用户名", placeholder="请输入用户名")
                    login_pass = gr.Textbox(label="密码", type="password", placeholder="请输入密码")
                    login_btn = gr.Button("登录", variant="primary")
                with gr.Tab("注册"):
                    reg_name = gr.Textbox(
                        label="用户名",
                        placeholder="2~32 位：字母、数字、下划线或中文",
                    )
                    reg_pass = gr.Textbox(
                        label="密码",
                        type="password",
                        placeholder="至少 6 位",
                    )
                    reg_pass2 = gr.Textbox(
                        label="确认密码",
                        type="password",
                        placeholder="再次输入以确认",
                    )
                    reg_btn = gr.Button("创建账号", variant="primary")
                    reg_msg = gr.Markdown()
            login_msg = gr.Markdown()

        # ---------------- 主界面 ----------------
        with gr.Column(visible=False) as main_panel:
            with gr.Row():
                user_info = gr.Markdown()
                logout_btn = gr.Button("退出登录", scale=0)

            with gr.Tabs():
                with gr.Tab("资讯问答"):
                    with gr.Row(elem_classes=["chat-layout"]):
                        # ---- 左栏：会话列表（参照 DeepSeek 的侧边栏）----
                        with gr.Column(scale=1, min_width=250, elem_classes=["conv-sidebar"]):
                            with gr.Row():
                                conv_refresh = gr.Button("刷新列表", size="sm", scale=1)
                                new_btn = gr.Button("新建会话", size="sm", variant="primary", scale=1)
                            conv_list = gr.Radio(
                                label="我的会话",
                                choices=[],
                                value=None,
                                interactive=True,
                                elem_classes=["conv-list"],
                            )
                            conv_title = gr.Textbox(
                                label="重命名",
                                placeholder="输入新标题后点「改名」",
                            )
                            with gr.Row():
                                conv_rename = gr.Button("改名", size="sm", scale=1)
                                conv_delete = gr.Button("删除", size="sm", variant="stop", scale=1)
                            conv_status = gr.Markdown()

                        # ---- 右栏：对话区 ----
                        with gr.Column(scale=3, min_width=460):
                            chatbot = gr.Chatbot(
                                label="对话记录",
                                height=460,
                                elem_classes=["rag-chat"],
                            )
                            with gr.Row():
                                msg = gr.Textbox(
                                    label="你的问题",
                                    placeholder="例如：学院最近有哪些讲座？",
                                    lines=2,
                                    show_label=False,
                                    scale=5,
                                )
                                send_btn = gr.Button("发送", variant="primary", scale=1)
                            chat_status = gr.Markdown("")
                            gr.Examples(examples=EXAMPLES, inputs=msg)

                with gr.Tab("个人知识库"):
                    gr.Markdown(
                        "维护**你自己**的知识片段（增删改查），仅本人可见，不参与公共问答检索。\n"
                        "说明：个人片段仅做管理与留档，**不参与**问答检索；公共知识库仍来自 `test.txt`。"
                    )
                    with gr.Row():
                        snippet_drop = gr.Dropdown(
                            label="选择片段（用于修改/删除）", choices=[], interactive=True, scale=3
                        )
                        snippet_refresh = gr.Button("刷新列表", scale=1)
                    snip_title = gr.Textbox(label="标题", placeholder="留空则自动截取正文前 30 字")
                    snip_source = gr.Textbox(label="来源说明", placeholder="例如：交院新闻 2026-10-30")
                    snip_content = gr.Textbox(label="片段正文", lines=6)
                    with gr.Row():
                        snip_add = gr.Button("新增", variant="primary")
                        snip_update = gr.Button("更新")
                        snip_delete = gr.Button("删除", variant="stop")
                    snip_status = gr.Markdown()
                    snip_table = gr.Dataframe(
                        headers=["ID", "标题", "来源", "更新时间"],
                        value=[],
                        type="array",
                        interactive=False,
                        wrap=True,
                    )

                with gr.Tab("账号管理"):
                    gr.Markdown("### 修改密码")
                    with gr.Row():
                        pwd_old = gr.Textbox(label="原密码", type="password")
                        pwd_new = gr.Textbox(label="新密码", type="password")
                        pwd_new2 = gr.Textbox(label="确认新密码", type="password")
                    pwd_btn = gr.Button("修改密码")
                    pwd_status = gr.Markdown()

                    with gr.Column(visible=False) as admin_panel:
                        gr.Markdown(
                            "### 用户管理（仅管理员可见）\n"
                            "点击表格中任意一行即可选中该用户，然后用下方按钮操作，无需手动输入用户名。"
                        )
                        users_table = gr.Dataframe(
                            headers=["ID", "用户名", "角色", "状态", "注册时间", "最近登录"],
                            value=[],
                            type="array",
                            interactive=False,
                            wrap=True,
                            elem_classes=["user-table"],
                        )
                        admin_selected = gr.State("")
                        admin_status = gr.Markdown("未选中用户。")
                        with gr.Row():
                            admin_refresh = gr.Button("刷新用户表", size="sm", scale=1)
                            admin_enable = gr.Button("启用", size="sm", scale=1)
                            admin_disable = gr.Button("禁用", size="sm", scale=1)
                            admin_delete = gr.Button("删除用户", size="sm", variant="stop", scale=1)

        # ---------------- 事件绑定 ----------------
        login_outputs = [
            user_state,
            auth_panel,
            main_panel,
            user_info,
            admin_panel,
            chatbot,
            conv_state,
            login_msg,
            conv_list,
            snippet_drop,
            snip_table,
            users_table,
            session_token,
        ]

        login_btn.click(_login, [login_name, login_pass], login_outputs)
        login_pass.submit(_login, [login_name, login_pass], login_outputs)
        reg_btn.click(_register, [reg_name, reg_pass, reg_pass2], [reg_msg])
        logout_btn.click(_logout, [user_state], login_outputs)
        # 页面加载/重启后从 localStorage 读取令牌并校验本地 session 文件
        demo.load(_restore_session, [session_token], login_outputs)

        send_btn.click(
            _chat,
            [msg, chatbot, user_state, conv_state],
            [chatbot, msg, conv_state, chat_status],
        )
        msg.submit(
            _chat,
            [msg, chatbot, user_state, conv_state],
            [chatbot, msg, conv_state, chat_status],
        )
        new_btn.click(_new_chat, None, [chatbot, conv_state, chat_status])

        conv_refresh.click(_refresh_conversations, [user_state], [conv_list, conv_status])
        # 选中即载入（不再需要"载入到问答"按钮）
        conv_list.change(
            _load_conversation,
            [user_state, conv_list],
            [chatbot, conv_state, chat_status],
        )
        conv_rename.click(
            _rename_conversation,
            [user_state, conv_list, conv_title],
            [conv_status, conv_list],
        )
        conv_delete.click(
            _delete_conversation,
            [user_state, conv_list, conv_state],
            [conv_status, conv_list, chatbot, conv_state],
        )

        snippet_refresh.click(
            _refresh_snippets,
            [user_state],
            [snippet_drop, snip_table, snip_status],
        )
        snippet_drop.change(
            _load_snippet,
            [user_state, snippet_drop],
            [snip_title, snip_source, snip_content],
        )
        snip_add.click(
            _create_snippet,
            [user_state, snip_title, snip_source, snip_content],
            [snip_status, snippet_drop, snip_table],
        )
        snip_update.click(
            _update_snippet,
            [user_state, snippet_drop, snip_title, snip_source, snip_content],
            [snip_status, snippet_drop, snip_table],
        )
        snip_delete.click(
            _delete_snippet,
            [user_state, snippet_drop],
            [snip_status, snippet_drop, snip_table, snip_title, snip_source, snip_content],
        )

        pwd_btn.click(
            _change_password,
            [user_state, pwd_old, pwd_new, pwd_new2],
            [pwd_status],
        )
        # 用户表：点选一行即选中该用户（不再需要手打用户名）
        users_table.select(_pick_user, None, [admin_selected, admin_status])
        admin_refresh.click(
            lambda: (gr.update(value=_user_rows()), "已刷新用户表。"),
            None,
            [users_table, admin_status],
        )
        admin_enable.click(
            _admin_enable,
            [user_state, admin_selected],
            [admin_status, users_table],
        )
        admin_disable.click(
            _admin_disable,
            [user_state, admin_selected],
            [admin_status, users_table],
        )
        admin_delete.click(
            _admin_delete_user,
            [user_state, admin_selected],
            [admin_status, users_table],
        )

        # 夜间 / 白天切换：纯前端，记在 localStorage 里
        theme_btn.click(
            None,
            None,
            None,
            js="""() => {
                const root = document.documentElement;
                const on = !root.classList.contains('dark');
                root.classList.toggle('dark', on);
                document.body.classList.toggle('dark', on);
                try { localStorage.setItem('rag_theme', on ? 'dark' : 'light'); } catch (e) {}
            }""",
        )
        demo.load(
            None,
            None,
            None,
            js="""() => {
                try {
                    if (localStorage.getItem('rag_theme') === 'dark') {
                        document.documentElement.classList.add('dark');
                        document.body.classList.add('dark');
                    }
                } catch (e) {}
            }""",
        )

        return demo