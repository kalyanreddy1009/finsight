"""Local sentence embeddings from the all-MiniLM-L6-v2 ONNX model. Nothing is downloaded or sent.

numpy and onnxruntime are imported on first use only, so starting the app does not load them.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.ingestion.word_pieces import WordPieces

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)

MODEL_FILE = "model.onnx"
VOCAB_FILE = "vocab.txt"
MODEL_SHA256 = "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"
VOCAB_SHA256 = "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3"
DIMENSIONS = 384
CACHE_LIMIT = 5000
INTRA_OP_THREADS = 2
UNAVAILABLE_MESSAGE = "The local name-matching model is not available."


class EmbeddingUnavailableError(RuntimeError):
    """The local model is missing, altered, or could not run. The message is fixed on purpose."""


def _read_verified(path: Path, expected_sha256: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError:
        raise EmbeddingUnavailableError(UNAVAILABLE_MESSAGE) from None
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise EmbeddingUnavailableError(UNAVAILABLE_MESSAGE)
    return data


def _open_session(model_bytes: bytes) -> Any:
    try:
        import onnxruntime

        onnxruntime.disable_telemetry_events()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = INTRA_OP_THREADS
        return onnxruntime.InferenceSession(
            model_bytes, sess_options=options, providers=["CPUExecutionProvider"]
        )
    except Exception as error:
        logger.warning("Local name-matching model failed to start: %s", type(error).__name__)
        raise EmbeddingUnavailableError(UNAVAILABLE_MESSAGE) from None


def _vocabulary(vocab_bytes: bytes) -> list[str]:
    text = vocab_bytes.decode("utf-8").removesuffix("\n")
    return [line.rstrip("\r") for line in text.split("\n")]


class EmbeddingModel:
    """Text to unit-length vectors. Loads and checks the files on first use; a failed load is kept."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._lock = threading.Lock()
        self._session: Any = None
        self._tokenizer: WordPieces | None = None
        self._load_failed = False
        self._cache: OrderedDict[str, np.ndarray] = OrderedDict()

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """One row per text (n x 384, float32, unit length), in the order given."""
        import numpy as np

        with self._lock:
            session, tokenizer = self._ready()
            rows = [self._vector(text, session, tokenizer) for text in texts]
        if not rows:
            return np.zeros((0, DIMENSIONS), dtype=np.float32)
        return np.stack(rows)

    def _ready(self) -> tuple[Any, WordPieces]:
        if self._load_failed:
            raise EmbeddingUnavailableError(UNAVAILABLE_MESSAGE)
        if self._session is None or self._tokenizer is None:
            try:
                self._tokenizer, self._session = self._load()
            except EmbeddingUnavailableError:
                self._load_failed = True
                raise
        return self._session, self._tokenizer

    def _load(self) -> tuple[WordPieces, Any]:
        vocab_bytes = _read_verified(self._folder / VOCAB_FILE, VOCAB_SHA256)
        model_bytes = _read_verified(self._folder / MODEL_FILE, MODEL_SHA256)
        return WordPieces(_vocabulary(vocab_bytes)), _open_session(model_bytes)

    def _vector(self, text: str, session: Any, tokenizer: WordPieces) -> np.ndarray:
        import numpy as np

        cached = self._cache.get(text)
        if cached is not None:
            return cached
        ids = np.array([tokenizer.ids(text)], dtype=np.int64)
        feed = {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        }
        try:
            hidden = session.run(None, feed)[0][0]
        except Exception as error:
            logger.warning("Local name-matching model failed to run: %s", type(error).__name__)
            raise EmbeddingUnavailableError(UNAVAILABLE_MESSAGE) from None
        pooled = hidden.mean(axis=0)
        vector = (pooled / np.linalg.norm(pooled)).astype(np.float32)
        self._remember(text, vector)
        return vector

    def _remember(self, text: str, vector: np.ndarray) -> None:
        self._cache[text] = vector
        if len(self._cache) > CACHE_LIMIT:
            self._cache.popitem(last=False)
