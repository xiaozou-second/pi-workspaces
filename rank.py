"""Offline BM25 relevance engine over session transcripts.

Tokenizes English words plus CJK bigrams, keeps a bounded per-document term
vector on disk, and ranks sessions by relevance instead of substring order.
Pure standard library; no network or model downloads.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from collections import Counter
from pathlib import Path

INDEX_VERSION = 1
INDEX_FILE_NAME = "search-index.json"
INGEST_BYTES = 512 * 1024
MAX_TERMS = 800
_FIELD_BOOST = 3
_K1 = 1.4
_B = 0.75
_SNIPPET_WIDTH = 60

_WORD = re.compile(r"[a-z0-9_]{2,}")
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_LOCK = threading.Lock()
_INDEX: dict | None = None
_INDEX_PATH: Path | None = None


def tokens(text: str) -> list[str]:
    """Lowercase ASCII words and CJK bigrams (singleton runs keep their char)."""
    low = str(text or "").lower()
    out = _WORD.findall(low)
    for run in _CJK.findall(low):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    return out


def default_cache_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (
        Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    ))
    return base / "pi-workspaces" / INDEX_FILE_NAME


def set_cache_path(path: Path | None) -> None:
    global _INDEX_PATH, _INDEX
    _INDEX_PATH = path
    _INDEX = None


def _cache_path() -> Path:
    return _INDEX_PATH or default_cache_path()


def _read_index() -> dict:
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    raw = {}
    try:
        raw = json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    docs = raw.get("docs") if isinstance(raw, dict) else None
    if raw.get("version") != INDEX_VERSION or not isinstance(docs, dict):
        docs = {}
    _INDEX = {"version": INDEX_VERSION, "docs": docs}
    return _INDEX


def _write_index(index: dict) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def _field_text(session, extras) -> str:
    path = getattr(session, "path", None) if not isinstance(session, dict) else session.get("path")
    if isinstance(session, dict):
        parts = [session.get("title"), session.get("name"), session.get("model")]
    else:
        parts = [
            getattr(session, "title", ""),
            getattr(session, "name", ""),
            getattr(session, "model", ""),
        ]
    if extras and path in extras:
        parts.append(extras[path])
    return "\n".join(str(p) for p in parts if p)


def _ingest(path: str, mtime_ns: int, size: int, fields: str) -> dict:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(INGEST_BYTES)
    except OSError:
        raw = b""
    text = raw.decode("utf-8", errors="replace")
    counts = Counter(tokens(text))
    for term, count in Counter(tokens(fields)).items():
        counts[term] += count * _FIELD_BOOST
    length = sum(counts.values()) or 1
    top = counts.most_common(MAX_TERMS)
    return {
        "mtime_ns": mtime_ns,
        "size": size,
        "len": length,
        "tf": dict(top),
        "fields": fields[:400],
    }


def _paths(sessions) -> list[str]:
    out = []
    for session in sessions:
        path = session.get("path") if isinstance(session, dict) else getattr(session, "path", None)
        if path:
            out.append(str(path))
    return out


def sync(sessions, extras: dict | None = None, persist: bool = True) -> dict:
    """Refresh the cached term vectors for `sessions`; returns path -> doc."""
    with _LOCK:
        index = _read_index()
        docs = index["docs"]
        wanted = set(_paths(sessions))
        changed = False
        for session in sessions:
            path = str(session.get("path") if isinstance(session, dict) else session.path)
            try:
                st = os.stat(path)
            except OSError:
                docs.pop(path, None)
                changed = True
                continue
            fields = _field_text(session, extras)
            hit = docs.get(path)
            if (
                isinstance(hit, dict)
                and hit.get("mtime_ns") == st.st_mtime_ns
                and hit.get("size") == st.st_size
                and hit.get("fields") == fields[:400]
            ):
                continue
            docs[path] = _ingest(path, st.st_mtime_ns, st.st_size, fields)
            changed = True
        stale = [p for p in docs if p not in wanted and not os.path.exists(p)]
        for path in stale:
            docs.pop(path, None)
            changed = True
        if changed and persist:
            _write_index(index)
        return docs


def _doc_vectors(docs: dict, paths, df: Counter, n_docs: int):
    avg = 0.0
    for path in paths:
        doc = docs.get(path)
        if doc:
            avg += doc.get("len") or 1
    avg = (avg / len(paths)) if paths else 1.0
    return avg or 1.0


def _idf(term: str, df: Counter, n_docs: int) -> float:
    freq = df.get(term, 0)
    return math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))


def _snippet(path: str, needles: list[str]) -> str:
    """Short excerpt around the first matching term in a session file."""
    if not needles:
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                low = line.lower()
                pos = -1
                for needle in needles:
                    found = low.find(needle)
                    if found >= 0 and (pos < 0 or found < pos):
                        pos = found
                if pos < 0:
                    continue
                try:
                    item = json.loads(line)
                except Exception:
                    item = None
                text = _message_text(item) if isinstance(item, dict) else line.strip()
                if not text:
                    text = line.strip()
                lowered = text.lower()
                index = -1
                for needle in needles:
                    found = lowered.find(needle)
                    if found >= 0 and (index < 0 or found < index):
                        index = found
                if index < 0:
                    index = 0
                start = max(0, index - 24)
                end = min(len(text), index + _SNIPPET_WIDTH)
                piece = text[start:end].replace("\n", " ").strip()
                return ("…" if start else "") + piece + ("…" if end < len(text) else "")
    except OSError:
        return ""
    return ""


def _message_text(item: dict) -> str:
    message = item.get("message") if isinstance(item.get("message"), dict) else item
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return " ".join(parts).strip()
    return ""


def _query_terms(query: str) -> list[str]:
    seen: list[str] = []
    for term in tokens(query):
        if term not in seen:
            seen.append(term)
    return seen


def search(query: str, sessions, limit: int = 60, extras: dict | None = None,
           min_score: float = 0.0) -> list[tuple[str, float, str]]:
    """Rank sessions for `query` -> [(path, score, snippet)] best first."""
    qterms = _query_terms(query)
    if not qterms or not sessions:
        return []
    docs = sync(sessions, extras)
    paths = [p for p in _paths(sessions) if p in docs]
    if not paths:
        return []
    n_docs = len(paths)
    df: Counter = Counter()
    for path in paths:
        tf = docs[path].get("tf") or {}
        for term in qterms:
            if term in tf:
                df[term] += 1
    avg = _doc_vectors(docs, paths, df, n_docs)
    idf = {term: _idf(term, df, n_docs) for term in qterms}
    lowered_query = query.strip().lower()
    scored: list[tuple[float, str]] = []
    for path in paths:
        doc = docs[path]
        tf = doc.get("tf") or {}
        length = doc.get("len") or 1
        score = 0.0
        matched = 0
        for term in qterms:
            freq = tf.get(term, 0)
            if not freq:
                continue
            matched += 1
            denom = freq + _K1 * (1 - _B + _B * length / avg)
            score += idf[term] * freq * (_K1 + 1) / denom
        if not matched:
            continue
        fields = (doc.get("fields") or "").lower()
        if lowered_query and lowered_query in fields:
            score += 4.0 + 2.0 * len(qterms)
        if score > min_score:
            scored.append((score, path))
    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], item[1]))
    needles = [lowered_query] + qterms
    out = []
    for score, path in scored[:limit]:
        out.append((path, score, _snippet(path, needles)))
    return out


def related(session, sessions, limit: int = 5, extras: dict | None = None) -> list[tuple[str, float]]:
    """Sessions sharing the most distinctive vocabulary with `session`."""
    source_path = session.get("path") if isinstance(session, dict) else getattr(session, "path", "")
    if not source_path:
        return []
    docs = sync(sessions, extras)
    source = docs.get(str(source_path))
    if not source:
        return []
    paths = [p for p in _paths(sessions) if p in docs and p != str(source_path)]
    if not paths:
        return []
    n_docs = len(docs)
    df: Counter = Counter()
    for doc in docs.values():
        for term in doc.get("tf") or {}:
            df[term] += 1
    src_tf = source.get("tf") or {}
    src_norm = math.sqrt(sum((f * _idf(t, df, n_docs)) ** 2 for t, f in src_tf.items())) or 1.0
    scored: list[tuple[float, str]] = []
    for path in paths:
        tf = docs[path].get("tf") or {}
        dot = 0.0
        norm = 0.0
        for term, freq in tf.items():
            weight = freq * _idf(term, df, n_docs)
            norm += weight * weight
            other = src_tf.get(term)
            if other:
                dot += weight * other * _idf(term, df, n_docs)
        if dot <= 0:
            continue
        score = dot / (math.sqrt(norm) * src_norm or 1.0)
        scored.append((score, path))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [(path, round(score, 4)) for score, path in scored[:limit]]


_WARMING = threading.Event()


def prewarm(sessions, extras: dict | None = None) -> None:
    """Build the index in a daemon thread so the first search is instant."""
    if _INDEX is not None or _WARMING.is_set() or not sessions:
        return
    snapshot = list(sessions)

    def run() -> None:
        _WARMING.set()
        try:
            sync(snapshot, extras)
        except Exception:
            pass
        finally:
            _WARMING.clear()

    threading.Thread(target=run, daemon=True).start()


def invalidate() -> None:
    """Drop the in-memory index so the next call reloads from disk."""
    global _INDEX
    with _LOCK:
        _INDEX = None
