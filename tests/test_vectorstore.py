import json
import pickle
from pathlib import Path

import faiss
import pytest
from langchain_community.embeddings import DeterministicFakeEmbedding
from langchain_community.vectorstores import FAISS

from workshop.vectorstore import (
    DOCSTORE_FILE,
    INDEX_FILE,
    IncompatibleVectorStoreError,
    load_vectorstore,
    save_vectorstore,
)


@pytest.fixture
def embeddings():
    return DeterministicFakeEmbedding(size=16)


def _create_store(embeddings):
    return FAISS.from_texts(
        ["alpha document", "bravo document", "charlie document"],
        embeddings,
        metadatas=[
            {"source": "alpha.py", "line": 1},
            {"source": "bravo.py", "line": 2},
            {"source": "charlie.py", "line": 3},
        ],
    )


def _save_valid_store(path: Path, embeddings) -> FAISS:
    db = _create_store(embeddings)
    save_vectorstore(db, path)
    return db


class _MaliciousPickle:
    def __init__(self, marker: Path):
        self.marker = marker

    def __reduce__(self):
        return Path.touch, (self.marker,)


def _block_pickle_loading(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("pickle loading must never be attempted")

    monkeypatch.setattr(pickle, "load", fail)
    monkeypatch.setattr(pickle, "loads", fail)


def test_round_trip_preserves_documents_and_search(tmp_path, embeddings):
    db = _create_store(embeddings)
    save_vectorstore(db, tmp_path)

    loaded = load_vectorstore(tmp_path, embeddings)

    assert loaded.index_to_docstore_id == db.index_to_docstore_id
    assert loaded.index.ntotal == db.index.ntotal
    for docstore_id in db.index_to_docstore_id.values():
        original = db.docstore.search(docstore_id)
        restored = loaded.docstore.search(docstore_id)
        assert restored.page_content == original.page_content
        assert restored.metadata == original.metadata
    loaded_results = loaded.similarity_search("query text", k=2)
    original_results = db.similarity_search("query text", k=2)
    assert [(doc.page_content, doc.metadata) for doc in loaded_results] == [
        (doc.page_content, doc.metadata) for doc in original_results
    ]
    assert not list(tmp_path.glob("*.pkl"))


def test_legacy_pickle_without_docstore_is_refused_without_unpickling(
    tmp_path, embeddings, monkeypatch
):
    directory = tmp_path / "legacy"
    directory.mkdir()
    marker = tmp_path / "pickle-executed"
    db = _create_store(embeddings)
    faiss.write_index(db.index, str(directory / INDEX_FILE))
    (directory / "index.pkl").write_bytes(pickle.dumps(_MaliciousPickle(marker)))
    _block_pickle_loading(monkeypatch)

    with pytest.raises(IncompatibleVectorStoreError) as error:
        load_vectorstore(directory, embeddings)

    assert "index.pkl" in str(error.value)
    assert "python build.py" in str(error.value)
    assert not marker.exists()


def test_pickle_next_to_valid_store_is_ignored(tmp_path, embeddings, monkeypatch):
    directory = tmp_path / "with-pickle"
    _save_valid_store(directory, embeddings)
    marker = tmp_path / "pickle-executed"
    (directory / "index.pkl").write_bytes(pickle.dumps(_MaliciousPickle(marker)))
    _block_pickle_loading(monkeypatch)

    loaded = load_vectorstore(directory, embeddings)

    assert loaded.index.ntotal == 3
    assert not marker.exists()


def test_real_langchain_legacy_store_is_refused(tmp_path, embeddings):
    directory = tmp_path / "real-legacy"
    _create_store(embeddings).save_local(str(directory))

    with pytest.raises(IncompatibleVectorStoreError) as error:
        load_vectorstore(directory, embeddings)

    assert "legacy pickle format (index.pkl)" in str(error.value)
    assert "python build.py" in str(error.value)


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("version", 2, "unsupported format marker/version"),
        ("format", "other-format", "unsupported format marker/version"),
    ],
)
def test_unsupported_manifest_is_refused(tmp_path, embeddings, field, value, reason):
    directory = tmp_path / f"unsupported-{field}"
    _save_valid_store(directory, embeddings)
    manifest_path = directory / DOCSTORE_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[field] = value
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(IncompatibleVectorStoreError, match=reason):
        load_vectorstore(directory, embeddings)


def test_invalid_json_is_refused(tmp_path, embeddings):
    directory = tmp_path / "invalid-json"
    _save_valid_store(directory, embeddings)
    (directory / DOCSTORE_FILE).write_text("{", encoding="utf-8")

    with pytest.raises(
        IncompatibleVectorStoreError, match="docstore.json is not valid JSON"
    ):
        load_vectorstore(directory, embeddings)


def test_missing_index_is_refused(tmp_path, embeddings):
    directory = tmp_path / "missing-index"
    _save_valid_store(directory, embeddings)
    (directory / INDEX_FILE).unlink()

    with pytest.raises(
        IncompatibleVectorStoreError, match="index.faiss and/or docstore.json not found"
    ):
        load_vectorstore(directory, embeddings)


def test_index_and_id_map_mismatch_is_refused(tmp_path, embeddings):
    directory = tmp_path / "inconsistent"
    _save_valid_store(directory, embeddings)
    manifest_path = directory / DOCSTORE_FILE
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["index_to_docstore_id"].pop(next(iter(manifest["index_to_docstore_id"])))
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(
        IncompatibleVectorStoreError, match="index and docstore are inconsistent"
    ):
        load_vectorstore(directory, embeddings)
