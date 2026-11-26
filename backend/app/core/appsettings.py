"""설정 화면에서 바꿀 수 있는 값. DB(app_settings)에 저장된 값이 환경 변수보다 우선한다.
비밀 값(API 키)은 암호화하여 저장한다."""
from ..config import get_settings
from ..models import AppSetting
from . import crypto

SECRET_KEYS = {
    "anthropic_api_key", "openai_api_key", "gemini_api_key", "kosha_api_key", "law_oc",
    "semantic_scholar_api_key", "ncbi_api_key", "google_client_secret",
    "calendar_ical_urls", "ku_gateway_api_key",  # iCal 비공개 주소(아는 사람 누구나 일정을 볼 수 있으므로 암호화)
}
PLAIN_KEYS = {
    "llm_provider", "anthropic_model", "openai_model", "gemini_model", "ollama_base_url", "ollama_model",
    "embedding_provider", "embedding_model", "google_client_id", "contact_email", "literature_sources",
    "sensitive_local_only", "external_llm_confirmed", "language", "google_tasks_sync",
    "ku_gateway_model", "ku_gateway_base_url", "vision_provider", "vision_model",
}


def get(db, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    if row is not None and row.value != "":
        return crypto.decrypt(row.value) if row.encrypted else row.value
    val = getattr(get_settings(), key, None)
    if val is None or val == "":
        return default
    return str(val)


def set(db, key: str, value: str):
    if key not in SECRET_KEYS | PLAIN_KEYS:
        raise KeyError(key)
    enc = key in SECRET_KEYS
    row = db.get(AppSetting, key)
    stored = crypto.encrypt(value) if (enc and value) else value
    if row is None:
        db.add(AppSetting(key=key, value=stored, encrypted=enc))
    else:
        row.value, row.encrypted = stored, enc
    db.commit()


def get_bool(db, key: str, default=False) -> bool:
    v = get(db, key, "")
    return default if v == "" else v.lower() in ("1", "true", "yes", "on")
