"""설정, 프라이버시 현황, 작업 상태 API."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..core import appsettings, crypto, embedding as emb_mod, llm as llm_mod
from ..db import get_db
from ..models import Job
from ..services import gcal

router = APIRouter()
EXTERNAL_LLM_KEYS = {"anthropic_api_key", "openai_api_key", "gemini_api_key", "ku_gateway_api_key"}
PROVIDER_NAMES = {"anthropic": "Anthropic (Claude)", "openai": "OpenAI", "gemini": "Google Gemini", "ollama": "Ollama (로컬)",
                  "ku_gateway": "고려대학교 API Gateway"}


def _dest(llm) -> tuple[str, bool]:
    if llm is None:
        return "전송 없음 (LLM 미설정)", False
    if llm.is_local:
        return f"이 컴퓨터의 로컬 모델 ({llm.model})", False
    d = f"{PROVIDER_NAMES.get(llm.name, llm.name)} API ({llm.model})"
    if llm.name == "ku_gateway":
        d += " → 모델 제공업체(OpenAI·Anthropic·Google 등)"
    return d, True


def _privacy(llm, embedder, vision=None) -> list[dict]:
    """어떤 데이터가 어디로 전송되는지 — 설정 화면에 그대로 표시한다."""
    if llm is None:
        dest, ext = "전송 없음 (LLM 미설정)", False
    elif llm.is_local:
        dest, ext = f"이 컴퓨터의 로컬 모델 ({llm.model})", False
    else:
        dest, ext = f"{PROVIDER_NAMES.get(llm.name, llm.name)} API ({llm.model})", True
        if llm.name == "ku_gateway":
            dest += " → 모델 제공업체(OpenAI·Anthropic·Google 등)"
    rows = [
        ("문헌 요약", "공개 논문의 제목·초록", dest, ext),
        ("키워드 추천", "입력한 연구 설명 문장", dest, ext),
        ("선호 프로필 분석", "피드백한 논문의 제목·저널·초록", dest, ext),
        ("내 기록 Q&A (RAG)", "질문과 검색된 노트·파일 발췌 (민감 표시 자료 제외)", dest, ext),
        ("수치 질의", "표의 열 이름·예시 행 3개·범주 값 (민감 표시 자료 제외)", dest, ext),
        ("법령 해설", "공개 법령 조문", dest, ext),
        ("그래프 수치 판독(옵션)", "PDF 페이지 이미지", *_dest(vision)),
        ("임베딩(검색 색인)", "노트·파일 청크 텍스트",
         "이 컴퓨터에서 계산" if embedder.is_local else f"외부 임베딩 API ({embedder.name}) — 민감 자료는 로컬 계산", not embedder.is_local),
        ("민감 표시 프로젝트·파일", "노트·파일 내용", "외부로 전송하지 않음 (로컬 임베딩·로컬 LLM만 사용)", False),
        ("일정 (iCal 주소)", "보내는 데이터 없음 — 캘린더 서버에서 일정을 읽어 오기만 함", "연구 데이터 전송 없음", False),
    ]
    return [{"feature": f, "data": d, "destination": to, "external": e} for f, d, to, e in rows]


@router.get("/settings")
def get_settings_api(db=Depends(get_db)):
    g = lambda k: appsettings.get(db, k)  # noqa: E731
    llm = llm_mod.get_llm(db)
    vision = llm_mod.get_vision_llm(db)
    embedder = emb_mod.get_embedder(db)
    acc = gcal.account(db)
    return {
        "values": {k: g(k) for k in sorted(appsettings.PLAIN_KEYS) if k != "external_llm_confirmed"},
        "secrets": {k: {"set": bool(g(k)), "masked": crypto.mask(g(k))} for k in sorted(appsettings.SECRET_KEYS)},
        "llm": {"active": {"provider": llm.name, "model": llm.model, "is_local": llm.is_local} if llm else None,
                "vision": {"provider": vision.name, "model": vision.model, "is_local": vision.is_local} if vision else None,
                "ollama_available": llm_mod.ollama_available(g("ollama_base_url"))},
        "embedding": {"name": embedder.name, "is_local": embedder.is_local},
        "google": {"configured": bool(g("google_client_id") and g("google_client_secret")), "connected": acc is not None,
                   "email": acc.email if acc else "", "scopes": gcal.scopes(db)},
        "privacy": _privacy(llm, embedder, vision),
    }


class SettingsIn(BaseModel):
    values: dict[str, str]
    confirm_external: bool = False


@router.put("/settings")
def put_settings(body: SettingsIn, db=Depends(get_db)):
    unknown = [k for k in body.values if k not in appsettings.PLAIN_KEYS | appsettings.SECRET_KEYS or k == "external_llm_confirmed"]
    if unknown:
        raise HTTPException(422, f"알 수 없는 설정: {', '.join(unknown)}")
    # 연구 데이터가 외부 LLM/임베딩으로 나가게 되는 변경은 사용자 확인을 받은 뒤에만 적용한다
    enables_external = (any(k in EXTERNAL_LLM_KEYS and v for k, v in body.values.items())
                        or body.values.get("llm_provider") in ("anthropic", "openai", "gemini", "ku_gateway")
                        or body.values.get("vision_provider") in ("anthropic", "openai", "gemini", "ku_gateway")
                        or body.values.get("embedding_provider") in ("openai", "ku_gateway"))
    if enables_external and not body.confirm_external:
        raise HTTPException(409, detail={
            "needs_confirmation": True,
            "message": "이 설정을 저장하면 논문 초록, 질문, 검색된 노트·파일 발췌가 외부 LLM 공급자로 전송됩니다. "
                       "민감 표시한 프로젝트·파일은 전송하지 않습니다. 계속할까요?"})
    for k, v in body.values.items():
        appsettings.set(db, k, v.strip())
    if enables_external:
        appsettings.set(db, "external_llm_confirmed", "true")
    emb_mod._cache.clear()
    return get_settings_api(db)


class ModelsIn(BaseModel):
    provider: str
    api_key: str = ""     # 아직 저장하지 않은 키로 목록을 볼 때(서버에 저장하지 않음)
    base_url: str = ""
    refresh: bool = False


@router.post("/llm/models")
def llm_models(body: ModelsIn, db=Depends(get_db)):
    from ..core import llm_models as lm

    try:
        return lm.list_models(db, body.provider, body.api_key.strip(), body.base_url.strip(), body.refresh)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/jobs/{job_id}")
def job_status(job_id: int, db=Depends(get_db)):
    j = db.get(Job, job_id)
    if j is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다.")
    return {"id": j.id, "kind": j.kind, "status": j.status, "progress": j.progress, "message": j.message, "result": j.result}


@router.get("/health")
def health():
    from ..config import get_settings

    return {"status": "ok", "demo": get_settings().pensieve_demo}
