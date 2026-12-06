import json
import math
from pathlib import Path
from typing import Any, Literal

import faiss
from langchain_community.docstore.in_memory import InMemoryDocstore
from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from pydantic import BaseModel, ConfigDict, ValidationError

FORMAT_NAME = "hg-genai-workshop-faiss"
FORMAT_VERSION = 1
INDEX_FILE = "index.faiss"
DOCSTORE_FILE = "docstore.json"
LEGACY_PICKLE_FILE = "index.pkl"


class IncompatibleVectorStoreError(RuntimeError):
    pass


class StoredDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_content: str
    metadata: dict[str, Any]


class VectorStoreManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["hg-genai-workshop-faiss"]
    version: Literal[1]
    distance_strategy: str
    normalize_L2: bool
    index_to_docstore_id: dict[int, str]
    documents: dict[str, StoredDocument]


def _incompatible(path: Path, reason: str) -> IncompatibleVectorStoreError:
    return IncompatibleVectorStoreError(
        f"Vector database at '{path}' cannot be loaded: {reason}. Only the "
        f"{FORMAT_NAME} v{FORMAT_VERSION} format (index.faiss + docstore.json) "
        "is supported; legacy pickle (index.pkl) databases are refused and "
        "never unpickled. Rebuild it from its source repository with: "
        "python build.py"
    )


def _validate_json_native(value: Any) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError("Metadata contains a non-finite float")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_native(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Metadata keys must be strings")
            _validate_json_native(item)
        return
    raise TypeError(f"Metadata value of type {type(value).__name__} is not JSON-native")


def save_vectorstore(db: FAISS, path: str | Path) -> None:
    directory = Path(path)
    directory.mkdir(parents=True, exist_ok=True)
    faiss.write_index(db.index, str(directory / INDEX_FILE))

    documents = {}
    for docstore_id in db.index_to_docstore_id.values():
        document = db.docstore.search(docstore_id)
        _validate_json_native(document.metadata)
        documents[docstore_id] = StoredDocument(
            page_content=document.page_content,
            metadata=document.metadata,
        )

    manifest = VectorStoreManifest(
        format=FORMAT_NAME,
        version=FORMAT_VERSION,
        distance_strategy=str(db.distance_strategy.value),
        normalize_L2=db._normalize_L2,
        index_to_docstore_id=db.index_to_docstore_id,
        documents=documents,
    )
    (directory / DOCSTORE_FILE).write_text(manifest.model_dump_json(), encoding="utf-8")


def load_vectorstore(path: str | Path, embeddings: Embeddings) -> FAISS:
    directory = Path(path)
    index_path = directory / INDEX_FILE
    docstore_path = directory / DOCSTORE_FILE
    if not index_path.is_file() or not docstore_path.is_file():
        if (directory / LEGACY_PICKLE_FILE).is_file():
            reason = "it uses the legacy pickle format (index.pkl)"
        else:
            reason = "index.faiss and/or docstore.json not found"
        raise _incompatible(directory, reason)

    try:
        data = json.loads(docstore_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise _incompatible(directory, "docstore.json is not valid JSON") from error

    try:
        manifest = VectorStoreManifest.model_validate(data)
    except ValidationError as error:
        if isinstance(data, dict) and (
            data.get("format") != FORMAT_NAME or data.get("version") != FORMAT_VERSION
        ):
            reason = "unsupported format marker/version"
        else:
            reason = "invalid docstore.json structure"
        raise _incompatible(directory, reason) from error

    try:
        index = faiss.read_index(str(index_path))
    except RuntimeError as error:
        raise _incompatible(directory, "index.faiss could not be read") from error

    if index.ntotal != len(manifest.index_to_docstore_id) or any(
        docstore_id not in manifest.documents
        for docstore_id in manifest.index_to_docstore_id.values()
    ):
        raise _incompatible(directory, "index and docstore are inconsistent")

    try:
        distance_strategy = DistanceStrategy(manifest.distance_strategy)
    except ValueError as error:
        raise _incompatible(directory, "invalid docstore.json structure") from error

    return FAISS(
        embedding_function=embeddings,
        index=index,
        docstore=InMemoryDocstore(
            {
                docstore_id: Document(
                    page_content=document.page_content,
                    metadata=document.metadata,
                )
                for docstore_id, document in manifest.documents.items()
            }
        ),
        index_to_docstore_id=manifest.index_to_docstore_id,
        distance_strategy=distance_strategy,
        normalize_L2=manifest.normalize_L2,
    )
