"""Agente de soporte comercial en LangGraph (Agentic Engineering, Parte 1).

Envuelve las funciones del RAG de ``data/pipelines/rag.py`` en un grafo
compilado con checkpointer y trace por corrida. La API de ``services/api``
monta su router (``POST /agent/query`` y ``GET /agent/traces/{trace_id}``).
"""
