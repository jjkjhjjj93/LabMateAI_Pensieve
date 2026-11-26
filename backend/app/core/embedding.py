"""임베딩 인터페이스. 기본값은 의존성이 없는 내장 해시 임베딩(로컬)이며,
sentence-transformers(로컬 모델) / Ollama(로컬) / OpenAI(외부)로 교체할 수 있다."""
import hashlib
import re

import httpx
import numpy as np

from . import appsettings

_word = re.compile(r"[a-z0-9]+|[가-힣]+")


class HashEmbedder:
    """단어 + 문자 n-gram 해싱 임베딩. 외부 전송이 없고 모델 다운로드도 필요 없다.
    의미 유사도 품질은 학습된 모델보다 낮으므로, 품질이 필요하면 sentence-transformers 를 권장한다."""
    name = "hash-384"
    is_local = True
    dim = 384

    def _features(self, text: str):
        for w in _word.findall(text.lower()):
            yield w, 1.0
            n = 2 if "가" <= w[0] <= "힣" else 3
            for i in range(len(w) - n + 1):
                yield "#" + w[i:i + n], 0.5

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for r, t in enumerate(texts):
            for feat, w in self._features(t):
                h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
                out[r, h % self.dim] += w if (h >> 63) else -w
            n = np.linalg.norm(out[r])
            if n:
                out[r] /= n
        return out


class STEmbedder:
    is_local = True

    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer  # 선택 의존성

        self.name = f"st:{model}"
        self.model = SentenceTransformer(model)

    def embed(self, texts):
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


class OllamaEmbedder:
    is_local = True

    def __init__(self, base_url: str, model: str):
        self.name, self.base_url, self.model = f"ollama:{model}", base_url.rstrip("/"), model

    def embed(self, texts):
        r = httpx.post(f"{self.base_url}/api/embed", json={"model": self.model, "input": texts}, timeout=120)
        r.raise_for_status()
        return _normalize(np.asarray(r.json()["embeddings"], dtype=np.float32))


class OpenAIEmbedder:
    is_local = False

    def __init__(self, api_key: str, model: str):
        self.name, self.api_key, self.model = f"openai:{model}", api_key, model

    def embed(self, texts):
        r = httpx.post("https://api.openai.com/v1/embeddings", headers={"Authorization": f"Bearer {self.api_key}"},
                       json={"model": self.model, "input": texts}, timeout=120)
        r.raise_for_status()
        return _normalize(np.asarray([d["embedding"] for d in r.json()["data"]], dtype=np.float32))


class KUGatewayEmbedder:
    """고려대학교 API Gateway 임베딩 (OpenAI Embeddings 형식)."""
    is_local = False

    def __init__(self, api_key: str, model: str, base_url: str):
        self.name, self.api_key, self.model = f"ku:{model}", api_key, model
        self.base_url = (base_url or "https://api.baze.co/v1/gateway").rstrip("/")

    def embed(self, texts):
        r = httpx.post(f"{self.base_url}/embeddings/", headers={"Authorization": f"Bearer {self.api_key}", "User-Agent": "PENSIEVE/1.0"},
                       json={"model": self.model, "input": texts}, timeout=120)
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        return _normalize(np.asarray([d["embedding"] for d in data], dtype=np.float32))


def _normalize(m):
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1
    return m / n


_cache: dict = {}


def get_embedder(db, local_only: bool = False):
    provider = appsettings.get(db, "embedding_provider") or "hash"
    model = appsettings.get(db, "embedding_model")
    key = (provider, model)
    if key not in _cache:
        try:
            if provider == "sentence-transformers":
                _cache[key] = STEmbedder(model or "intfloat/multilingual-e5-small")
            elif provider == "ollama":
                _cache[key] = OllamaEmbedder(appsettings.get(db, "ollama_base_url"), model or "nomic-embed-text")
            elif provider == "ku_gateway" and appsettings.get(db, "ku_gateway_api_key"):
                _cache[key] = KUGatewayEmbedder(appsettings.get(db, "ku_gateway_api_key"), model or "text-embedding-3-small",
                                                appsettings.get(db, "ku_gateway_base_url"))
            elif provider == "openai" and appsettings.get(db, "openai_api_key"):
                _cache[key] = OpenAIEmbedder(appsettings.get(db, "openai_api_key"), model or "text-embedding-3-small")
            else:
                _cache[key] = HashEmbedder()
        except ImportError:
            _cache[key] = HashEmbedder()
    emb = _cache[key]
    if local_only and not emb.is_local:
        return HashEmbedder()  # 민감 자료는 외부 임베딩 API 로 보내지 않는다
    return emb


def to_blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def from_blob(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)
