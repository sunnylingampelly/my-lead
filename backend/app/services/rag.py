"""Meaning search (retrieval-augmented generation) for knowledge the business trained the AI on.

Text chunks are turned into vectors ("embeddings") through OpenRouter's OpenAI-compatible /embeddings endpoint
and stored next to the chunk as packed float32 (unit length, so a dot product is the cosine similarity). A
question is embedded the same way and compared with every chunk of that knowledge base. Combined with keyword
(FULLTEXT) search through reciprocal rank fusion, this finds the right passage when the visitor's words differ
from the document's ("cost" vs "pricing"), or are in another language.

No vector database is needed: one knowledge base is at most ~1,500 chunks (2M characters), which pure Python
scans in well under 100 ms. Vectors are cached in memory per knowledge base."""
import operator
import threading
import time
from array import array
from collections.abc import Sequence

from app.core.config import settings
from app.core.logging import get_logger
from app.services import ai_client

log = get_logger(__name__)
BATCH = 64
MAX_INPUT_CHARS = 6000
RRF_K = 60
CACHE_TTL = 300.0
CACHE_MAX = 64

_cache: dict[str, tuple[object, float, list[tuple[str, array]]]] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(settings.EMBEDDING_MODEL) and ai_client.configured()


def model() -> str:
    return settings.EMBEDDING_MODEL


# ------------------------------------------------------------------ vectors


def normalise(vec: Sequence[float]) -> array:
    a = array("f", vec)
    norm = sum(x * x for x in a) ** 0.5
    if norm > 0:
        a = array("f", (x / norm for x in a))
    return a


def pack(vec: Sequence[float]) -> bytes:
    return normalise(vec).tobytes()


def unpack(blob: bytes) -> array:
    a = array("f")
    a.frombytes(blob)
    return a


def dot(a: array, b: array) -> float:
    return sum(map(operator.mul, a, b))


def embed(texts: list[str], *, timeout: float = 30.0) -> list[list[float]]:
    """Vectors for `texts`, in order. Raises on any API problem (callers decide whether to fall back)."""
    out: list[list[float]] = []
    c = ai_client.client(timeout=timeout, max_retries=1)
    try:
        for i in range(0, len(texts), BATCH):
            batch = [(t or " ")[:MAX_INPUT_CHARS] for t in texts[i:i + BATCH]]
            res = c.embeddings.create(model=model(), input=batch)
            rows = sorted(res.data, key=lambda d: d.index)
            if len(rows) != len(batch):
                raise RuntimeError("embedding count mismatch")
            out.extend(list(r.embedding) for r in rows)
    finally:
        close = getattr(c, "close", None)
        if callable(close):
            close()
    return out


def embed_query(text: str, timeout: float = 4.0) -> array | None:
    """The question's vector, or None (no AI key, API problem): callers then use keyword search alone."""
    if not enabled() or not (text or "").strip():
        return None
    try:
        return normalise(embed([text], timeout=timeout)[0])
    except Exception as exc:  # noqa: BLE001 - meaning search is an enhancement; keyword search still answers
        log.warning("rag_query_embed_failed")
        ai_client.report_account_problem(exc)
        return None


# ------------------------------------------------------------------ search


def cached_vectors(key: str, stamp: object, load) -> list[tuple[str, array]]:
    """(chunk id, vector) for one knowledge base; `load()` reads them when the stamp changed or the entry expired."""
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == stamp and now - hit[1] < CACHE_TTL:
            return hit[2]
    vecs = [(cid, unpack(blob)) for cid, blob in load() if blob]
    with _lock:
        if len(_cache) >= CACHE_MAX:
            _cache.pop(min(_cache, key=lambda k: _cache[k][1]), None)
        _cache[key] = (stamp, now, vecs)
    return vecs


def forget(key: str) -> None:
    with _lock:
        _cache.pop(key, None)


def nearest(query: array, vectors: list[tuple[str, array]], k: int, min_score: float = 0.0) -> list[tuple[str, float]]:
    scored = [(cid, dot(query, v)) for cid, v in vectors if len(v) == len(query)]
    scored = [x for x in scored if x[1] >= min_score]
    scored.sort(key=lambda x: -x[1])
    return scored[:k]


def fuse(*rankings: list[str], k: int) -> list[str]:
    """Reciprocal rank fusion: an item ranked well by either search (or fairly well by both) comes first."""
    score: dict[str, float] = {}
    for ranking in rankings:
        for pos, cid in enumerate(ranking):
            score[cid] = score.get(cid, 0.0) + 1.0 / (RRF_K + pos + 1)
    return sorted(score, key=lambda c: -score[c])[:k]
