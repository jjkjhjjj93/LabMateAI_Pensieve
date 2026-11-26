"""환경 설정. 모든 값은 환경 변수 또는 .env 로 관리한다."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR.parent / ".env"), str(BACKEND_DIR / ".env")), extra="ignore"
    )

    database_url: str = ""
    data_dir: str = str(BACKEND_DIR / "data")
    pensieve_demo: bool = False  # start_demo.bat / start.sh --demo 로 실행했는지(데모 전용 데이터 폴더 사용)
    pensieve_secret_key: str = ""
    timezone: str = "Asia/Seoul"
    frontend_url: str = "http://localhost:5173"
    contact_email: str = ""  # 문헌 API polite pool 용 (선택)

    # LLM: auto = 입력된 API 키가 있으면 그 공급자, 없으면 로컬(Ollama)
    llm_provider: str = "auto"  # auto|anthropic|openai|gemini|ku_gateway|ollama|none
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    openai_api_key: str = ""
    openai_model: str = "gpt-5.4-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    # 고려대학교 API Gateway (OpenAI 호환). 키 발급: 고려대 AI 플랫폼 → 왼쪽 아래 API Gateway → API 키 생성
    ku_gateway_api_key: str = ""
    ku_gateway_model: str = "gpt-5.4-mini"
    ku_gateway_base_url: str = "https://api.baze.co/v1/gateway"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    # 임베딩: hash(내장, 의존성 없음) | sentence-transformers | ollama | openai
    embedding_provider: str = "hash"
    embedding_model: str = ""

    storage_backend: str = "local"  # local|s3
    s3_endpoint_url: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    google_tasks_sync: bool = False

    kosha_api_key: str = ""
    law_oc: str = ""
    semantic_scholar_api_key: str = ""
    ncbi_api_key: str = ""

    literature_sources: str = "openalex,arxiv,pubmed,crossref,semanticscholar"
    daily_collect_hour: int = 6
    scheduler_enabled: bool = True

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        Path(self.data_dir).mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{Path(self.data_dir) / 'pensieve.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
