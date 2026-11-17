"""Fernet 대칭 암호화. 마스터 키는 PENSIEVE_SECRET_KEY 환경 변수로 관리한다.
환경 변수가 없으면 개발 편의를 위해 data_dir/.secret_key 파일에 키를 생성한다(권한 600)."""
import os
from pathlib import Path

from cryptography.fernet import Fernet

from ..config import get_settings

_fernet = None


def _get() -> Fernet:
    global _fernet
    if _fernet is None:
        s = get_settings()
        key = s.pensieve_secret_key
        if not key:
            path = Path(s.data_dir) / ".secret_key"
            if path.exists():
                key = path.read_text().strip()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                key = Fernet.generate_key().decode()
                path.write_text(key)
                os.chmod(path, 0o600)
        _fernet = Fernet(key.encode())
    return _fernet


def reset():
    global _fernet
    _fernet = None


def encrypt(text: str) -> str:
    return _get().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _get().decrypt(token.encode()).decode()


def mask(secret: str) -> str:
    """로그·화면 표시용 마스킹."""
    if not secret:
        return ""
    return "•" * 8 + secret[-4:] if len(secret) > 8 else "•" * 8
