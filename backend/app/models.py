"""DB 스키마. 모든 테이블에 user_id 를 두어 다중 사용자로 확장할 수 있게 한다(현재 기본값 1)."""
from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Mixin:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, default=1, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


# ---- 관심 영역 ----
class InterestSet(Mixin, Base):
    __tablename__ = "interest_sets"
    name: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    free_text: Mapped[str] = mapped_column(Text, default="")
    keywords: Mapped[list["InterestKeyword"]] = relationship(cascade="all, delete-orphan", back_populates="set")


class InterestKeyword(Mixin, Base):
    __tablename__ = "interest_keywords"
    set_id: Mapped[int] = mapped_column(ForeignKey("interest_sets.id", ondelete="CASCADE"))
    term: Mapped[str] = mapped_column(String(200))
    term_ko: Mapped[str] = mapped_column(String(200), default="")
    category_path: Mapped[str] = mapped_column(String(300), default="")
    weight: Mapped[str] = mapped_column(String(10), default="normal")  # high|normal|low
    source: Mapped[str] = mapped_column(String(20), default="dictionary")  # dictionary|llm|manual
    set: Mapped[InterestSet] = relationship(back_populates="keywords")


# ---- 문헌 / 추천 ----
class Paper(Mixin, Base):
    __tablename__ = "papers"
    doi: Mapped[str | None] = mapped_column(String(300), unique=True, nullable=True)
    title: Mapped[str] = mapped_column(Text)
    title_key: Mapped[str] = mapped_column(String(300), index=True, default="")
    authors: Mapped[list] = mapped_column(JSON, default=list)
    journal: Mapped[str] = mapped_column(String(500), default="")
    published_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    abstract: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    oa_pdf_url: Mapped[str] = mapped_column(Text, default="")
    sources: Mapped[list] = mapped_column(JSON, default=list)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    embed_model: Mapped[str] = mapped_column(String(100), default="")


class PaperSearch(Mixin, Base):
    """문헌 직접 검색 기록. 결과 문헌은 papers 에 저장되지만 관심 세트(paper_sets)에는 넣지 않는다(추천 목록과 분리)."""
    __tablename__ = "paper_searches"
    query: Mapped[str] = mapped_column(Text)
    options: Mapped[dict] = mapped_column(JSON, default=dict)   # {years, sources}
    plan: Mapped[dict] = mapped_column(JSON, default=dict)      # {queries, keywords, intent, planner, ...}
    results: Mapped[list] = mapped_column(JSON, default=list)   # [{paper_id, score, relevance, personal, ai, ai_reason, ...}]
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|error
    message: Mapped[str] = mapped_column(Text, default="")
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PaperSet(Base):
    __tablename__ = "paper_sets"
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("interest_sets.id", ondelete="CASCADE"), primary_key=True)


class PaperSummary(Mixin, Base):
    __tablename__ = "paper_summaries"
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(20))
    lang: Mapped[str] = mapped_column(String(5), default="ko")
    summary: Mapped[str] = mapped_column(Text)


class Feedback(Mixin, Base):
    __tablename__ = "feedback"
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id", ondelete="CASCADE"), unique=True)
    verdict: Mapped[str] = mapped_column(String(10))  # like|dislike
    reason_tags: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    rank_at_feedback: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PreferenceProfile(Mixin, Base):
    __tablename__ = "preference_profile"
    positive: Mapped[dict] = mapped_column(JSON, default=dict)
    negative: Mapped[dict] = mapped_column(JSON, default=dict)
    edited_by_user: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)


class RecMetric(Mixin, Base):
    __tablename__ = "rec_metrics"
    batch_date: Mapped[date] = mapped_column(Date, index=True)
    top_n: Mapped[int] = mapped_column(Integer)
    rated: Mapped[int] = mapped_column(Integer, default=0)
    liked: Mapped[int] = mapped_column(Integer, default=0)
    like_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    cold_start: Mapped[bool] = mapped_column(Boolean, default=True)


# ---- 프로젝트 / 노트 / 파일 ----
class Project(Mixin, Base):
    __tablename__ = "projects"
    name: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|on_hold|done
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    keywords: Mapped[list] = mapped_column(JSON, default=list)  # 연결된 관심 키워드(term 목록)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    milestones: Mapped[list["Milestone"]] = relationship(cascade="all, delete-orphan")


class Milestone(Mixin, Base):
    __tablename__ = "milestones"
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300))
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)


class Note(Mixin, Base):
    __tablename__ = "notes"
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    body_md: Mapped[str] = mapped_column(Text, default="")
    note_date: Mapped[date] = mapped_column(Date)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    structured: Mapped[dict] = mapped_column(JSON, default=dict)  # {conditions:[{name,value,unit}], results:[...]}


class File(Mixin, Base):
    __tablename__ = "files"
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    note_id: Mapped[int | None] = mapped_column(ForeignKey("notes.id", ondelete="SET NULL"), nullable=True)
    filename: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(20), default="other")
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    versions: Mapped[list["FileVersion"]] = relationship(cascade="all, delete-orphan", order_by="FileVersion.version_no")


class FileVersion(Mixin, Base):
    __tablename__ = "file_versions"
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"))
    version_no: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(600))
    source_note: Mapped[str] = mapped_column(Text, default="")  # 원본 출처 기록


# ---- RAG ----
class Chunk(Mixin, Base):
    __tablename__ = "chunks"
    source_type: Mapped[str] = mapped_column(String(20), index=True)  # note|pdf|table|code|text|msds|law
    source_id: Mapped[int] = mapped_column(Integer, index=True)  # note.id / file.id / msds.id / law.id
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    doc_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    local_only: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    embed_model: Mapped[str] = mapped_column(String(100), default="")


class ChatSession(Mixin, Base):
    __tablename__ = "chat_sessions"
    title: Mapped[str] = mapped_column(String(300), default="새 대화")
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = 전체 범위
    messages: Mapped[list["ChatMessage"]] = relationship(cascade="all, delete-orphan", order_by="ChatMessage.id")


class ChatMessage(Mixin, Base):
    __tablename__ = "chat_messages"
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


# ---- 할 일 / 일정 ----
class LocalEvent(Mixin, Base):
    """Pensieve 안에만 저장되는 '내 일정'. Google 캘린더에는 쓰지 않는다.
    시각은 앱 시간대(설정 timezone)의 벽시계 시각으로 저장한다. 종일 일정의 end 는 마지막 날 다음 날 0시(배타적)."""
    __tablename__ = "local_events"
    title: Mapped[str] = mapped_column(String(300))
    start: Mapped[datetime] = mapped_column(DateTime, index=True)
    end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    location: Mapped[str] = mapped_column(String(300), default="")
    memo: Mapped[str] = mapped_column(Text, default="")
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)


class Todo(Mixin, Base):
    __tablename__ = "todos"
    title: Mapped[str] = mapped_column(String(500))
    priority: Mapped[str] = mapped_column(String(10), default="normal")  # high|normal|low
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    origin: Mapped[str] = mapped_column(String(20), default="manual")  # manual|note|google_tasks
    origin_ref: Mapped[str] = mapped_column(String(200), default="")


class OAuthAccount(Mixin, Base):
    __tablename__ = "oauth_accounts"
    provider: Mapped[str] = mapped_column(String(20))
    email: Mapped[str] = mapped_column(String(300), default="")
    scopes: Mapped[str] = mapped_column(Text, default="")
    token_encrypted: Mapped[str] = mapped_column(Text)


# ---- 안전 / 법령 ----
class MsdsRecord(Mixin, Base):
    __tablename__ = "msds_records"
    substance: Mapped[str] = mapped_column(String(300))
    cas_no: Mapped[str] = mapped_column(String(50), default="")
    source: Mapped[str] = mapped_column(String(20))  # kosha|upload
    source_url: Mapped[str] = mapped_column(Text, default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    sections: Mapped[dict] = mapped_column(JSON, default=dict)  # ghs, handling, first_aid, exposure
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    indexed: Mapped[bool] = mapped_column(Boolean, default=False)


class LawBookmark(Mixin, Base):
    __tablename__ = "law_bookmarks"
    law_id: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(20), default="law")
    title: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(100), default="")
    effective_date: Mapped[str] = mapped_column(String(20), default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    indexed: Mapped[bool] = mapped_column(Boolean, default=False)


# ---- Figure / 데이터 추출 ----
class Extraction(Mixin, Base):
    __tablename__ = "extractions"
    title: Mapped[str] = mapped_column(String(500), default="")
    file_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    paper_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(600), default="")
    source_note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    figures: Mapped[list["ExtractedFigure"]] = relationship(cascade="all, delete-orphan")
    params: Mapped[list["ExtractedParam"]] = relationship(cascade="all, delete-orphan")


class ExtractedFigure(Mixin, Base):
    __tablename__ = "extracted_figures"
    extraction_id: Mapped[int] = mapped_column(ForeignKey("extractions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10), default="figure")  # figure|table
    figure_no: Mapped[str] = mapped_column(String(20))
    caption: Mapped[str] = mapped_column(Text, default="")
    page: Mapped[int] = mapped_column(Integer)
    thumbnail_key: Mapped[str] = mapped_column(String(600), default="")
    source_ref: Mapped[str] = mapped_column(Text, default="")


class ExtractedParam(Mixin, Base):
    __tablename__ = "extracted_params"
    extraction_id: Mapped[int] = mapped_column(ForeignKey("extractions.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    value: Mapped[str] = mapped_column(String(200))
    unit: Mapped[str] = mapped_column(String(50), default="")
    context: Mapped[str] = mapped_column(Text, default="")
    source_page: Mapped[int] = mapped_column(Integer, default=0)
    source_ref: Mapped[str] = mapped_column(String(200), default="")
    method: Mapped[str] = mapped_column(String(20), default="text")  # text|table|llm|graph
    needs_review: Mapped[bool] = mapped_column(Boolean, default=True)
    verified_by_user: Mapped[bool] = mapped_column(Boolean, default=False)


# ---- 시스템 ----
class Job(Mixin, Base):
    __tablename__ = "jobs"
    kind: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|error
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class LlmCache(Base):
    __tablename__ = "llm_cache"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    response: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)


# ---- 실험 최적화 (LHS + 베이지안 최적화) ----
class OptCampaign(Mixin, Base):
    __tablename__ = "opt_campaigns"
    name: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict] = mapped_column(JSON, default=dict)          # 정리된 설정(모듈 1)
    config_version: Mapped[int] = mapped_column(Integer, default=1)
    config_history: Mapped[list] = mapped_column(JSON, default=list)  # [{version, config, at, note}]
    status: Mapped[str] = mapped_column(String(20), default="setup")  # setup|initial|running|confirming|done
    design: Mapped[dict] = mapped_column(JSON, default=dict)          # 초기 설계 정보(방법, 품질, 시드, 반복점 …)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    import_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class OptRun(Mixin, Base):
    __tablename__ = "opt_runs"
    campaign_id: Mapped[int] = mapped_column(ForeignKey("opt_campaigns.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)             # 캠페인 안 실험 번호
    batch: Mapped[int] = mapped_column(Integer, default=0)           # 0 = 불러온 데이터, 1 = 초기 설계, 2… = 제안 라운드
    source: Mapped[str] = mapped_column(String(20), default="manual")  # imported|initial|bo|manual|replicate|reference|confirm
    params_set: Mapped[dict] = mapped_column(JSON, default=dict)
    params_actual: Mapped[dict] = mapped_column(JSON, default=dict)
    original_params: Mapped[dict] = mapped_column(JSON, default=dict)  # 수정 후 승인 시 원래 제안값
    outcomes: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed|approved|running|completed|failed|rejected|excluded
    failure_kind: Mapped[str] = mapped_column(String(20), default="")  # equipment|condition
    quality_flags: Mapped[list] = mapped_column(JSON, default=list)
    proposal_info: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")              # 거절·제외·실패 사유
    operator: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    note_id: Mapped[int | None] = mapped_column(ForeignKey("notes.id", ondelete="SET NULL"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class OptModel(Mixin, Base):
    __tablename__ = "opt_models"
    campaign_id: Mapped[int] = mapped_column(ForeignKey("opt_campaigns.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(100), default="GP Matérn 5/2 + ARD")
    info: Mapped[dict] = mapped_column(JSON, default=dict)            # 결과값별 하이퍼파라미터·교차검증
    run_ids: Mapped[list] = mapped_column(JSON, default=list)
    config_version: Mapped[int] = mapped_column(Integer, default=1)


class OptSuggestion(Mixin, Base):
    __tablename__ = "opt_suggestions"
    campaign_id: Mapped[int] = mapped_column(ForeignKey("opt_campaigns.id", ondelete="CASCADE"), index=True)
    model_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    batch: Mapped[int] = mapped_column(Integer, default=0)
    acquisition: Mapped[str] = mapped_column(String(200), default="")
    candidates: Mapped[list] = mapped_column(JSON, default=list)
    info: Mapped[dict] = mapped_column(JSON, default=dict)


class OptImport(Mixin, Base):
    __tablename__ = "opt_imports"
    source_kind: Mapped[str] = mapped_column(String(20), default="file")  # file|campaign
    filename: Mapped[str] = mapped_column(String(500), default="")
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    header: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    mapping: Mapped[list] = mapped_column(JSON, default=list)
    compat: Mapped[list] = mapped_column(JSON, default=list)
    campaign_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
