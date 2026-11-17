import os
import tempfile
from datetime import date

import pytest

_tmp = tempfile.mkdtemp(prefix="pensieve-test-")
os.environ.update(DATA_DIR=_tmp, DATABASE_URL="", SCHEDULER_ENABLED="false", LLM_PROVIDER="none",
                  EMBEDDING_PROVIDER="hash", PENSIEVE_SECRET_KEY="")

from app.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app import db as dbmod  # noqa: E402
from app.core import jobs, llm as llm_mod  # noqa: E402

jobs.SYNC = True
TODAY = date(2026, 11, 17)  # 평가셋의 날짜 표현("지난달" 등)을 고정하기 위한 기준일


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """테스트마다 빈 DB."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    dbmod.reset_engine()
    dbmod.init_db()
    s = dbmod.SessionLocal()
    yield s
    s.close()
    llm_mod.set_override(None)
    dbmod.reset_engine()


@pytest.fixture(scope="module")
def seeded():
    """데모 데이터가 들어간 DB(모듈 단위로 공유, 읽기 전용으로 사용)."""
    d = tempfile.mkdtemp(prefix="pensieve-seed-")
    os.environ["DATA_DIR"] = d
    get_settings.cache_clear()
    dbmod.reset_engine()
    dbmod.init_db()
    from app.demo import seed

    s = dbmod.SessionLocal()
    seed(s, TODAY)
    yield s
    s.close()
    dbmod.reset_engine()


class FakeLLM(llm_mod.BaseLLM):
    name = "fake"

    def __init__(self, reply="", is_local=False):
        super().__init__("fake-1")
        self.reply, self.is_local, self.calls = reply, is_local, []

    def complete(self, system, prompt, max_tokens=4000, image_png=None):
        self.calls.append((system, prompt))
        return self.reply(system, prompt) if callable(self.reply) else self.reply


@pytest.fixture()
def fake_llm():
    def make(reply="", is_local=False):
        llm = FakeLLM(reply, is_local)
        llm_mod.set_override(llm)
        return llm
    yield make
    llm_mod.set_override(None)
