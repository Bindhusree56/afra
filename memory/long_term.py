"""Layer 2 — Long-Term Vector Memory backed by persistent ChromaDB."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

from agent.schemas import utc_now_iso

logger = logging.getLogger("afra.memory.long_term")


class DeterministicSemanticEmbedding(EmbeddingFunction[Documents]):
    """Lightweight local hashing vectorizer (384-dim, L2-normalized) with zero external downloads.

    Produces cosine-comparable vectors over unigrams + bigrams so ChromaDB retrieval works
    deterministically offline and in CI without downloading large ONNX weights.
    """

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002
        vectors: Embeddings = []
        for text in input:
            vec = [0.0] * self.dim
            tokens = re.findall(r"[a-z0-9]{2,}", (text or "").lower())
            features = tokens + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
            if not features:
                vectors.append(vec)
                continue
            for feat in features:
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def chunk_text(text: str, chunk_size: int = 600, overlap: int = 80) -> list[str]:
    """Split long SEC filings or research memos into overlapping semantic chunks."""
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    step = max(1, chunk_size - overlap)
    for start in range(0, len(clean), step):
        piece = clean[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        if start + chunk_size >= len(clean):
            break
    return chunks


class LongTermMemory:
    """Persistent ChromaDB store for SEC filing chunks, past reports, and semantic facts."""

    def __init__(self, persist_dir: str | Path, collection_name: str = "afra_knowledge") -> None:
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name
        self._embedder = DeterministicSemanticEmbedding(dim=384)
        self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=self.collection_name,
            embedding_function=self._embedder,
            metadata={"hnsw:space": "cosine"},
        )

    def add_document(
        self,
        *,
        text: str,
        ticker: str,
        doc_type: str,
        source: str,
        date_utc: str | None = None,
        extra_metadata: dict[str, Any] | None = None,
        chunk_size: int = 650,
    ) -> int:
        chunks = chunk_text(text, chunk_size=chunk_size, overlap=80)
        if not chunks:
            return 0
        ts = date_utc or utc_now_iso()
        ids: list[str] = []
        metadatas: list[dict[str, Any]] = []
        for idx, ch in enumerate(chunks):
            key_hash = hashlib.sha256(f"{ticker}:{doc_type}:{source}:{idx}:{ch[:120]}".encode("utf-8")).hexdigest()[:16]
            ids.append(f"{ticker.upper()}_{doc_type}_{key_hash}")
            meta: dict[str, Any] = {
                "ticker": ticker.upper(),
                "doc_type": doc_type,
                "source": source,
                "date": ts[:10],
                "timestamp_utc": ts,
                "chunk_index": idx,
            }
            if extra_metadata:
                for k, v in extra_metadata.items():
                    if isinstance(v, (str, int, float, bool)):
                        meta[k] = v
            metadatas.append(meta)

        self._collection.upsert(ids=ids, documents=chunks, metadatas=metadatas)
        return len(chunks)

    def query(
        self,
        query_text: str,
        *,
        ticker: str | None = None,
        doc_type: str | None = None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        count = self._collection.count()
        if count == 0:
            return []

        clauses: list[dict[str, Any]] = []
        if ticker:
            clauses.append({"ticker": ticker.upper()})
        if doc_type:
            clauses.append({"doc_type": doc_type})

        where: dict[str, Any] | None = None
        if len(clauses) == 1:
            where = clauses[0]
        elif len(clauses) > 1:
            where = {"$and": clauses}

        try:
            res = self._collection.query(
                query_texts=[query_text],
                n_results=min(top_k, count),
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Chroma query fallback without filter due to: %s", exc)
            return []

        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        out: list[dict[str, Any]] = []
        for doc, meta, dist in zip(docs, metas, dists):
            similarity = round(max(0.0, 1.0 - float(dist)), 4)
            out.append(
                {
                    "text": doc,
                    "metadata": meta,
                    "similarity": similarity,
                }
            )
        return out

    def count(self) -> int:
        return self._collection.count()

    def list_recent(self, limit: int = 20, ticker: str | None = None) -> list[dict[str, Any]]:
        where = {"ticker": ticker.upper()} if ticker else None
        try:
            res = self._collection.get(
                where=where,
                limit=limit,
                include=["documents", "metadatas"],
            )
        except Exception:  # noqa: BLE001
            return []
        ids = res.get("ids") or []
        docs = res.get("documents") or []
        metas = res.get("metadatas") or []
        items = []
        for doc_id, doc, meta in zip(ids, docs, metas):
            items.append(
                {
                    "id": doc_id,
                    "text": (doc or "")[:320],
                    "metadata": meta or {},
                }
            )
        items.sort(key=lambda x: str(x["metadata"].get("timestamp_utc", "")), reverse=True)
        return items[:limit]
