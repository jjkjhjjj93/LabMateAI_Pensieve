"""LLM 공급자별 모델 목록 — 설정 화면의 드롭다운용.

키가 있으면 공급자 API 에서 실제로 쓸 수 있는 목록을 받아 오고(live), 받지 못하면 기본 목록(builtin)을 준다.
목록에 없는 모델은 화면에서 '직접 입력'으로 넣는다."""
import hashlib
import threading
import time

import httpx

from . import appsettings
from .llm import KU_GATEWAY_URL

# 기본 목록. 고려대 게이트웨이는 문서(docs.factchat.kr, 2026-11-10 기준 '사용 가능 모델') 그대로다.
KU_MODELS = [
    # Anthropic
    ("claude-opus-5-5", "Claude Opus 5.5", "claude"), ("claude-sonnet-5-5", "Claude Sonnet 5.5", "claude"),
    ("claude-haiku-5-5", "Claude Haiku 5.5", "claude"), ("claude-fable-5-2", "Claude Fable 5.2", "claude"),
    ("claude-fable-5-1", "Claude Fable 5.1", "claude"), ("claude-fable-5", "Claude Fable 5", "claude"),
    ("claude-opus-5", "Claude Opus 5", "claude"), ("claude-sonnet-5", "Claude Sonnet 5", "claude"),
    ("claude-opus-4-8", "Claude 4.8 Opus", "claude"), ("claude-opus-4-7", "Claude 4.7 Opus", "claude"),
    ("claude-opus-4-6", "Claude 4.6 Opus", "claude"), ("claude-sonnet-4-6", "Claude 4.6 Sonnet", "claude"),
    ("claude-haiku-4-5-20251001", "Claude 4.5 Haiku", "claude"),
    # OpenAI
    ("gpt-6.1-sol", "GPT-6.1 Sol", "openai"), ("gpt-6.1-terra", "GPT-6.1 Terra", "openai"), ("gpt-6-astra", "GPT-6 Astra", "openai"),
    ("gpt-6-sol", "GPT-6 Sol", "openai"), ("gpt-6-luna", "GPT-6 Luna", "openai"), ("gpt-5.6-sol", "GPT-5.6 Sol", "openai"),
    ("gpt-5.6-terra", "GPT-5.6 Terra", "openai"), ("gpt-5.6-luna", "GPT-5.6 Luna", "openai"), ("gpt-5.5", "GPT-5.5", "openai"),
    ("gpt-5.4", "GPT-5.4", "openai"), ("gpt-5.4-mini", "GPT-5.4 mini", "openai"), ("gpt-5.4-nano", "GPT-5.4 nano", "openai"),
    ("gpt-5.4-pro", "GPT-5.4 Pro", "openai"), ("gpt-5.2", "GPT-5.2", "openai"), ("gpt-5.2-pro", "GPT-5.2 Pro", "openai"),
    ("gpt-5.1", "GPT-5.1", "openai"),
    # Google Gemini
    ("gemini-4-carbon", "Gemini 4 Carbon", "gemini"), ("gemini-4-neon", "Gemini 4 Neon", "gemini"),
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen", "gemini"), ("gemini-4-argon", "Gemini 4 Argon", "gemini"),
    ("gemini-3.1-pro-preview", "Gemini 3.1 Pro", "gemini"), ("gemini-3.8-flash", "Gemini 3.8 Flash", "gemini"),
    ("gemini-3.7-flash", "Gemini 3.7 Flash", "gemini"), ("gemini-3.6-flash", "Gemini 3.6 Flash", "gemini"),
    ("gemini-3.5-flash", "Gemini 3.5 Flash", "gemini"), ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "gemini"),
    ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite", "gemini"),
    # xAI
    ("grok-4.7", "Grok 4.7", "xai"), ("grok-4.6", "Grok 4.6", "xai"), ("grok-4.5", "Grok 4.5", "xai"), ("grok-4-1-fast", "Grok 4.1 Fast", "xai"),
    # 국내·기타
    ("solar-pro4", "Solar Pro 4", "upstage"), ("solar-mini4", "Solar Mini 4", "upstage"), ("solar-pro3", "Solar Pro 3", "upstage"),
    ("deepseek-v4-pro", "DeepSeek V4 Pro", "deepseek"), ("deepseek-v4.1-flash", "DeepSeek V4.1 Flash", "deepseek"),
    ("glm-5.3", "GLM-5.3", "zhipu"), ("glm-5.3-flash", "GLM-5.3-Flash", "zhipu"), ("glm-5.2", "GLM-5.2", "zhipu"),
    ("kimi-k3", "Kimi K3", "moonshot"), ("google/gemma-4-31B-it", "Gemma 4", "google"),
]
BUILTIN = {
    "anthropic": [("claude-opus-5-5", "Claude Opus 5.5", "anthropic"), ("claude-sonnet-5-5", "Claude Sonnet 5.5", "anthropic"),
                  ("claude-haiku-5-5", "Claude Haiku 5.5", "anthropic"), ("claude-fable-5-2", "Claude Fable 5.2", "anthropic"),
                  ("claude-opus-5", "Claude Opus 5", "anthropic"), ("claude-sonnet-5", "Claude Sonnet 5", "anthropic"),
                  ("claude-opus-4-8", "Claude Opus 4.8", "anthropic")],
    # 아래 두 목록은 고려대 게이트웨이 문서에 실린 같은 회사의 모델 ID(참고용)다. 키를 넣으면 실제 목록으로 바뀐다.
    "openai": [m for m in KU_MODELS if m[2] == "openai"],
    "gemini": [m for m in KU_MODELS if m[2] == "gemini"],
    "ku_gateway": KU_MODELS,
    "ollama": [("llama3.1", "Llama 3.1", "ollama"), ("qwen3", "Qwen 3", "ollama"), ("gemma3", "Gemma 3", "ollama")],
}
BUILTIN_NOTE = {
    "ku_gateway": "고려대 API Gateway 문서(2026-11-10 기준) 목록입니다. 조직·그룹 권한에 따라 실제로 쓸 수 있는 모델은 다를 수 있습니다.",
    "openai": "키가 없어 참고용 목록을 보여줍니다. 키를 넣고 새로고침하면 실제 목록을 불러옵니다.",
    "gemini": "키가 없어 참고용 목록을 보여줍니다. 키를 넣고 새로고침하면 실제 목록을 불러옵니다.",
    "anthropic": "키가 없어 기본 목록을 보여줍니다. 키를 넣고 새로고침하면 실제 목록을 불러옵니다.",
    "ollama": "Ollama가 실행 중이 아니어서 예시 목록을 보여줍니다. 먼저 ‘ollama pull 모델이름’으로 모델을 받으세요.",
}
CACHE_TTL = 600
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
_SKIP_OPENAI = ("embedding", "tts", "whisper", "dall-e", "audio", "realtime", "image", "transcribe", "moderation", "search", "davinci", "babbage")


def _rows(items):
    return [{"id": i, "label": label, "owner": owner} for i, label, owner in items]


def _live(provider: str, key: str, base_url: str) -> list[dict]:
    ua = {"User-Agent": "PENSIEVE/1.0"}
    if provider == "ku_gateway":
        r = httpx.get(f"{(base_url or KU_GATEWAY_URL).rstrip('/')}/models/", params={"type": "llm"},
                      headers={"Authorization": f"Bearer {key}", **ua}, timeout=20)
        if r.status_code >= 400:
            from .llm import ku_error

            raise RuntimeError(ku_error(r))
        data = r.json().get("data", [])
        return [{"id": m["id"], "label": m["id"], "owner": m.get("owned_by", "")} for m in data
                if m.get("id") and m.get("type", "llm") == "llm"]
    if provider == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=key, timeout=20, max_retries=1)
        return [{"id": m.id, "label": getattr(m, "display_name", "") or m.id, "owner": "anthropic"} for m in client.models.list()]
    if provider == "openai":
        r = httpx.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}", **ua}, timeout=20)
        r.raise_for_status()
        ids = sorted({m["id"] for m in r.json().get("data", []) if not any(x in m["id"] for x in _SKIP_OPENAI)}, reverse=True)
        return [{"id": i, "label": i, "owner": "openai"} for i in ids]
    if provider == "gemini":
        r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key, **ua},
                      params={"pageSize": 200}, timeout=20)
        r.raise_for_status()
        return [{"id": m["name"].removeprefix("models/"), "label": m.get("displayName") or m["name"], "owner": "google"}
                for m in r.json().get("models", []) if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    if provider == "ollama":
        r = httpx.get(f"{(base_url or 'http://localhost:11434').rstrip('/')}/api/tags", timeout=3)
        r.raise_for_status()
        return [{"id": m["name"], "label": m["name"], "owner": "ollama"} for m in r.json().get("models", [])]
    raise ValueError(provider)


def list_models(db, provider: str, api_key: str = "", base_url: str = "", refresh: bool = False) -> dict:
    """{models: [{id,label,owner}], source: 'live'|'builtin', message}"""
    if provider not in BUILTIN:
        raise ValueError(f"알 수 없는 공급자: {provider}")
    key_name = {"anthropic": "anthropic_api_key", "openai": "openai_api_key", "gemini": "gemini_api_key",
                "ku_gateway": "ku_gateway_api_key"}.get(provider)
    key = api_key or (appsettings.get(db, key_name) if key_name else "")
    base = base_url or appsettings.get(db, {"ku_gateway": "ku_gateway_base_url", "ollama": "ollama_base_url"}.get(provider, ""), "")
    builtin = {"models": _rows(BUILTIN[provider]), "source": "builtin", "message": BUILTIN_NOTE[provider]}
    if key_name and not key:
        return builtin
    ck = hashlib.sha256(f"{provider}|{key}|{base}".encode()).hexdigest()
    with _lock:
        hit = _cache.get(ck)
        if hit and not refresh and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    try:
        models = _live(provider, key, base)
    except Exception as e:  # noqa: BLE001 — 목록을 못 받아도 기본 목록과 직접 입력으로 쓸 수 있다
        msg = str(e) if provider == "ku_gateway" and isinstance(e, RuntimeError) else f"모델 목록을 불러오지 못했습니다({type(e).__name__})."
        return {**builtin, "message": f"{msg} 기본 목록을 보여줍니다."}
    if not models:
        return {**builtin, "message": "공급자가 빈 목록을 돌려주었습니다. 기본 목록을 보여줍니다."}
    out = {"models": models, "source": "live", "message": f"계정에서 쓸 수 있는 모델 {len(models)}개"}
    with _lock:
        _cache[ck] = (time.time(), out)
    return out
