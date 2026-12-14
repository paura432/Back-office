"""POST /knowledge/query: pregunta de un account manager → respuesta generada.

El router no recupera ni genera nada: valida la petición, llama a
``query()`` de ``data/pipelines/rag.py`` y traduce los errores a HTTP.
"""
import logging

from fastapi import APIRouter, HTTPException, status

from data.pipelines import rag

from .schemas import KnowledgeAnswer, KnowledgeQuery

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
logger = logging.getLogger("trackflow.knowledge")


@router.post(
    "/query",
    response_model=KnowledgeAnswer,
    responses={503: {"description": "Qdrant or the 4Geeks LLM gateway unavailable or not configured."}},
)
def knowledge_query(body: KnowledgeQuery) -> KnowledgeAnswer:
    """Respuesta del asistente comercial de TrackFlow, generada por el modelo a
    partir de la base de conocimiento ``trackflow_knowledge``."""
    try:
        return KnowledgeAnswer(answer=rag.query(body.question))
    except rag.KnowledgeBaseUnavailable as exc:
        logger.error("knowledge_unavailable reason=%s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Knowledge base unavailable") from exc
