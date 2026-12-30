import hashlib
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from app.ingestion import embedding_model
from app.ingestion.embedding_model import (
    DIMENSIONS,
    MODEL_FILE,
    UNAVAILABLE_MESSAGE,
    VOCAB_FILE,
    EmbeddingModel,
    EmbeddingUnavailableError,
)

REAL_MODEL_DIR = os.environ.get("FINSIGHT_TEST_EMBEDDING_MODEL_DIR", "")
BACKEND_DIR = Path(__file__).resolve().parents[1]
VOCAB = b"[PAD]\n[UNK]\n[CLS]\n[SEP]\nhappy\nperson\n"
MODEL = b"not really an onnx graph"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def fake_folder(tmp_path, monkeypatch):
    """Small files whose checksums are patched in, so a fake session can stand in for onnxruntime."""
    (tmp_path / VOCAB_FILE).write_bytes(VOCAB)
    (tmp_path / MODEL_FILE).write_bytes(MODEL)
    monkeypatch.setattr(embedding_model, "VOCAB_SHA256", _sha(VOCAB))
    monkeypatch.setattr(embedding_model, "MODEL_SHA256", _sha(MODEL))
    return tmp_path


class FakeSession:
    def __init__(self) -> None:
        self.runs = 0

    def run(self, outputs, feed):
        self.runs += 1
        tokens = feed["input_ids"].shape[1]
        hidden = np.linspace(1.0, 2.0, DIMENSIONS, dtype=np.float32)
        return [np.tile(hidden, (1, tokens, 1))]


@pytest.fixture
def session(monkeypatch):
    fake = FakeSession()
    monkeypatch.setattr(embedding_model, "_open_session", lambda model_bytes: fake)
    return fake


def test_missing_folder_raises_fixed_message_without_the_path(tmp_path):
    missing = tmp_path / "not-here"
    with pytest.raises(EmbeddingUnavailableError) as raised:
        EmbeddingModel(missing).embed(["happy"])
    assert str(raised.value) == UNAVAILABLE_MESSAGE
    assert str(missing) not in str(raised.value)


def test_wrong_checksum_is_refused(tmp_path):
    (tmp_path / VOCAB_FILE).write_bytes(VOCAB)
    (tmp_path / MODEL_FILE).write_bytes(MODEL)
    with pytest.raises(EmbeddingUnavailableError):
        EmbeddingModel(tmp_path).embed(["happy"])


def test_failed_load_is_remembered_and_not_reread(tmp_path, monkeypatch):
    reads = []
    original = embedding_model._read_verified

    def counting_read(path, expected):
        reads.append(path)
        return original(path, expected)

    monkeypatch.setattr(embedding_model, "_read_verified", counting_read)
    model = EmbeddingModel(tmp_path)
    for _ in range(2):
        with pytest.raises(EmbeddingUnavailableError):
            model.embed(["happy"])
    assert len(reads) == 1


def test_repeated_text_is_embedded_once(fake_folder, session):
    model = EmbeddingModel(fake_folder)
    first = model.embed(["happy", "happy", "person"])
    model.embed(["happy"])
    assert session.runs == 2
    assert first.shape == (3, DIMENSIONS)
    assert first.dtype == np.float32
    np.testing.assert_allclose(np.linalg.norm(first, axis=1), 1.0, rtol=1e-5)


def test_cache_drops_the_oldest_entry_when_full(fake_folder, session, monkeypatch):
    monkeypatch.setattr(embedding_model, "CACHE_LIMIT", 2)
    model = EmbeddingModel(fake_folder)
    model.embed(["happy", "person", "happy person"])
    assert list(model._cache) == ["person", "happy person"]


def test_app_start_does_not_import_onnxruntime_or_numpy():
    code = "import sys, app.main; print('onnxruntime' in sys.modules, 'numpy' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND_DIR, capture_output=True, text=True, check=True,
        env={**os.environ, "PYTHONUTF8": "1"},
    )  # fmt: skip
    assert result.stdout.strip() == "False False"


@pytest.mark.skipif(not REAL_MODEL_DIR, reason="set FINSIGHT_TEST_EMBEDDING_MODEL_DIR to run")
def test_real_model_scores_a_paraphrase_pair():
    vectors = EmbeddingModel(Path(REAL_MODEL_DIR)).embed(
        ["That is a happy person", "That is a very happy person"]
    )
    assert vectors.shape == (2, DIMENSIONS)
    assert float(vectors[0] @ vectors[1]) == pytest.approx(0.943, abs=0.001)
