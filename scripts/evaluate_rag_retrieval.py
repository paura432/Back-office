"""Evaluación del RAG comercial de TrackFlow (Hito 7, fase 5b).

Mide Recall@3 de ``data/eval/test-queries.json`` contra la colección
``trackflow_knowledge`` y deja las puntuaciones de similitud con las que se
eligió ``min_score``. Con ``--answers`` también genera la respuesta de cada
pregunta con ``query()`` y comprueba que ninguna cifra de la respuesta sea
distinta de las del contexto recuperado (faithfulness del BRIEFING).

Necesita Qdrant levantado y ``GEEKS_LLM_API_KEY``. Desde la raíz::

    uv run --project data/pipelines python scripts/evaluate_rag_retrieval.py --setup --answers

Resultados en ``data/eval/rag/``.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data.pipelines import rag
from data.process import rag as store

QUERIES = ROOT / "data" / "eval" / "test-queries.json"
OUT_DIR = ROOT / "data" / "eval" / "rag"
RECALL_TARGET = 0.80  # BRIEFING §4
K = 3
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


_REFERENCE = re.compile(r"\[\d+\]")  # "[1]": número de fragmento, no una cifra de negocio


def numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in _NUMBER.findall(_REFERENCE.sub("", text))}


def evaluate_retrieval(queries: list[dict], min_score: float) -> list[dict]:
    rows = []
    for q in queries:
        expected = (q["expected"]["source_document"], q["expected"]["chunk_index"])
        hits = rag.scored_search(q["question"], k=K)
        top = [((p["source_document"], p["chunk_index"]), round(s, 4)) for p, s in hits]
        rank = next((i for i, (key, _) in enumerate(top, start=1) if key == expected), None)
        rows.append({
            "id": q["id"],
            "question": q["question"],
            "expected": f"{expected[0]}#{expected[1]}",
            "top3": [f"{doc}#{idx} ({score})" for (doc, idx), score in top],
            "rank": rank,
            "expected_score": top[rank - 1][1] if rank else None,
            "hit": rank is not None,
            "hit_with_threshold": rank is not None and top[rank - 1][1] >= min_score,
        })
    return rows


def evaluate_out_of_scope(questions: list[dict], min_score: float) -> list[dict]:
    rows = []
    for q in questions:
        hits = rag.scored_search(q["question"], k=K)
        best_payload, best_score = hits[0] if hits else ({}, 0.0)
        rows.append({
            "id": q["id"],
            "question": q["question"],
            "best_match": f"{best_payload.get('source_document')}#{best_payload.get('chunk_index')}",
            "best_score": round(best_score, 4),
            "chunks_above_threshold": sum(score >= min_score for _, score in hits),
        })
    return rows


def evaluate_answers(questions: list[dict], min_score: float) -> list[dict]:
    """Respuesta generada de cada pregunta y cifras que no estén en su contexto."""
    rows = []
    for q in questions:
        context = rag.retrieve(q["question"], min_score=min_score)
        answer = rag.generate_answer(q["question"], context)
        allowed = numbers(" ".join(c["text"] for c in context)) | numbers(q["question"])
        unsupported = sorted(numbers(answer) - allowed)
        rows.append({
            "id": q["id"],
            "question": q["question"],
            "context": [f"{c['source_document']}#{c['chunk_index']}" for c in context],
            "answer": answer,
            "unsupported_numbers": unsupported,
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--setup", action="store_true", help="ejecuta setup() antes de evaluar")
    parser.add_argument("--answers", action="store_true", help="genera las respuestas y revisa sus cifras")
    args = parser.parse_args()

    data = json.loads(QUERIES.read_text(encoding="utf-8"))
    settings = store.get_settings()
    min_score = rag._min_score_from_env()
    if args.setup:
        print(f"setup(): {store.setup()} chunks en {store.COLLECTION}")

    retrieval = evaluate_retrieval(data["queries"], min_score)
    out_of_scope = evaluate_out_of_scope(data["out_of_scope"], min_score)
    recall = sum(r["hit"] for r in retrieval) / len(retrieval)
    recall_threshold = sum(r["hit_with_threshold"] for r in retrieval) / len(retrieval)
    summary = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "collection": store.COLLECTION,
        "points": store.get_qdrant_client().count(store.COLLECTION, exact=True).count,
        "embedding_model": settings.embedding_model,
        "generation_model": settings.generation_model,
        "min_score": min_score,
        "queries": len(retrieval),
        "recall_at_3": round(recall, 4),
        "recall_at_3_with_min_score": round(recall_threshold, 4),
        "target": RECALL_TARGET,
        "lowest_expected_score": min(r["expected_score"] for r in retrieval if r["expected_score"] is not None),
        "highest_out_of_scope_score": max(r["best_score"] for r in out_of_scope),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "retrieval_eval.json").write_text(
        json.dumps({"summary": summary, "queries": retrieval, "out_of_scope": out_of_scope},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for r in retrieval:
        print(f"{r['id']} {'OK ' if r['hit'] else 'MISS'} rank={r['rank']} {r['expected']} top3={r['top3']}")
    for r in out_of_scope:
        print(f"{r['id']} best={r['best_score']} {r['best_match']} above_threshold={r['chunks_above_threshold']}")

    if args.answers:
        answers = evaluate_answers(data["queries"] + data["out_of_scope"], min_score)
        (OUT_DIR / "answers.json").write_text(json.dumps(answers, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        flagged = [a["id"] for a in answers if a["unsupported_numbers"]]
        print(f"Respuestas generadas: {len(answers)}; con cifras fuera del contexto: {flagged or 'ninguna'}")

    return 0 if recall_threshold >= RECALL_TARGET else 1


if __name__ == "__main__":
    raise SystemExit(main())
