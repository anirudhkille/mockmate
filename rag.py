"""Local embeddings (fastembed / ONNX) and NumPy similarity search.

Vectors are stored as float32 BLOBs in SQLite by memory.py. Retrieval loads the
chunks for one profile, compiles them into a NumPy matrix and ranks them by
cosine similarity (vectors are L2-normalised, so cosine == dot product).

No PyTorch, no network calls at runtime: the bge-small ONNX model is cached
under models/fastembed during the one-time setup download.
"""
from __future__ import annotations

import os
import threading
from functools import lru_cache
from typing import Callable

import numpy as np

import config
import documents
import memory


class RagError(RuntimeError):
    """A friendly error for embedding / retrieval failures."""


_embedder = None
_embedder_lock = threading.Lock()
_embed_lock = threading.Lock()


def _cache_looks_ready() -> bool:
    cache = config.EMBED_CACHE_DIR
    try:
        return cache.is_dir() and any(cache.iterdir())
    except OSError:
        return False


def get_embedder():
    """Load the fastembed model once (cached on disk, offline when present)."""
    global _embedder
    with _embedder_lock:
        if _embedder is not None:
            return _embedder
        cache = config.EMBED_CACHE_DIR
        try:
            cache.mkdir(parents=True, exist_ok=True)
            if _cache_looks_ready():
                # The model is already on disk: forbid any network lookup.
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            else:
                os.environ.pop("HF_HUB_OFFLINE", None)
            from fastembed import TextEmbedding

            _embedder = TextEmbedding(
                model_name=config.EMBED_MODEL, cache_dir=str(cache)
            )
        except Exception as exc:
            raise RagError(
                f"Could not load the embedding model '{config.EMBED_MODEL}': {exc}. "
                "Run the one-time embedding download described in README.md."
            ) from exc
        return _embedder


def embed_texts(
    texts: list[str], progress: Callable[[int, int], None] | None = None
) -> np.ndarray:
    """Return an (n, dim) float32 array of L2-normalised embeddings."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    embedder = get_embedder()
    vectors: list[np.ndarray] = []
    with _embed_lock:
        try:
            total = len(texts)
            for index, vector in enumerate(embedder.embed(texts), start=1):
                vectors.append(np.asarray(vector, dtype=np.float32))
                if progress is not None:
                    progress(index, total)
        except Exception as exc:
            raise RagError(f"The embedding model failed: {exc}") from exc
    matrix = np.vstack(vectors).astype(np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def serialize_vector(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


def deserialize_vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def ingest_text(
    profile_id: int,
    source: str,
    cleaned_text: str,
    progress: Callable[[str], None] | None = None,
) -> int:
    """Chunk, embed and store one document for a profile; returns chunk count."""
    chunks = documents.chunk_text(cleaned_text)
    if not chunks:
        raise documents.DocumentError("No readable text was found to index.")
    if progress is not None:
        progress(f"Embedding {len(chunks)} chunk(s) locally...")
    vectors = embed_texts(chunks)
    rows = [
        (index, chunk, serialize_vector(vectors[index]))
        for index, chunk in enumerate(chunks)
    ]
    memory.replace_chunks(profile_id, source, rows)
    return len(rows)


_index_cache: dict[int, tuple[tuple[int, int], list, np.ndarray, int]] = {}
_index_lock = threading.Lock()


def _profile_index(profile_id: int) -> tuple[list, np.ndarray, int]:
    """Decoded chunk rows and their stacked vectors, rebuilt only when chunks change."""
    signature = memory.chunk_signature(profile_id)
    with _index_lock:
        cached = _index_cache.get(profile_id)
        if cached is not None and cached[0] == signature:
            return cached[1], cached[2], cached[3]

    items = []
    vectors = []
    for row in memory.get_chunks(profile_id):
        blob = row["embedding"]
        if not blob:
            continue
        vector = deserialize_vector(blob)
        if vector.size == 0:
            continue
        items.append(row)
        vectors.append(vector)
    if not items:
        matrix = np.zeros((0, 0), dtype=np.float32)
        dim = 0
    else:
        dim = vectors[0].size
        kept = [(row, vector) for row, vector in zip(items, vectors) if vector.size == dim]
        items = [row for row, _ in kept]
        matrix = np.vstack([vector for _, vector in kept])

    with _index_lock:
        _index_cache[profile_id] = (signature, items, matrix, dim)
    return items, matrix, dim


@lru_cache(maxsize=128)
def _embed_query(query: str) -> np.ndarray:
    return embed_texts([query])[0]


def warm_up() -> None:
    """Load the embedding model in the background so the first upload is fast."""
    try:
        get_embedder()
    except RagError:
        pass


def retrieve(profile_id: int | None, query: str, k: int | None = None) -> list[dict]:
    """Top-k chunks for a profile, ranked by cosine similarity to `query`."""
    if profile_id is None:
        return []
    top_k = max(1, int(k or config.RETRIEVE_K))
    query = (query or "").strip()
    if not query:
        return []
    items, matrix, dim = _profile_index(profile_id)
    if not items:
        return []

    query_vector = _embed_query(query)
    if query_vector.size != dim:
        raise RagError(
            "The stored vectors do not match the embedding model "
            f"(expected {query_vector.size}, got {dim}). Re-upload the profile files."
        )
    scores = matrix @ query_vector
    order = [int(index) for index in np.argsort(-scores)]

    selected = order[:top_k]
    available_sources = {row["source"] for row in items}
    if top_k >= 2 and len(available_sources) >= 2:
        chosen_sources = {items[index]["source"] for index in selected}
        if len(chosen_sources) < 2:
            main_source = next(iter(chosen_sources), None)
            other = next(
                (index for index in order if items[index]["source"] != main_source),
                None,
            )
            if other is not None:
                if len(selected) >= top_k:
                    selected[-1] = other
                else:
                    selected.append(other)

    results = [
        {
            "id": int(items[index]["id"]),
            "source": str(items[index]["source"]),
            "chunk_index": int(items[index]["chunk_index"]),
            "text": str(items[index]["text"]),
            "score": float(scores[index]),
        }
        for index in selected
    ]
    results.sort(key=lambda item: item["score"], reverse=True)
    return results


def approx_tokens(text: str) -> int:
    """Conservative token estimate without loading the model tokenizer."""
    return max(1, (len(text) + 3) // 4)


def format_context(
    chunks: list[dict], max_tokens: int | None = None
) -> tuple[str, list[dict]]:
    """Build the prompt block for retrieved chunks and return the used chunks.

    Each excerpt gets a proportional character budget; lower-ranked chunks are
    dropped if the total would exceed `max_tokens`.
    """
    budget = int(max_tokens or config.CONTEXT_TOKEN_BUDGET)
    if not chunks or budget <= config.RETRIEVE_MIN_BUDGET_TOKENS:
        return "", []

    label_for = {"resume": "Resume", "jd": "Job description"}
    per_chunk_tokens = max(
        config.RETRIEVE_MIN_BUDGET_TOKENS, budget // max(1, len(chunks))
    )
    per_chunk_chars = max(200, per_chunk_tokens * 4)

    lines: list[str] = []
    used: list[dict] = []
    for chunk in chunks:
        excerpt = chunk["text"].strip()
        if len(excerpt) > per_chunk_chars:
            excerpt = excerpt[: per_chunk_chars - 3].rstrip() + "..."
        source_label = label_for.get(chunk["source"], chunk["source"])
        entry = f"[{source_label} | chunk {chunk['chunk_index'] + 1}]\n{excerpt}"
        if approx_tokens("\n\n".join(lines + [entry])) > budget:
            if not used:
                # Even one chunk is too big: trim it to fit.
                room_chars = max(120, budget * 4 - 80)
                excerpt = chunk["text"].strip()[:room_chars].rstrip() + "..."
                entry = f"[{source_label} | chunk {chunk['chunk_index'] + 1}]\n{excerpt}"
                lines.append(entry)
                used.append({**chunk, "excerpt": excerpt})
            break
        lines.append(entry)
        used.append({**chunk, "excerpt": excerpt})

    return "\n\n".join(lines), used
