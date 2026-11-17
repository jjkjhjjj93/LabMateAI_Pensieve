"""데모 데이터 넣기:  python scripts/seed_demo.py   (backend 디렉터리에서 실행)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal, init_db  # noqa: E402
from app.demo import seed  # noqa: E402

if __name__ == "__main__":
    init_db()
    with SessionLocal() as db:
        print(seed(db))
