"""Retrieval (the "R" in RAG) for candidate questions about the role.

1. Split the job description and FAQ into small chunks.
2. Turn each chunk into a vector (embedding) with a small local model, and store it.
3. For a question, embed it too and return the chunks with the highest cosine similarity.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from sahayak.config import get_settings
from sahayak.models import DocumentChunk, Screening


class Embedder(Protocol):
    model_name: str

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """Local CPU embeddings with fastembed (ONNX, no PyTorch). Downloads the model on first use."""

    def __init__(self, model_name: str, cache_dir: Path) -> None:
        from fastembed import TextEmbedding  # imported here so tests never load the model

        self.model_name = model_name
        self.model = TextEmbedding(model_name=model_name, cache_dir=str(cache_dir))

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self.model.passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        # Some models (like bge) embed questions slightly differently from documents.
        return next(iter(self.model.query_embed(text))).tolist()


@lru_cache
def _cached_embedder() -> FastEmbedEmbedder:
    settings = get_settings()
    return FastEmbedEmbedder(settings.embedding_model, settings.data_dir / "models")


def get_embedder() -> Embedder:
    """FastAPI dependency: the real embedder (tests override this with a FakeEmbedder)."""
    return _cached_embedder()


def split_into_chunks(text: str, max_chars: int = 400) -> list[str]:
    """Split text into chunks of about max_chars, keeping paragraphs and sentences whole."""
    chunks: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):  # blank lines separate paragraphs
        paragraph = " ".join(paragraph.split())  # tidy spaces and line breaks
        if not paragraph:
            continue
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            if current and len(current) + 1 + len(sentence) > max_chars:
                chunks.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            chunks.append(current)
    return chunks


def index_screening(db: Session, screening: Screening, embedder: Embedder, max_chars: int = 400) -> None:
    """(Re)build the chunks for a screening. Skipped if they exist for the same embedding model."""
    existing = screening.chunks
    if existing and all(chunk.embedding_model == embedder.model_name for chunk in existing):
        return
    screening.chunks.clear()
    pieces = [("job_description", chunk) for chunk in split_into_chunks(screening.job_description, max_chars)]
    pieces += [("faq", chunk) for chunk in split_into_chunks(screening.company_faq, max_chars)]
    if not pieces:
        return
    vectors = embedder.embed_passages([text for _, text in pieces])
    for (source, text), vector in zip(pieces, vectors, strict=True):
        screening.chunks.append(
            DocumentChunk(source=source, text=text, embedding=vector, embedding_model=embedder.model_name)
        )
    db.commit()


def cosine_similarity(query: list[float], matrix: list[list[float]]) -> np.ndarray:
    """Similarity of one vector with each row: 1 = same direction, 0 = unrelated."""
    query_vector = np.asarray(query, dtype=np.float32)
    rows = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(rows, axis=1) * np.linalg.norm(query_vector)
    return rows @ query_vector / np.maximum(norms, 1e-9)  # avoid dividing by zero


@dataclass
class RetrievedChunk:
    text: str
    source: str  # job_description | faq
    similarity: float  # cosine similarity with the question


def search_scored(
    db: Session, screening_id: int, question: str, embedder: Embedder, top_k: int = 3
) -> list[RetrievedChunk]:
    """The top_k chunks most similar to the question, best first, with their similarity."""
    chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.screening_id == screening_id)))
    if not chunks:
        return []
    scores = cosine_similarity(embedder.embed_query(question), [chunk.embedding for chunk in chunks])
    best_first = np.argsort(-scores)[:top_k]
    return [RetrievedChunk(chunks[i].text, chunks[i].source, float(scores[i])) for i in best_first]


def search(db: Session, screening_id: int, question: str, embedder: Embedder, top_k: int = 3) -> list[str]:
    """Return the texts of the top_k chunks most similar to the question."""
    return [chunk.text for chunk in search_scored(db, screening_id, question, embedder, top_k)]
