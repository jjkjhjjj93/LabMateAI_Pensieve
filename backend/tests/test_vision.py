"""그래프 판독: 모든 공급자의 이미지 입력과 판독용 모델 설정."""
import base64
import io

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import appsettings, llm as llm_mod

PNG = b"\x89PNG\r\n\x1a\nfake"
B64 = base64.b64encode(PNG).decode()
API = "/api/v1"


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self._b, self.headers = status, body, {}

    def json(self):
        return self._b


@pytest.fixture()
def sent(monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append({"url": url, **kw})
        if "generativelanguage" in url:
            return Resp({"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})
        if "/api/chat" in url:
            return Resp({"message": {"content": "[]"}})
        return Resp({"choices": [{"message": {"content": "[]"}}]})

    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_openai_and_ku_send_image_url(sent):
    llm_mod.OpenAILLM("k", "gpt-x").complete("s", "p", image_png=PNG)
    llm_mod.KUGatewayLLM("k", "gemini-3.5-flash").complete("s", "p", image_png=PNG)
    for c in sent:
        content = c["json"]["messages"][1]["content"]
        assert content[0] == {"type": "text", "text": "p"}
        assert content[1] == {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{B64}"}}
    llm_mod.OpenAILLM("k", "gpt-x").complete("s", "p")  # 이미지가 없으면 문자열 그대로
    assert sent[-1]["json"]["messages"][1]["content"] == "p"


def test_gemini_and_ollama_send_image(sent, monkeypatch):
    llm_mod.GeminiLLM("k", "gemini-x").complete("s", "p", image_png=PNG)
    parts = sent[0]["json"]["contents"][0]["parts"]
    assert parts == [{"inlineData": {"mimeType": "image/png", "data": B64}}, {"text": "p"}]
    llm_mod.OllamaLLM("http://localhost:11434", "llava").complete("s", "p", image_png=PNG)
    assert sent[1]["json"]["messages"][1] == {"role": "user", "content": "p", "images": [B64]}


def test_anthropic_sends_image_block(monkeypatch):
    seen = {}

    class Msgs:
        def create(self, **kw):
            seen.update(kw)

            class R:
                stop_reason = "end_turn"
                content = [type("B", (), {"type": "text", "text": "[]"})()]
            return R()

    a = llm_mod.AnthropicLLM.__new__(llm_mod.AnthropicLLM)
    a.model, a._anthropic = "claude-x", __import__("anthropic")
    a.client = type("C", (), {"beta": type("Beta", (), {"messages": Msgs()})()})()
    a.complete("s", "p", image_png=PNG)
    block = seen["messages"][0]["content"][0]
    assert block["type"] == "image" and block["source"]["data"] == B64


def test_vision_model_selection(db):
    llm_mod.set_override(None)
    appsettings.set(db, "llm_provider", "auto")
    assert llm_mod.get_vision_llm(db) is None  # 아무 키도 없음
    appsettings.set(db, "ku_gateway_api_key", "ku-key")
    appsettings.set(db, "ku_gateway_model", "gpt-5.4-mini")
    v = llm_mod.get_vision_llm(db)
    assert (v.name, v.model) == ("ku_gateway", "gpt-5.4-mini")  # 기본 LLM 과 같음
    appsettings.set(db, "vision_model", "gemini-3.5-flash")  # 공급자는 그대로, 모델만 따로
    v = llm_mod.get_vision_llm(db)
    assert (v.name, v.model) == ("ku_gateway", "gemini-3.5-flash") and llm_mod.get_llm(db).model == "gpt-5.4-mini"
    appsettings.set(db, "vision_provider", "openai")  # 키 없는 공급자 → 판독 불가
    assert llm_mod.get_vision_llm(db) is None
    appsettings.set(db, "openai_api_key", "sk-x")
    appsettings.set(db, "vision_model", "gpt-vision-x")
    v = llm_mod.get_vision_llm(db)
    assert (v.name, v.model) == ("openai", "gpt-vision-x") and llm_mod.get_llm(db).name == "openai"  # auto 순서상 openai 가 앞섬


def _pdf_with_figure() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 550, 800), "Figure 1. Yield versus temperature.\n\nSome text.",
                                  fontname="korea", fontsize=10)
    return doc.tobytes()


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def run_extraction(client):
    r = client.post(f"{API}/extractions", data={"read_graphs": "true"},
                    files={"file": ("p.pdf", io.BytesIO(_pdf_with_figure()), "application/pdf")}).json()
    return client.get(f"{API}/extractions/{r['id']}").json()


def test_graph_reading_with_any_llm_and_failure_notes(client, fake_llm):
    llm = fake_llm('[{"name": "수율", "value": "85", "unit": "%", "figure": "Figure 1"}]')
    assert client.get(f"{API}/extractions/capabilities").json()["graph_reading_available"]
    ex = run_extraction(client)
    g = [p for p in ex["params"] if p["method"] == "graph"]
    assert g and g[0]["value"] == "85" and g[0]["needs_review"] and "fake-1" in g[0]["context"]
    assert ex["options"]["graph_notes"] == [] and ex["options"]["graph_model"] == "fake:fake-1"
    fake_llm("죄송하지만 이미지를 볼 수 없습니다.")  # 이미지를 지원하지 않는 모델의 흔한 답
    ex = run_extraction(client)
    assert not [p for p in ex["params"] if p["method"] == "graph"]
    assert "JSON 형식이 아니라" in ex["options"]["graph_notes"][0]

    def boom(system, prompt):
        raise llm_mod.LLMError("이 모델은 이미지 입력을 지원하지 않습니다")
    fake_llm(boom)
    assert "그래프 판독 실패" in run_extraction(client)["options"]["graph_notes"][0]


def test_settings_vision_provider_needs_confirmation_and_shows_privacy(client):
    assert client.put(f"{API}/settings", json={"values": {"vision_provider": "gemini"}}).status_code == 409
    s = client.put(f"{API}/settings", json={"values": {"vision_provider": "ollama", "vision_model": "llava"}}).json()
    assert s["values"]["vision_provider"] == "ollama" and s["values"]["vision_model"] == "llava"
    row = next(r for r in s["privacy"] if r["feature"].startswith("그래프"))
    assert row["external"] is False
