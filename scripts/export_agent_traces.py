"""Corre los casos de eval del agente contra el grafo real y guarda sus traces.

Cada caso de ``data/eval/agent/cases.json`` es una corrida del grafo de
``services/agent`` con Qdrant y el gateway LLM de 4Geeks reales. Su trace
(el mismo que devuelve ``GET /agent/traces/{trace_id}``) queda en
``data/eval/agent/traces/<id>.json``. Los evals
(``tests/pipelines/test_agent_evals.py``) comprueban esos archivos, así que
no llaman al modelo en cada ejecución.

Necesita Qdrant con la colección indexada y ``GEEKS_LLM_API_KEY``. Desde la raíz::

    uv run --project data/pipelines python scripts/export_agent_traces.py
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.agent.graph import build_agent_graph, run_agent
from services.agent.tracing import export_trace

CASES = ROOT / "data" / "eval" / "agent" / "cases.json"
OUT_DIR = ROOT / "data" / "eval" / "agent" / "traces"


def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    graph = build_agent_graph()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for case in cases:
        trace_id, _ = run_agent(graph, case["question"])
        trace = {"case_id": case["id"], "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
                 **export_trace(graph, trace_id)}
        path = OUT_DIR / f"{case['id']}.json"
        path.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        route = " → ".join(step["node"] for step in trace["steps"])
        print(f"{case['id']}: {trace['status']} · {route}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
