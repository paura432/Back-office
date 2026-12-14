"""Tests del RAG comercial de TrackFlow (data/process/rag.py y data/pipelines/rag.py).

Sin servicios externos: Qdrant es el modo en memoria del propio cliente
(``QdrantClient(":memory:")``) y el gateway LLM de 4Geeks es un doble que
devuelve vectores y respuestas fijas y anota lo que recibe.

    uv run --project data/pipelines python -m pytest tests/pipelines/test_rag.py
"""
import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

from data.pipelines import rag
from data.process import rag as store

REPO = Path(__file__).resolve().parents[2]
TEST_QUERIES = REPO / "data" / "eval" / "test-queries.json"


class FakeLLM:
    """Doble del cliente OpenAI del gateway: embeddings y chat."""

    def __init__(self, answer="Respuesta del modelo.\nFuente: SLA de Entrega", vector=(0.1, 0.2, 0.3)):
        self.answer = answer
        self.vector = list(vector)
        self.chat_calls: list[dict] = []
        self.embedding_calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat))
        self.embeddings = SimpleNamespace(create=self._embed)

    def _chat(self, **kwargs):
        self.chat_calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.answer))])

    def _embed(self, **kwargs):
        self.embedding_calls.append(kwargs)
        return SimpleNamespace(data=[SimpleNamespace(embedding=self.vector)])


@pytest.fixture(autouse=True)
def rag_env(monkeypatch):
    monkeypatch.setenv("GEEKS_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("RAG_EMBEDDING_MODEL", "embedding-model-test")
    monkeypatch.setenv("RAG_GENERATION_MODEL", "generation-model-test")
    monkeypatch.delenv("RAG_MIN_SCORE", raising=False)


def unit(angle_degrees: float) -> list[float]:
    """Vector 2D unitario: la similitud coseno con [1, 0] es cos(ángulo)."""
    radians = math.radians(angle_degrees)
    return [math.cos(radians), math.sin(radians)]


@pytest.fixture
def qdrant(monkeypatch):
    """Colección en memoria con tres chunks a similitud 1.0, 0.6 y 0.0 de la pregunta."""
    client = QdrantClient(":memory:")
    client.create_collection(store.COLLECTION, vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
    chunks = [
        ("returns-policy", 1, unit(0), "Ventana de devolución estándar: 30 días desde la entrega."),
        ("sla-delivery", 2, unit(math.degrees(math.acos(0.6))), "TrackFlow no garantiza SLA en alta demanda."),
        ("storage-pricing", 0, unit(90), "Tarifa estándar: 16 EUR por metro cúbico al mes."),
    ]
    client.upsert(store.COLLECTION, points=[
        models.PointStruct(id=i, vector=vector, payload={
            "company": "trackflow", "source_document": doc, "section": doc, "language": "es",
            "chunk_index": index, "text": text,
        })
        for i, (doc, index, vector, text) in enumerate(chunks)
    ])
    monkeypatch.setattr(store, "get_qdrant_client", lambda: client)
    monkeypatch.setattr(store, "embed", lambda text: unit(0))
    return client


# --------------------------------------------------------------------------- retrieve()


def test_retrieve_excludes_results_below_min_score(qdrant):
    result = rag.retrieve("¿Cuál es la ventana de devolución?", k=5, min_score=0.5)
    assert [chunk["source_document"] for chunk in result] == ["returns-policy", "sla-delivery"]
    assert "storage-pricing" not in {chunk["source_document"] for chunk in result}


def test_retrieve_can_return_fewer_than_k(qdrant):
    assert len(rag.retrieve("pregunta", k=5, min_score=0.5)) == 2
    assert len(rag.retrieve("pregunta", k=5, min_score=0.9)) == 1


def test_retrieve_returns_nothing_when_no_chunk_reaches_the_threshold(qdrant):
    assert rag.retrieve("pregunta", k=5, min_score=1.01) == []


def test_retrieve_respects_k(qdrant):
    result = rag.retrieve("pregunta", k=1, min_score=0.0)
    assert [chunk["source_document"] for chunk in result] == ["returns-policy"]


def test_retrieve_returns_plain_payload_dicts(qdrant):
    result = rag.retrieve("pregunta", k=5, min_score=0.0)
    assert all(type(chunk) is dict for chunk in result)
    assert set(result[0]) == {"company", "source_document", "section", "language", "chunk_index", "text"}
    assert "score" not in result[0]


def test_retrieve_uses_rag_min_score_from_environment(qdrant, monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.9")
    assert len(rag.retrieve("pregunta")) == 1


def test_retrieve_default_threshold_is_applied(qdrant, monkeypatch):
    # Sin min_score ni RAG_MIN_SCORE se usa DEFAULT_MIN_SCORE.
    monkeypatch.setattr(rag, "DEFAULT_MIN_SCORE", 0.5)
    assert [c["source_document"] for c in rag.retrieve("pregunta")] == ["returns-policy", "sla-delivery"]
    monkeypatch.setattr(rag, "DEFAULT_MIN_SCORE", 0.9)
    assert [c["source_document"] for c in rag.retrieve("pregunta")] == ["returns-policy"]


def test_retrieve_reports_unavailable_qdrant(monkeypatch):
    def broken():
        raise ResponseHandlingException(ConnectionError("refused"))

    class Client:
        query_points = staticmethod(lambda **kwargs: broken())

    monkeypatch.setattr(store, "get_qdrant_client", lambda: Client())
    monkeypatch.setattr(store, "embed", lambda text: unit(0))
    with pytest.raises(rag.KnowledgeBaseUnavailable):
        rag.retrieve("pregunta", min_score=0.5)


# --------------------------------------------------------------------------- query() y generate_answer()


CHUNK = {
    "company": "trackflow", "source_document": "returns-policy", "language": "es", "chunk_index": 1,
    "section": "Política de Devoluciones › Ventana de devolución estándar",
    "text": "Política de Devoluciones › Ventana de devolución estándar\nVentana de devolución estándar: 30 días desde la entrega.",
}


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM(answer="La ventana estándar es de 30 días desde la entrega.\nFuente: Política de Devoluciones")
    monkeypatch.setattr(store, "get_llm_client", lambda: fake)
    return fake


def test_query_returns_the_model_output(monkeypatch, llm):
    monkeypatch.setattr(rag, "retrieve", lambda question: [CHUNK])
    answer = rag.query("¿Cuál es la ventana de devolución estándar?")
    assert answer == llm.answer
    assert len(llm.chat_calls) == 1


def test_query_never_returns_raw_chunk_text(monkeypatch, llm):
    monkeypatch.setattr(rag, "retrieve", lambda question: [CHUNK])
    answer = rag.query("¿Cuál es la ventana de devolución estándar?")
    assert answer != CHUNK["text"]
    assert CHUNK["text"] not in answer


def test_query_is_retrieve_then_generate(monkeypatch):
    calls = []
    monkeypatch.setattr(rag, "retrieve", lambda question: calls.append(("retrieve", question)) or [CHUNK])
    monkeypatch.setattr(rag, "generate_answer", lambda question, context: calls.append(("generate", context)) or "ok")
    assert rag.query("pregunta") == "ok"
    assert calls == [("retrieve", "pregunta"), ("generate", [CHUNK])]


def test_generation_prompt_carries_context_sources_and_sales_voice(llm):
    rag.generate_answer("¿Cuál es la ventana de devolución estándar?", [CHUNK])
    system, user = llm.chat_calls[0]["messages"]
    assert system["role"] == "system" and "account manager de TrackFlow" in system["content"]
    assert "Miguel Torres" in system["content"]
    assert "Responde solo con la información del CONTEXTO" in system["content"]
    assert CHUNK["text"] in user["content"]
    assert "Documento: returns-policy · Sección: Política de Devoluciones › Ventana de devolución estándar" in user["content"]
    assert user["content"].rstrip().endswith("¿Cuál es la ventana de devolución estándar?")


def test_empty_context_still_goes_through_the_model_with_no_information_instruction(monkeypatch):
    fake = FakeLLM(answer="No tengo esa información en la documentación estándar de TrackFlow.")
    monkeypatch.setattr(store, "get_llm_client", lambda: fake)
    monkeypatch.setattr(rag, "retrieve", lambda question: [])
    assert rag.query("¿Qué tiempo hará mañana?") == fake.answer
    user = fake.chat_calls[0]["messages"][1]["content"]
    assert rag.NO_CONTEXT_MARKER in user
    assert "no inventes datos" in fake.chat_calls[0]["messages"][0]["content"]


def test_generation_uses_the_generation_model_and_embed_the_embedding_model(llm):
    rag.generate_answer("pregunta", [CHUNK])
    store.embed("  ¿Cuál es\n la ventana?  ")
    assert llm.chat_calls[0]["model"] == "generation-model-test"
    assert llm.embedding_calls == [{"model": "embedding-model-test", "input": "¿Cuál es la ventana?"}]


def test_same_model_for_embeddings_and_generation_is_rejected(monkeypatch):
    monkeypatch.setenv("RAG_GENERATION_MODEL", "embedding-model-test")
    with pytest.raises(store.RagConfigurationError):
        store.get_settings()


def test_missing_gateway_key_is_reported_as_unavailable(monkeypatch):
    monkeypatch.delenv("GEEKS_LLM_API_KEY")
    with pytest.raises(rag.KnowledgeBaseUnavailable):
        rag.generate_answer("pregunta", [CHUNK])


def test_empty_model_answer_is_an_error_not_an_empty_reply(monkeypatch):
    monkeypatch.setattr(store, "get_llm_client", lambda: FakeLLM(answer="   "))
    with pytest.raises(rag.KnowledgeBaseUnavailable):
        rag.generate_answer("pregunta", [CHUNK])


# --------------------------------------------------------------------------- chunking y setup()


def test_every_briefing_document_produces_at_least_three_chunks():
    chunks = store.load_chunks()
    per_document = {doc: sum(c.source_document == doc for c in chunks) for doc in store.SOURCE_DOCUMENTS}
    assert all(count >= 3 for count in per_document.values()), per_document
    assert {c.language for c in chunks} == {"es"}


def test_chunks_never_cut_a_paragraph_or_list():
    """Cada párrafo y cada elemento de lista de los documentos aparece entero en un único chunk."""
    chunks = store.load_chunks()
    for path in sorted(store.KNOWLEDGE_DIR.glob("trackflow-*.md")):
        document = path.name.removeprefix("trackflow-").removesuffix(".es.md")
        texts = [store.normalize_text(c.text) for c in chunks if c.source_document == document]
        paragraphs = [p for p in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")) if not p.startswith("#")]
        for paragraph in paragraphs:
            for unit_text in re.split(r"\n(?=\s*(?:[-*+]|\d+[.)])\s)", paragraph):
                needle = store.normalize_text(unit_text)
                assert sum(needle in text for text in texts) == 1, (document, needle)
        assert all(text.endswith((".", ")")) for text in texts), document


def test_introduction_ending_in_colon_is_merged_with_the_next_block():
    markdown = "# Doc\n\nTrabaja con dos países:\n\nEspaña (Zaragoza): SEUR.\n- SEUR: Aragón rural.\n\nOtro párrafo.\n"
    chunks = store.chunk_document(markdown, source_document="carrier-coverage", language="es")
    assert [c.section for c in chunks] == ["Doc › España (Zaragoza)", "Doc"]
    assert chunks[0].text == "Doc › España (Zaragoza)\nTrabaja con dos países:\nEspaña (Zaragoza): SEUR.\n- SEUR: Aragón rural."


def test_markdown_subheadings_become_the_section():
    markdown = "# Política\n\n## Plazos\n\nTreinta días.\n\n## Costes\n\nLos paga la marca.\n"
    chunks = store.chunk_document(markdown, source_document="returns-policy", language="es")
    assert [(c.section, c.chunk_index) for c in chunks] == [("Política › Plazos", 0), ("Política › Costes", 1)]


def test_point_ids_are_deterministic_and_unique():
    first, second = store.load_chunks(), store.load_chunks()
    assert [c.point_id for c in first] == [c.point_id for c in second]
    assert len({c.point_id for c in first}) == len(first)


def test_load_chunks_ignores_the_folder_readme(tmp_path):
    for path in store.KNOWLEDGE_DIR.glob("trackflow-*.md"):
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "README.md").write_text("# Corpus\n\nCopiado del syllabus.\n", encoding="utf-8")
    assert len(store.load_chunks(tmp_path)) == len(store.load_chunks())


def test_load_chunks_rejects_documents_outside_the_briefing(tmp_path):
    (tmp_path / "trackflow-pricing-secrets.es.md").write_text("# X\n\nTexto.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no es un documento fuente"):
        store.load_chunks(tmp_path)


def fake_embedding(text: str) -> list[float]:
    return [float(len(text)), float(sum(map(ord, text)) % 97), 1.0]


def test_setup_indexes_every_chunk_with_its_metadata():
    client = QdrantClient(":memory:")
    total = store.setup(client=client, embed_fn=fake_embedding)
    assert total == len(store.load_chunks()) == client.count(store.COLLECTION, exact=True).count
    points, _ = client.scroll(store.COLLECTION, limit=100, with_payload=True)
    assert {p.payload["source_document"] for p in points} == set(store.SOURCE_DOCUMENTS)
    for point in points:
        assert {"company", "source_document", "section", "language", "chunk_index", "text"} <= set(point.payload)
        assert point.payload["company"] == "trackflow"


def test_setup_is_idempotent_and_removes_stale_chunks(tmp_path):
    client = QdrantClient(":memory:")
    for path in store.KNOWLEDGE_DIR.glob("trackflow-*.md"):
        (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    first = store.setup(tmp_path, client=client, embed_fn=fake_embedding)
    assert store.setup(tmp_path, client=client, embed_fn=fake_embedding) == first
    assert client.count(store.COLLECTION, exact=True).count == first

    returns = tmp_path / "trackflow-returns-policy.es.md"
    returns.write_text(returns.read_text(encoding="utf-8").rsplit("\n\n", 1)[0] + "\n", encoding="utf-8")
    assert store.setup(tmp_path, client=client, embed_fn=fake_embedding) == first - 1
    assert client.count(store.COLLECTION, exact=True).count == first - 1


def test_setup_recreates_the_collection_when_the_vector_size_changes():
    client = QdrantClient(":memory:")
    store.setup(client=client, embed_fn=lambda text: [1.0, 0.0])
    store.setup(client=client, embed_fn=fake_embedding)
    assert client.get_collection(store.COLLECTION).config.params.vectors.size == 3


# --------------------------------------------------------------------------- set de evaluación


def test_test_queries_cover_the_briefing_and_point_at_real_chunks():
    data = json.loads(TEST_QUERIES.read_text(encoding="utf-8"))
    queries = data["queries"]
    chunks = {(c.source_document, c.chunk_index): c.text for c in store.load_chunks()}
    assert data["collection"] == store.COLLECTION
    assert len(queries) >= 8
    assert {q["expected"]["source_document"] for q in queries} == set(store.SOURCE_DOCUMENTS)
    assert any(re.search(r"black friday|rebajas", q["question"], re.IGNORECASE) for q in queries)
    for q in queries:
        key = (q["expected"]["source_document"], q["expected"]["chunk_index"])
        assert q["evidence"] in chunks[key], q["id"]
