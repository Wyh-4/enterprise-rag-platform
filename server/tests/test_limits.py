"""限流测试：滑动窗口语义 + 端到端 429 响应（SECURITY.md §6）。"""

from __future__ import annotations

import time

from server.app.core.limits import RateLimiter


def test_window_allows_until_limit():
    limiter = RateLimiter()
    allowed = [limiter.check("k", 3, 60)[0] for _ in range(3)]
    assert allowed == [True, True, True]
    allowed, remaining, _reset = limiter.check("k", 3, 60)
    assert not allowed
    assert remaining == 0


def test_window_slides():
    limiter = RateLimiter()
    for _ in range(2):
        limiter.check("k", 2, 1)
    assert not limiter.check("k", 2, 1)[0]
    time.sleep(1.1)
    assert limiter.check("k", 2, 1)[0]


def test_buckets_are_independent():
    limiter = RateLimiter()
    limiter.check("a", 1, 60)
    assert limiter.check("b", 1, 60)[0]


def test_scoped_rate_limit_returns_429(client, monkeypatch):
    """端到端：把 chat 限流临时调为 2 次/分/用户后触发 429。"""

    from server.app.core.config import reset_settings_cache

    monkeypatch.setenv("RATE_CHAT", "2")
    reset_settings_cache()
    try:
        tokens = client.post(
            "/api/auth/register",
            json={"username": "ratelimit_user", "password": "UserPass123"},
        ).json()
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        kb = client.post("/api/kb", json={"name": "限流知识库"}, headers=headers).json()
        payload = {"query": "第一次检索"}
        first = client.post(f"/api/kb/{kb['id']}/search", json=payload, headers=headers)
        second = client.post(f"/api/kb/{kb['id']}/search", json=payload, headers=headers)
        third = client.post(f"/api/kb/{kb['id']}/search", json=payload, headers=headers)
        # 新知识库无索引 → 503（限流依赖先计数，第三次触发 429）
        assert first.status_code == 503
        assert second.status_code == 503
        assert third.status_code == 429
        assert third.json()["code"] == "42901"
        assert "X-RateLimit-Limit" in third.headers
        assert "X-RateLimit-Remaining" in third.headers
    finally:
        monkeypatch.setenv("RATE_CHAT", "100000")
        reset_settings_cache()


def test_rate_limit_headers_present(client, monkeypatch):

    from server.app.core.config import reset_settings_cache

    monkeypatch.setenv("RATE_CHAT", "100")
    reset_settings_cache()
    try:
        tokens = client.post(
            "/api/auth/register",
            json={"username": "rl_headers", "password": "UserPass123"},
        ).json()
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        resp = client.get("/api/kb", headers=headers)
        assert resp.status_code == 200
        assert "X-RateLimit-Limit" in resp.headers
    finally:
        monkeypatch.setenv("RATE_CHAT", "100000")
        reset_settings_cache()
