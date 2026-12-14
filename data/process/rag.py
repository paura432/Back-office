"""Preparación e indexación de la base de conocimiento comercial de TrackFlow.

Hito 7 (RAG y Base de Conocimiento), BRIEFING ``07-trainning-rag/trackflow``.
Este módulo tiene dos de las cuatro piezas del RAG:

- ``embed(text)``: vector de un texto con el modelo de embeddings del gateway
  LLM de 4Geeks. Lo usan tanto la indexación como la consulta.
- ``setup()``: lee ``docs/company-knowledge-base/``, divide cada documento en
  chunks semánticos, los embebe y los guarda en la colección
  ``trackflow_knowledge`` de Qdrant.

La recuperación y la generación están en ``data/pipelines/rag.py``. Diseño
completo en ``docs/rag/rag-design.md``.

Uso, desde la raíz del monorepo y con Qdrant levantado::

    uv run --project data/pipelines python -m data.process.rag
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from openai import OpenAI
from qdrant_client import QdrantClient, models

logger = logging.getLogger("trackflow.rag")

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = REPO_ROOT / "docs" / "company-knowledge-base"

# Valores fijados por el BRIEFING (secciones 2 y 3).
COMPANY = "trackflow"
COLLECTION = "trackflow_knowledge"
SOURCE_DOCUMENTS = ("sla-delivery", "returns-policy", "carrier-coverage", "storage-pricing")
DISTANCE = models.Distance.COSINE

# Gateway LLM de 4Geeks (compatible con la API de OpenAI). Los dos modelos son
# distintos a propósito: uno solo convierte texto en vectores, el otro redacta.
DEFAULT_LLM_BASE_URL = "https://llm.4geeks.ai/v1"
DEFAULT_EMBEDDING_MODEL = "madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b"
DEFAULT_GENERATION_MODEL = "madrid-spain/openrouter/deepseek/deepseek-v4-flash"
DEFAULT_QDRANT_URL = "http://localhost:6333"

# Etiqueta inicial de un bloque ("Ventana de devolución estándar: ..."), usada
# como subsección cuando el documento no tiene subtítulos Markdown.
_LEAD_IN = re.compile(r"^([^\n:.]{3,40}):\s")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_DOCUMENT_FILE = re.compile(rf"^{COMPANY}-(?P<doc>[a-z0-9-]+)\.(?P<lang>[a-z]{{2}})\.md$")


class RagConfigurationError(RuntimeError):
    """Falta configuración (clave del gateway, modelos iguales, ...)."""


@dataclass(frozen=True)
class Settings:
    qdrant_url: str
    qdrant_api_key: str | None
    llm_base_url: str
    llm_api_key: str | None
    embedding_model: str
    generation_model: str


def get_settings() -> Settings:
    """Configuración desde variables de entorno (ver ``.env.example``)."""
    settings = Settings(
        qdrant_url=os.environ.get("QDRANT_URL") or DEFAULT_QDRANT_URL,
        qdrant_api_key=os.environ.get("QDRANT_API_KEY") or None,
        llm_base_url=os.environ.get("GEEKS_LLM_BASE_URL") or DEFAULT_LLM_BASE_URL,
        llm_api_key=os.environ.get("GEEKS_LLM_API_KEY") or None,
        embedding_model=os.environ.get("RAG_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL,
        generation_model=os.environ.get("RAG_GENERATION_MODEL") or DEFAULT_GENERATION_MODEL,
    )
    if settings.embedding_model == settings.generation_model:
        raise RagConfigurationError(
            "RAG_EMBEDDING_MODEL y RAG_GENERATION_MODEL deben ser modelos distintos"
        )
    return settings


@lru_cache(maxsize=4)
def _qdrant_client(url: str, api_key: str | None) -> QdrantClient:
    return QdrantClient(url=url, api_key=api_key, timeout=10)


def get_qdrant_client() -> QdrantClient:
    settings = get_settings()
    return _qdrant_client(settings.qdrant_url, settings.qdrant_api_key)


@lru_cache(maxsize=4)
def _llm_client(base_url: str, api_key: str) -> OpenAI:
    return OpenAI(base_url=base_url, api_key=api_key, timeout=60, max_retries=2)


def get_llm_client() -> OpenAI:
    """Cliente del gateway LLM de 4Geeks, compartido por embeddings y generación."""
    settings = get_settings()
    if not settings.llm_api_key:
        raise RagConfigurationError("Falta GEEKS_LLM_API_KEY (clave del gateway LLM de 4Geeks)")
    return _llm_client(settings.llm_base_url, settings.llm_api_key)


def normalize_text(text: str) -> str:
    """Preprocesado común a chunks y preguntas: espacios colapsados y sin bordes."""
    return re.sub(r"\s+", " ", text).strip()


def embed(text: str) -> list[float]:
    """Vector de ``text`` con el modelo de embeddings (nunca el de generación).

    Se usa igual al indexar los chunks y al consultar con la pregunta del
    usuario, para que ambos vectores vivan en el mismo espacio.
    """
    clean = normalize_text(text)
    if not clean:
        raise ValueError("No se puede embeber un texto vacío")
    response = get_llm_client().embeddings.create(model=get_settings().embedding_model, input=clean)
    return list(response.data[0].embedding)


# --------------------------------------------------------------------------- chunking


@dataclass(frozen=True)
class Chunk:
    source_document: str
    section: str
    language: str
    chunk_index: int
    text: str

    @property
    def point_id(self) -> str:
        """ID determinista: volver a ejecutar ``setup()`` sobrescribe, no duplica."""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{COMPANY}/{self.source_document}/{self.chunk_index}"))

    def payload(self) -> dict:
        return {
            "company": COMPANY,
            "source_document": self.source_document,
            "section": self.section,
            "language": self.language,
            "chunk_index": self.chunk_index,
            "text": self.text,
        }


def _unwrap(lines: list[str]) -> str:
    """Une las líneas cortadas a mano de un bloque; cada elemento de lista va en su línea."""
    items: list[str] = []
    for line in lines:
        stripped = line.strip()
        if items and not _LIST_ITEM.match(line):
            items[-1] = f"{items[-1]} {stripped}"
        else:
            items.append(stripped)
    return "\n".join(items)


def _blocks(markdown: str) -> list[tuple[list[str], str]]:
    """Bloques de párrafo o lista con la ruta de encabezados en la que están."""
    headings: list[str] = []
    blocks: list[tuple[list[str], str]] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            blocks.append((list(headings), _unwrap(current)))
            current.clear()

    for line in markdown.splitlines():
        heading = _HEADING.match(line.strip())
        if heading:
            flush()
            level = len(heading.group(1))
            headings[level - 1:] = [heading.group(2)]
        elif not line.strip():
            flush()
        else:
            current.append(line)
    flush()
    return blocks


def chunk_document(markdown: str, *, source_document: str, language: str) -> list[Chunk]:
    """Divide un documento en chunks semánticos.

    La unidad es el bloque de párrafo o lista: una regla de negocio de estos
    documentos nunca cruza una línea en blanco, así que un chunk nunca corta
    una frase ni separa una condición de su regla. Un bloque que termina en
    ``:`` (una introducción del tipo "trabaja con transportistas distintos
    según el país:") se une al siguiente, porque por sí solo no responde nada.

    Cada chunk lleva delante el título del documento y su sección, para que
    sea autocontenido al embeberlo y al leerlo en el prompt.
    """
    raw = _blocks(markdown)
    merged: list[tuple[list[str], str]] = []
    pending: tuple[list[str], str] | None = None
    for path, body in raw:
        if pending is not None and pending[0] == path:
            body = f"{pending[1]}\n{body}"
        elif pending is not None:
            merged.append(pending)
        pending = None
        if body.endswith(":"):
            pending = (path, body)
        else:
            merged.append((path, body))
    if pending is not None:
        merged.append(pending)

    chunks = []
    for index, (path, body) in enumerate(merged):
        title = path[0] if path else source_document
        subsections = path[1:]
        if not subsections:
            # Sin subtítulos: la etiqueta inicial del bloque hace de subsección
            # (de la última línea que no es lista, para saltar la introducción unida).
            last_paragraph = [line for line in body.split("\n") if not _LIST_ITEM.match(line)]
            lead_in = _LEAD_IN.match(last_paragraph[-1]) if last_paragraph else None
            if lead_in:
                subsections = [lead_in.group(1).strip()]
        section = " › ".join([title, *subsections])
        chunks.append(
            Chunk(
                source_document=source_document,
                section=section,
                language=language,
                chunk_index=index,
                text=f"{section}\n{body}",
            )
        )
    return chunks


def load_chunks(knowledge_dir: Path = KNOWLEDGE_DIR) -> list[Chunk]:
    """Todos los chunks del corpus. Solo acepta los documentos del BRIEFING (el README se ignora)."""
    files = [path for path in sorted(knowledge_dir.glob("*.md")) if path.name.lower() != "readme.md"]
    if not files:
        raise FileNotFoundError(f"No hay documentos en {knowledge_dir}")
    chunks: list[Chunk] = []
    for path in files:
        match = _DOCUMENT_FILE.match(path.name)
        if not match or match["doc"] not in SOURCE_DOCUMENTS:
            raise ValueError(f"{path.name} no es un documento fuente del BRIEFING ({', '.join(SOURCE_DOCUMENTS)})")
        chunks.extend(
            chunk_document(path.read_text(encoding="utf-8"), source_document=match["doc"], language=match["lang"])
        )
    missing = set(SOURCE_DOCUMENTS) - {chunk.source_document for chunk in chunks}
    if missing:
        raise ValueError(f"Faltan documentos fuente del BRIEFING: {', '.join(sorted(missing))}")
    return chunks


# --------------------------------------------------------------------------- indexación


def _ensure_collection(client: QdrantClient, dimension: int) -> None:
    """Crea la colección o la recrea si cambió la dimensión o la métrica."""
    if client.collection_exists(COLLECTION):
        vectors = client.get_collection(COLLECTION).config.params.vectors
        if vectors.size == dimension and vectors.distance == DISTANCE:
            return
        logger.warning("rag_collection_recreated collection=%s dimension=%s", COLLECTION, dimension)
        client.delete_collection(COLLECTION)
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=models.VectorParams(size=dimension, distance=DISTANCE),
    )


def _stored_ids(client: QdrantClient) -> set[str]:
    ids: set[str] = set()
    offset = None
    while True:
        points, offset = client.scroll(COLLECTION, limit=256, offset=offset, with_payload=False, with_vectors=False)
        ids.update(str(point.id) for point in points)
        if offset is None:
            return ids


def setup(
    knowledge_dir: Path = KNOWLEDGE_DIR,
    *,
    client: QdrantClient | None = None,
    embed_fn: Callable[[str], list[float]] = embed,
) -> int:
    """Indexa el corpus en ``trackflow_knowledge`` y devuelve cuántos chunks hay.

    Idempotente: cada chunk tiene un ID determinista (documento + posición),
    así que repetirlo sobrescribe los mismos puntos; los que ya no existen en
    el corpus (un documento que se acortó) se borran al final.
    """
    client = client or get_qdrant_client()
    chunks = load_chunks(knowledge_dir)
    vectors = [embed_fn(chunk.text) for chunk in chunks]
    _ensure_collection(client, len(vectors[0]))
    client.upsert(
        collection_name=COLLECTION,
        points=[
            models.PointStruct(id=chunk.point_id, vector=vector, payload=chunk.payload())
            for chunk, vector in zip(chunks, vectors)
        ],
        wait=True,
    )
    stale = _stored_ids(client) - {chunk.point_id for chunk in chunks}
    if stale:
        client.delete(COLLECTION, points_selector=models.PointIdsList(points=sorted(stale)), wait=True)
    per_document = Counter(chunk.source_document for chunk in chunks)
    logger.info("rag_setup collection=%s chunks=%d per_document=%s removed=%d",
                COLLECTION, len(chunks), dict(per_document), len(stale))
    return len(chunks)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    total = setup()
    stored = get_qdrant_client().count(COLLECTION, exact=True).count
    print(f"Colección {COLLECTION}: {total} chunks indexados, {stored} puntos en Qdrant")
    for document, count in sorted(Counter(chunk.source_document for chunk in load_chunks()).items()):
        print(f"  {document}: {count}")
