"""LLM 추상화 계층. 공급자를 교체할 수 있도록 complete() 하나만 노출한다.

- Anthropic: 공식 SDK 사용
- OpenAI / Gemini / Ollama: REST(httpx)
- 설정이 없으면 None 을 돌려주고, 호출부는 LLM 없이 동작하는 대체 경로를 쓴다.
"""
import base64
import hashlib
import json
import logging
import re
import time

import httpx

from ..models import LlmCache
from . import appsettings

log = logging.getLogger("pensieve.llm")


class LLMError(RuntimeError):
    pass


class BaseLLM:
    name = "base"
    is_local = False
    supports_vision = False

    def __init__(self, model: str):
        self.model = model

    def complete(self, system: str, prompt: str, max_tokens: int = 4000, image_png: bytes | None = None) -> str:
        raise NotImplementedError


class AnthropicLLM(BaseLLM):
    name = "anthropic"
    supports_vision = True

    def __init__(self, api_key: str, model: str):
        super().__init__(model)
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.Anthropic(api_key=api_key)

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        content = prompt
        if image_png:
            content = [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                             "data": base64.b64encode(image_png).decode()}},
                {"type": "text", "text": prompt},
            ]
        a = self._anthropic
        try:
            # 정책상 거절 시 서버 측에서 대체 모델로 재시도하도록 fallbacks 를 켠다.
            resp = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": content}],
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except a.AuthenticationError as e:
            raise LLMError("Anthropic API 키가 올바르지 않습니다.") from e
        except a.RateLimitError as e:
            raise LLMError("Anthropic API 호출 한도를 초과했습니다. 잠시 후 다시 시도하세요.") from e
        except a.APIStatusError as e:
            raise LLMError(f"Anthropic API 오류 (HTTP {e.status_code})") from e
        except a.APIConnectionError as e:
            raise LLMError("Anthropic API에 연결할 수 없습니다.") from e
        if resp.stop_reason == "refusal":
            raise LLMError("모델이 이 요청에 대한 응답을 거절했습니다.")
        return "".join(b.text for b in resp.content if b.type == "text").strip()


class OpenAILLM(BaseLLM):
    name = "openai"

    def __init__(self, api_key: str, model: str, base_url="https://api.openai.com/v1"):
        super().__init__(model)
        self.api_key, self.base_url = api_key, base_url

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        r = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "max_completion_tokens": max_tokens,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            timeout=120,
        )
        if r.status_code >= 400:
            raise LLMError(f"OpenAI API 오류 (HTTP {r.status_code})")
        return (r.json()["choices"][0]["message"]["content"] or "").strip()


class GeminiLLM(BaseLLM):
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        super().__init__(model)
        self.api_key = api_key

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        r = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                  "generationConfig": {"maxOutputTokens": max_tokens}},
            timeout=120,
        )
        if r.status_code >= 400:
            raise LLMError(f"Gemini API 오류 (HTTP {r.status_code})")
        try:
            cand = r.json()["candidates"][0]
        except (KeyError, IndexError) as e:
            raise LLMError("Gemini 응답을 해석할 수 없습니다.") from e
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", [])
                       if not p.get("thought")).strip()
        if not text:  # 안전 필터 차단, 출력 한도 초과(사고 토큰 포함) 등
            raise LLMError(f"Gemini가 빈 응답을 돌려주었습니다 (finishReason={cand.get('finishReason', '알 수 없음')}).")
        return text


class OllamaLLM(BaseLLM):
    name = "ollama"
    is_local = True

    def __init__(self, base_url: str, model: str):
        super().__init__(model)
        self.base_url = base_url.rstrip("/")

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        try:
            r = httpx.post(
                f"{self.base_url}/api/chat",
                json={"model": self.model, "stream": False, "options": {"num_predict": max_tokens},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
                timeout=300,
            )
        except httpx.HTTPError as e:
            raise LLMError("로컬 LLM(Ollama)에 연결할 수 없습니다.") from e
        if r.status_code >= 400:
            raise LLMError(f"Ollama 오류 (HTTP {r.status_code})")
        return r.json()["message"]["content"].strip()


_ollama_probe = {"at": 0.0, "ok": False, "url": ""}


def ollama_available(base_url: str) -> bool:
    if _ollama_probe["url"] == base_url and time.time() - _ollama_probe["at"] < 60:
        return _ollama_probe["ok"]
    try:
        ok = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.0).status_code == 200
    except httpx.HTTPError:
        ok = False
    _ollama_probe.update(at=time.time(), ok=ok, url=base_url)
    return ok


# 테스트에서 가짜 LLM 을 주입할 수 있는 훅
_override = None


def set_override(llm):
    global _override
    _override = llm


def get_llm(db, local_only: bool = False) -> BaseLLM | None:
    """현재 설정에 맞는 LLM. local_only=True 면 로컬 모델만 허용한다(민감 자료용)."""
    if _override is not None:
        return None if (local_only and not _override.is_local) else _override
    g = lambda k: appsettings.get(db, k)  # noqa: E731
    provider = g("llm_provider") or "auto"
    ollama = lambda: (OllamaLLM(g("ollama_base_url"), g("ollama_model"))  # noqa: E731
                      if ollama_available(g("ollama_base_url")) else None)
    if provider == "none":
        return None
    if local_only or provider == "ollama":
        return ollama()
    builders = {
        "anthropic": lambda: AnthropicLLM(g("anthropic_api_key"), g("anthropic_model")) if g("anthropic_api_key") else None,
        "openai": lambda: OpenAILLM(g("openai_api_key"), g("openai_model")) if g("openai_api_key") else None,
        "gemini": lambda: GeminiLLM(g("gemini_api_key"), g("gemini_model")) if g("gemini_api_key") else None,
    }
    if provider in builders:
        return builders[provider]()
    for b in builders.values():  # auto: 입력된 키가 있는 공급자 우선, 없으면 로컬
        llm = b()
        if llm:
            return llm
    return ollama()


def cached_complete(db, llm: BaseLLM, system: str, prompt: str, max_tokens: int = 4000) -> str:
    """같은 (모델, 프롬프트) 호출은 캐시에서 돌려준다 — 같은 문헌을 중복 요약하지 않기 위함."""
    key = hashlib.sha256(f"{llm.name}|{llm.model}|{system}|{prompt}".encode()).hexdigest()
    row = db.get(LlmCache, key)
    if row:
        return row.response
    out = llm.complete(system, prompt, max_tokens=max_tokens)
    db.merge(LlmCache(key_hash=key, response=out))
    db.commit()
    return out


def parse_json(text: str):
    """LLM 출력에서 JSON 을 꺼낸다(코드 펜스·앞뒤 설명 허용)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if m:
            return json.loads(m.group(1))
        raise
