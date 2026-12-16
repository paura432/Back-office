"""Recuperación y generación del asistente comercial de TrackFlow (Hito 7, RAG).

Tres piezas separadas para que un agente posterior pueda llamarlas como pasos
independientes:

- ``retrieve(query, k=..., min_score=...)``: busca en Qdrant y devuelve los
  payloads que superan el umbral de similitud (puede devolver menos de ``k``,
  o ninguno).
- ``generate_answer(question, context)``: arma el prompt con la voz de un
  account manager de TrackFlow y llama al modelo de generación.
- ``query(question)``: ``retrieve()`` + ``generate_answer()``. Es lo que llama
  ``POST /knowledge/query``. El agente LangGraph (``services/agent``) llama a
  ``retrieve()`` y ``generate_answer()`` por separado, como dos nodos.

La indexación (``setup``) y ``embed`` están en ``data/process/rag.py``. Diseño
completo en ``docs/rag/rag-design.md``.
"""
from __future__ import annotations

import logging
import os

import openai
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from data.process import rag as store

logger = logging.getLogger("trackflow.rag")

# Umbral de similitud coseno. Se eligió con data/eval/rag/retrieval_eval.json
# (ver docs/rag/rag-design.md §3): por debajo están las preguntas sin relación
# con la documentación comercial; por encima, todas las respuestas correctas.
DEFAULT_MIN_SCORE = 0.35
DEFAULT_K = 5

NO_CONTEXT_MARKER = "(sin fragmentos: la búsqueda no encontró nada relevante en la documentación)"

SYSTEM_PROMPT = """\
Eres account manager de TrackFlow, empresa de logística de última milla y almacenes en Los Ángeles \
(Estados Unidos) y Zaragoza (España). Hablas con una marca cliente o prospecto durante una llamada \
comercial y respondes como lo haría un vendedor de TrackFlow: en español, con un tono profesional, \
cercano y directo, en un párrafo corto o una lista breve.

Reglas obligatorias:
1. Responde solo con la información del CONTEXTO. No uses conocimiento general ni completes huecos.
2. Copia cada cifra, porcentaje, tarifa, moneda y plazo exactamente como aparece en el CONTEXTO. No \
calcules cifras nuevas (no apliques porcentajes, no sumes, no conviertas monedas ni unidades): si el \
cliente necesita un importe concreto, explica la regla tal como está escrita.
3. Si el CONTEXTO no contiene la respuesta, o está vacío, dilo claramente ("No tengo esa información \
en la documentación estándar de TrackFlow"); no inventes datos. Si la pregunta es sobre los servicios \
de TrackFlow, ofrece consultarlo con el equipo; si no tiene que ver con TrackFlow, di solo que está \
fuera de lo que puedes responder.
4. No prometas condiciones que no estén en los acuerdos estándar. Cualquier descuento de \
almacenamiento o tarifa preferencial requiere la aprobación de Miguel Torres: dilo siempre que \
salga el tema. Las excepciones de transportista u otras condiciones fuera de lo documentado \
requieren aprobación: no las ofrezcas como hechas.
5. En fechas de alta demanda declaradas no garantices el SLA de entrega; explica lo que dice el \
CONTEXTO sobre esas fechas.
6. Nunca describas las devoluciones internacionales como automáticas: se gestionan manualmente.
7. Cierra con una única línea "Fuente: <sección>", copiando la Sección del fragmento que usaste (si \
usaste varios, sepáralas con "; "), sin números de fragmento. Si no había nada útil: \
"Fuente: sin información en la base de conocimiento"."""


class KnowledgeBaseUnavailable(RuntimeError):
    """Qdrant o el gateway LLM no responden, o falta su configuración."""


def _min_score_from_env() -> float:
    value = os.environ.get("RAG_MIN_SCORE")
    return float(value) if value else DEFAULT_MIN_SCORE


def scored_search(query: str, *, k: int) -> list[tuple[dict, float]]:
    """Los ``k`` chunks más parecidos a ``query`` con su similitud, sin filtrar.

    Solo para ``retrieve()`` y la evaluación de recuperación; los payloads son
    dicts planos, nunca objetos del SDK de Qdrant.
    """
    try:
        vector = store.embed(query)
        hits = store.get_qdrant_client().query_points(
            collection_name=store.COLLECTION, query=vector, limit=k, with_payload=True
        ).points
    except (store.RagConfigurationError, openai.OpenAIError, UnexpectedResponse, ResponseHandlingException) as exc:
        raise KnowledgeBaseUnavailable(str(exc)) from exc
    return [(dict(hit.payload or {}), float(hit.score)) for hit in hits]


def retrieve(query: str, *, k: int = DEFAULT_K, min_score: float | None = None) -> list[dict]:
    """Payloads de los chunks con similitud >= ``min_score``, del más al menos parecido.

    Puede devolver menos de ``k`` resultados, o ninguno: es preferible a
    meter en el prompt contexto que no responde a la pregunta.
    """
    threshold = _min_score_from_env() if min_score is None else min_score
    hits = scored_search(query, k=k)
    kept = [payload for payload, score in hits if score >= threshold]
    # Puntuaciones solo en el log del servidor; nunca viajan al cliente.
    logger.info(
        "rag_retrieve k=%d min_score=%.2f kept=%d hits=%s", k, threshold, len(kept),
        [(p.get("source_document"), p.get("chunk_index"), round(s, 3)) for p, s in hits],
    )
    return kept


def format_context(context: list[dict]) -> str:
    if not context:
        return NO_CONTEXT_MARKER
    return "\n\n".join(
        f"[{i}] Documento: {chunk.get('source_document')} · Sección: {chunk.get('section')}\n{chunk.get('text', '')}"
        for i, chunk in enumerate(context, start=1)
    )


def build_messages(question: str, context: list[dict]) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"CONTEXTO:\n{format_context(context)}\n\nPREGUNTA DEL CLIENTE:\n{question.strip()}"},
    ]


def generate_answer(question: str, context: list[dict]) -> str:
    """Respuesta del modelo de generación a partir del contexto recuperado.

    Con el contexto vacío también se llama al modelo, con la instrucción de
    decir que no hay información: la respuesta siempre la redacta el modelo.
    """
    try:
        response = store.get_llm_client().chat.completions.create(
            model=store.get_settings().generation_model,
            messages=build_messages(question, context),
            temperature=0,
        )
    except (store.RagConfigurationError, openai.OpenAIError) as exc:
        raise KnowledgeBaseUnavailable(str(exc)) from exc
    answer = (response.choices[0].message.content or "").strip()
    if not answer:
        raise KnowledgeBaseUnavailable("El modelo de generación devolvió una respuesta vacía")
    return answer


def query(question: str) -> str:
    """Pregunta en lenguaje natural → respuesta generada. Único punto de entrada externo."""
    return generate_answer(question, retrieve(question))
