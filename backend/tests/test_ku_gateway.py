"""고려대학교 API Gateway (OpenAI 호환) 공급자와 모델 목록."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import embedding as emb_mod, llm as llm_mod, llm_models

API = "/api/v1"
KEY = "ku-test-key-123456"


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body if body is not None else {}, headers or {}

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError("not json")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("err", request=None, response=None)


def ok(text):
    return Resp(200, {"id": "x", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                                                                         "finish_reason": "stop"}]})


@pytest.fixture()
def posts(monkeypatch):
    calls, queue = [], []

    def post(url, **kw):
        calls.append({"url": url, **kw})
        return queue.pop(0)

    monkeypatch.setattr(httpx, "post", post)
    return calls, queue


def test_request_shape_follows_gateway_docs(posts):
    calls, queue = posts
    queue.append(ok("답변"))
    out = llm_mod.KUGatewayLLM(KEY, "gpt-5.4-mini").complete("시스템", "질문", max_tokens=600)
    c = calls[0]
    assert out == "답변" and c["url"] == "https://api.baze.co/v1/gateway/chat/completions/"
    assert c["headers"]["Authorization"] == f"Bearer {KEY}" and c["headers"]["User-Agent"]
    assert c["json"]["model"] == "gpt-5.4-mini" and c["json"]["max_tokens"] == llm_mod.KU_MIN_OUTPUT  # 추론 모델 빈 응답 방지
    assert c["json"]["messages"][0] == {"role": "system", "content": "시스템"}


def test_credit_reservation_retry_with_requested_limit(posts):
    calls, queue = posts
    queue += [Resp(402, {"detail": {"code": 6010, "message": "Remaining credit is less..."}}), ok("짧은 답")]
    assert llm_mod.KUGatewayLLM(KEY, "m").complete("s", "p", max_tokens=800) == "짧은 답"
    assert [c["json"]["max_tokens"] for c in calls] == [llm_mod.KU_MIN_OUTPUT, 800]


@pytest.mark.parametrize("resp,msg", [
    (Resp(401, {"detail": {"data": {"reason": "admin_disabled"}}}), "조직 관리자"),
    (Resp(401, {"detail": {"data": {"reason": "revoked"}}}), "해지"),
    (Resp(401, {"detail": "Invalid API key"}), "올바르지 않습니다"),
    (Resp(402, {"detail": {"code": 6004}}), "소진"),
    (Resp(403, {}), "조직에서 쓸 수 없거나"),
    (Resp(404, {}), "모델을 찾을 수 없습니다"),
    (Resp(503, "maintenance"), "점검"),
])
def test_errors_are_explained_without_the_key(posts, resp, msg):
    _, queue = posts
    queue += [resp, resp]
    with pytest.raises(llm_mod.LLMError) as e:
        llm_mod.KUGatewayLLM(KEY, "m").complete("s", "p", max_tokens=llm_mod.KU_MIN_OUTPUT)
    assert msg in str(e.value) and KEY not in str(e.value)


def test_empty_answer_is_an_error(posts):
    _, queue = posts
    queue.append(ok(""))
    with pytest.raises(llm_mod.LLMError, match="빈 응답"):
        llm_mod.KUGatewayLLM(KEY, "m").complete("s", "p")


def test_auto_provider_uses_ku_key_and_external_confirmation(db):
    from app.main import app

    with TestClient(app) as c:
        r = c.put(f"{API}/settings", json={"values": {"ku_gateway_api_key": KEY}})
        assert r.status_code == 409 and r.json()["detail"]["needs_confirmation"]  # 외부 전송 동의 필요
        s = c.put(f"{API}/settings", json={"values": {"ku_gateway_api_key": KEY, "ku_gateway_model": "claude-sonnet-5-5", "llm_provider": "auto"},
                                           "confirm_external": True}).json()
        assert s["secrets"]["ku_gateway_api_key"]["set"] and KEY not in json.dumps(s)
        assert s["llm"]["active"] == {"provider": "ku_gateway", "model": "claude-sonnet-5-5", "is_local": False}
        assert "고려대학교 API Gateway" in s["privacy"][0]["destination"]
        assert c.put(f"{API}/settings", json={"values": {"llm_provider": "ku_gateway"}}).status_code == 409


def test_model_list_live_and_fallback(db, monkeypatch):
    calls = []

    def get(url, **kw):
        calls.append((url, kw.get("params"), kw.get("headers", {}).get("Authorization")))
        return Resp(200, {"object": "list", "data": [{"id": "claude-sonnet-5-5", "object": "model", "owned_by": "claude", "type": "llm"},
                                                     {"id": "gpt-5.5", "object": "model", "owned_by": "openai", "type": "llm"}]})

    monkeypatch.setattr(httpx, "get", get)
    llm_models._cache.clear()
    assert llm_models.list_models(db, "ku_gateway")["source"] == "builtin"  # 키가 없으면 문서 기준 목록
    live = llm_models.list_models(db, "ku_gateway", api_key=KEY)
    assert live["source"] == "live" and [m["id"] for m in live["models"]] == ["claude-sonnet-5-5", "gpt-5.5"]
    assert calls[0] == ("https://api.baze.co/v1/gateway/models/", {"type": "llm"}, f"Bearer {KEY}")
    monkeypatch.setattr(httpx, "get", lambda url, **kw: Resp(401, {"detail": {"data": {"reason": "disabled"}}}))
    bad = llm_models.list_models(db, "ku_gateway", api_key="other-key")
    assert bad["source"] == "builtin" and "비활성화" in bad["message"] and len(bad["models"]) > 30


def test_builtin_catalog_matches_docs():
    ids = {m[0] for m in llm_models.KU_MODELS}
    assert {"claude-opus-5-5", "gpt-5.4-mini", "gemini-3.5-flash", "grok-4.7", "solar-pro4", "google/gemma-4-31B-it"} <= ids
    assert all(p in llm_models.BUILTIN for p in ("anthropic", "openai", "gemini", "ku_gateway", "ollama"))


def test_models_api(db, monkeypatch):
    from app.main import app

    monkeypatch.setattr(httpx, "get", lambda url, **kw: Resp(200, {"models": [{"name": "llama3.1:8b"}]}))
    llm_models._cache.clear()
    with TestClient(app) as c:
        assert c.post(f"{API}/llm/models", json={"provider": "ollama"}).json()["models"][0]["id"] == "llama3.1:8b"
        assert c.post(f"{API}/llm/models", json={"provider": "nope"}).status_code == 422
        assert c.post(f"{API}/llm/models", json={"provider": "anthropic"}).json()["source"] == "builtin"


def test_ku_embedder(posts):
    calls, queue = posts
    queue.append(Resp(200, {"data": [{"index": 1, "embedding": [0.0, 2.0]}, {"index": 0, "embedding": [3.0, 0.0]}]}))
    v = emb_mod.KUGatewayEmbedder(KEY, "text-embedding-3-small", "").embed(["a", "b"])
    assert calls[0]["url"] == "https://api.baze.co/v1/gateway/embeddings/" and v.tolist() == [[1.0, 0.0], [0.0, 1.0]]
