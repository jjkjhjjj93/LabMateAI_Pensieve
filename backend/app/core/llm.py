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


def _b64(png: bytes) -> str:
    return base64.b64encode(png).decode()


def openai_user_content(prompt: str, image_png: bytes | None):
    """OpenAI 호환 Chat Completions 의 사용자 메시지(이미지가 있으면 image_url 데이터 URL)."""
    if not image_png:
        return prompt
    return [{"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(image_png)}"}}]


class BaseLLM:
    name = "base"
    is_local = False

    def __init__(self, model: str):
        self.model = model

    def complete(self, system: str, prompt: str, max_tokens: int = 4000, image_png: bytes | None = None) -> str:
        raise NotImplementedError


class AnthropicLLM(BaseLLM):
    name = "anthropic"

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
                                             "data": _b64(image_png)}},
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
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": openai_user_content(prompt, image_png)}]},
            timeout=120,
        )
        if r.status_code >= 400:
            raise LLMError(f"OpenAI API 오류 (HTTP {r.status_code})")
        return (r.json()["choices"][0]["message"]["content"] or "").strip()


KU_GATEWAY_URL = "https://api.baze.co/v1/gateway"
KU_MIN_OUTPUT = 16000  # 추론 모델은 추론 토큰이 max_tokens 에 포함되어, 낮으면 빈 응답이 온다(게이트웨이 문서 권장 16000+)


def ku_error(r: httpx.Response) -> str:
    """고려대학교 API Gateway 오류 응답 → 한국어 안내(키 값은 담지 않는다)."""
    try:
        body = r.json()
    except ValueError:
        body = {}
    detail = body.get("detail") if isinstance(body, dict) else None
    detail = detail if isinstance(detail, dict) else {}
    code = detail.get("code")
    reason = (detail.get("data") or {}).get("reason") if isinstance(detail.get("data"), dict) else None
    sc = r.status_code
    if sc == 401:
        return {"revoked": "API 키가 해지되었습니다. 고려대 API Gateway 화면에서 새 키를 만드세요.",
                "disabled": "API 키가 비활성화되어 있습니다. API Gateway 화면에서 다시 켜거나 다른 키를 쓰세요.",
                "admin_disabled": "조직 관리자가 이 API 키를 비활성화했습니다. 기관 관리자에게 문의하세요.",
                "held": "보안 검토로 보류된 키입니다. 다른 키를 쓰세요."}.get(
            reason, "고려대 API 키가 올바르지 않습니다(HTTP 401). 키를 다시 확인하세요. 키는 발급 화면에 표시된 Base URL에서만 동작합니다.")
    if sc == 402:
        if code == 6010:
            return "남은 크레딧이 이번 요청의 예상 차감액보다 적습니다(HTTP 402). 크레딧을 충전하세요."
        return "고려대 API 크레딧이 소진되었습니다(HTTP 402). 크레딧을 충전하세요."
    if sc == 403:
        return "이 모델은 조직에서 쓸 수 없거나 API로 제공되지 않는 모델입니다(HTTP 403). 모델 목록에서 다른 모델을 고르세요."
    if sc == 404:
        return "모델을 찾을 수 없습니다(HTTP 404). 설정에서 모델 목록을 새로 불러와 다시 고르세요."
    if sc == 429:
        return "고려대 API 호출 한도(회원당 60초에 120건)를 넘었습니다. 잠시 후 다시 시도하세요."
    if sc == 503:
        return "고려대 API Gateway가 점검 중입니다. 잠시 후 다시 시도하세요."
    return f"고려대 API Gateway 오류 (HTTP {sc})"


class KUGatewayLLM(BaseLLM):
    """고려대학교 API Gateway (OpenAI 호환 Chat Completions). 하나의 키로 OpenAI·Anthropic·Gemini·xAI 등 모델을 쓴다."""
    name = "ku_gateway"

    def __init__(self, api_key: str, model: str, base_url: str = KU_GATEWAY_URL):
        super().__init__(model)
        self.api_key, self.base_url = api_key, (base_url or KU_GATEWAY_URL).rstrip("/")

    def _post(self, payload: dict) -> httpx.Response:
        try:
            return httpx.post(f"{self.base_url}/chat/completions/", json=payload, timeout=300,
                              headers={"Authorization": f"Bearer {self.api_key}", "User-Agent": "PENSIEVE/1.0"})
        except httpx.HTTPError as e:
            raise LLMError("고려대 API Gateway에 연결할 수 없습니다. 인터넷 연결을 확인하세요.") from e

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        payload = {"model": self.model, "max_tokens": max(max_tokens, KU_MIN_OUTPUT),
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": openai_user_content(prompt, image_png)}]}
        r = self._post(payload)
        if r.status_code == 402 and payload["max_tokens"] > max_tokens:
            # 게이트웨이는 max_tokens 전체를 출력한다고 보고 크레딧을 예약한다 → 원래 상한으로 한 번 더 시도
            payload = {**payload, "max_tokens": max_tokens}
            r = self._post(payload)
        if r.status_code == 429:
            wait = r.headers.get("retry-after")
            if wait and wait.isdigit() and int(wait) <= 10:
                time.sleep(int(wait))
                r = self._post(payload)
        if r.status_code >= 400:
            raise LLMError(ku_error(r))
        try:
            text = (r.json()["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, ValueError) as e:
            raise LLMError("고려대 API Gateway 응답을 해석할 수 없습니다.") from e
        if not text:
            raise LLMError("모델이 빈 응답을 돌려주었습니다. 다른 모델을 골라 보세요.")
        return text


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
                  "contents": [{"role": "user", "parts": ([{"inlineData": {"mimeType": "image/png", "data": _b64(image_png)}}]
                                                          if image_png else []) + [{"text": prompt}]}],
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
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": prompt, **({"images": [_b64(image_png)]} if image_png else {})}]},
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


def _build(db, provider: str, model: str = "") -> BaseLLM | None:
    """공급자 이름 → LLM. 키가 없거나(로컬은 실행 중이 아니면) None. model 을 주면 그 모델을 쓴다."""
    g = lambda k: appsettings.get(db, k)  # noqa: E731
    if provider == "ollama":
        return OllamaLLM(g("ollama_base_url"), model or g("ollama_model")) if ollama_available(g("ollama_base_url")) else None
    if provider == "anthropic":
        return AnthropicLLM(g("anthropic_api_key"), model or g("anthropic_model")) if g("anthropic_api_key") else None
    if provider == "openai":
        return OpenAILLM(g("openai_api_key"), model or g("openai_model")) if g("openai_api_key") else None
    if provider == "gemini":
        return GeminiLLM(g("gemini_api_key"), model or g("gemini_model")) if g("gemini_api_key") else None
    if provider == "ku_gateway":
        return (KUGatewayLLM(g("ku_gateway_api_key"), model or g("ku_gateway_model"), g("ku_gateway_base_url"))
                if g("ku_gateway_api_key") else None)
    return None


VISION_PROVIDERS = ("anthropic", "openai", "gemini", "ku_gateway", "ollama")


def get_vision_llm(db) -> BaseLLM | None:
    """그래프 판독용 LLM. 설정하지 않았으면 기본 LLM 을 쓴다.
    이미지를 지원하는지는 공급자·모델마다 다르며, 사용자가 모델을 골라 판단한다(지원하지 않으면 판독 결과가 비거나 오류)."""
    if _override is not None:
        return _override
    provider = appsettings.get(db, "vision_provider")
    model = appsettings.get(db, "vision_model")
    if provider in VISION_PROVIDERS:
        return _build(db, provider, model)
    base = get_llm(db)
    if base is not None and model:
        return _build(db, base.name, model) or base
    return base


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
    builders = {p: (lambda p=p: _build(db, p)) for p in ("anthropic", "openai", "gemini", "ku_gateway")}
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
