"""Sentence embeddings from a local ONNX model. Nothing is downloaded here: `make models` does that once."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ..config import get_settings
from ..errors import DomainError

MODEL_NAME = "BAAI/bge-small-en-v1.5"  # quantised ONNX build Qdrant/bge-small-en-v1.5-onnx-Q, MIT licence


class SearchUnavailable(DomainError):
    status = 503


@lru_cache(maxsize=2)
def _model(folder: str):
    from fastembed import TextEmbedding

    if not (Path(folder) / "model_optimized.onnx").exists():
        raise SearchUnavailable(
            "embedding_model_missing", "Document search needs the local embedding model. Run `make models`."
        )
    return TextEmbedding(model_name=MODEL_NAME, specific_model_path=folder, local_files_only=True)


def _folder() -> str:
    return str(get_settings().embed_model_dir.resolve())


def available() -> bool:
    return (Path(_folder()) / "model_optimized.onnx").exists()


def embed_passages(texts: list[str]) -> list[list[float]]:
    return [v.tolist() for v in _model(_folder()).embed(texts)]


def embed_query(text: str) -> list[float]:
    return next(iter(_model(_folder()).query_embed([text]))).tolist()
