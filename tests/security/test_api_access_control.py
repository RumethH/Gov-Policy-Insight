"""The backend is public on Vercel: every chat route must need a session and be rate limited."""
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.core import auth

CONV_ID = str(uuid.uuid4())


class FakeChain:
    def __init__(self, error: Exception = None):
        self.error = error
        self.calls = []

    def run(self, prompt, stream=False, api_key=None):
        self.calls.append({"prompt": prompt, "api_key": api_key})
        if self.error:
            raise self.error
        return {"answer": "Grounded answer [policy.pdf, Page 2]", "citations": [{"source": "policy.pdf", "page": 2}]}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DEMO_PASSCODE", "test-passcode")
    monkeypatch.setenv("SESSION_SECRET", "s" * 40)
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(main, "_limiter", auth.RateLimiter(redis=None))
    chain = FakeChain()
    monkeypatch.setattr(main, "get_chain", lambda: chain)
    client = TestClient(main.app, raise_server_exceptions=False)
    client.chain = chain
    return client


def _login(client) -> str:
    response = client.post("/api/auth", json={"passcode": "test-passcode"})
    assert response.status_code == 200
    return response.json()["token"]


def _ask(client, token=None, prompt="What is the cyber policy?", **headers):
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return client.post("/api/chat", json={"prompt": prompt, "conversation_id": CONV_ID}, headers=headers)


@pytest.mark.security
def test_chat_requires_a_session(api) -> None:
    assert _ask(api).status_code == 401
    assert api.post("/api/chat/stream", json={"prompt": "x", "conversation_id": CONV_ID}).status_code == 401
    assert api.chain.calls == []


@pytest.mark.security
def test_wrong_passcode_is_rejected(api) -> None:
    response = api.post("/api/auth", json={"passcode": "nope"})
    assert response.status_code == 401
    assert "token" not in response.json()


@pytest.mark.security
def test_bearer_token_and_cookie_both_work(api) -> None:
    token = _login(api)  # also sets the HttpOnly cookie on the test client
    assert _ask(api).status_code == 200  # cookie

    api.cookies.clear()
    response = _ask(api, token)  # bearer
    assert response.status_code == 200
    assert response.json()["citations"][0]["source"] == "policy.pdf"


@pytest.mark.security
def test_session_cookie_flags(api) -> None:
    response = api.post("/api/auth", json={"passcode": "test-passcode"})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/api" in cookie


@pytest.mark.security
def test_tampered_or_expired_tokens_are_rejected(api) -> None:
    token = _login(api)
    api.cookies.clear()
    body, signature = token.split(".")
    assert _ask(api, f"{body}.{'A' * len(signature)}").status_code == 401
    assert _ask(api, "not-a-token").status_code == 401

    expired, _ = auth.issue_session(now=time.time() - auth.SESSION_TTL_SECONDS - 10)
    assert _ask(api, expired).status_code == 401


@pytest.mark.security
def test_passcode_attempts_are_rate_limited(api) -> None:
    limit, _ = auth.AUTH_ATTEMPTS
    for _ in range(limit):
        api.post("/api/auth", json={"passcode": "nope"})
    response = api.post("/api/auth", json={"passcode": "test-passcode"})
    assert response.status_code == 429
    assert "retry-after" in response.headers


@pytest.mark.security
def test_questions_are_rate_limited_per_session(api, monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_SESSION_PER_HOUR", "2")
    token = _login(api)
    api.cookies.clear()
    assert _ask(api, token).status_code == 200
    assert _ask(api, token).status_code == 200
    response = _ask(api, token)
    assert response.status_code == 429
    assert len(api.chain.calls) == 2


@pytest.mark.security
def test_global_daily_cap_applies_across_sessions(api, monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_GLOBAL_PER_DAY", "1")
    first, second = _login(api), _login(api)
    api.cookies.clear()
    assert _ask(api, first).status_code == 200
    assert _ask(api, second).status_code == 429


@pytest.mark.security
def test_oversized_prompt_and_bad_ids_are_rejected(api) -> None:
    token = _login(api)
    assert _ask(api, token, prompt="x" * (main.MAX_PROMPT_CHARS + 1)).status_code == 422
    bad_id = api.post(
        "/api/chat",
        json={"prompt": "hi", "conversation_id": "../../etc/passwd"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert bad_id.status_code == 422
    huge = api.post("/api/chat", content=b"x" * (main.MAX_BODY_BYTES + 1),
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert huge.status_code == 413
    assert api.chain.calls == []


@pytest.mark.security
def test_malformed_user_api_key_is_rejected(api) -> None:
    token = _login(api)
    assert _ask(api, token, **{"X-Gemini-API-Key": "bad key!"}).status_code == 400
    good = "AIza" + "x" * 35
    assert _ask(api, token, **{"X-Gemini-API-Key": good}).status_code == 200
    assert api.chain.calls[-1]["api_key"] == good


@pytest.mark.security
def test_server_errors_do_not_leak_details(api) -> None:
    api.chain.error = RuntimeError("upstream said key=AIzaSECRET at /Users/someone/path")
    token = _login(api)
    response = _ask(api, token)
    assert response.status_code == 500
    assert "AIzaSECRET" not in response.text
    assert "/Users/" not in response.text


@pytest.mark.security
def test_stream_errors_do_not_leak_details(api) -> None:
    api.chain.error = RuntimeError("AIzaSECRET")
    token = _login(api)
    response = api.post("/api/chat/stream", json={"prompt": "hi", "conversation_id": CONV_ID},
                        headers={"Authorization": f"Bearer {token}"})
    assert "event: error" in response.text
    assert "AIzaSECRET" not in response.text


@pytest.mark.unit
def test_stream_emits_citations_tokens_and_done(api) -> None:
    token = _login(api)
    response = api.post("/api/chat/stream", json={"prompt": "hi", "conversation_id": CONV_ID},
                        headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert text.index("event: citations") < text.index("event: token") < text.index("event: done")


@pytest.mark.unit
def test_health_and_greeting_need_no_session_or_chain(api, monkeypatch) -> None:
    monkeypatch.setattr(main, "get_chain", lambda: (_ for _ in ()).throw(AssertionError("loaded chain")))
    assert api.get("/api/health").json() == {"status": "ok"}
    assert api.get("/api/chat/greeting").json()["greeting"]


@pytest.mark.security
def test_production_requires_secrets(monkeypatch) -> None:
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    with pytest.raises(auth.AuthConfigError):
        auth.issue_session()
    with pytest.raises(auth.AuthConfigError):
        auth.check_passcode("nsw-policy-demo")

    monkeypatch.setenv("SESSION_SECRET", "too-short")
    with pytest.raises(auth.AuthConfigError):
        auth.issue_session()


@pytest.mark.security
def test_rate_limiter_degrades_to_memory_when_redis_fails() -> None:
    class BrokenRedis:
        def pipeline(self, commands):
            raise ConnectionError("down")

    limiter = auth.RateLimiter(redis=BrokenRedis())
    assert limiter.hit("k", 1, 60)[0] is True
    assert limiter.hit("k", 1, 60)[0] is False


@pytest.mark.security
def test_successful_logins_do_not_use_up_the_attempt_limit(api) -> None:
    limit, _ = auth.AUTH_ATTEMPTS
    for _ in range(limit + 3):
        assert api.post("/api/auth", json={"passcode": "test-passcode"}).status_code == 200


@pytest.mark.security
def test_session_endpoint_reflects_cookie_state(api) -> None:
    assert api.get("/api/session").status_code == 401
    _login(api)
    assert api.get("/api/session").json()["authenticated"] is True
    api.post("/api/logout")
    assert api.get("/api/session").status_code == 401
