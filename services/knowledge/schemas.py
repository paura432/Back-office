"""Contrato de POST /knowledge/query (enunciado del Hito 7, fase 3)."""
from pydantic import BaseModel, ConfigDict, Field


class KnowledgeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=3, max_length=1000, description="Pregunta en lenguaje natural.")


class KnowledgeAnswer(BaseModel):
    """Solo la respuesta generada: sin chunks, puntuaciones ni IDs de Qdrant."""

    model_config = ConfigDict(extra="forbid")

    answer: str
