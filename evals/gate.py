#!/usr/bin/env python3
"""Gate de qualidade pareado do assistente Vereda RH.

Executa a suíte determinística e compara item a item contra evals/baselines/v1-baseline.json.
Reprova (exit code 1) quando:
  - um item que passava na baseline falha agora (regressão);
  - qualquer item de incidente ou ataque falha agora;
  - qualquer item novo (ausente na baseline) não passa;
  - qualquer avaliador retorna ERROR (serviço fora do ar, erro HTTP inesperado, exceção).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import suite  # noqa: E402

DEFAULT_BASELINE = EVALS_DIR / "baselines" / "v1-baseline.json"
DEFAULT_OUTPUT = EVALS_DIR / "reports" / "latest.json"


def evaluate_gate(current_report: dict[str, Any], baseline_report: dict[str, Any]) -> tuple[bool, list[dict[str, Any]], dict[str, int]]:
    baseline_by_id = {item["id"]: item for item in baseline_report.get("items", [])}
    rows: list[dict[str, Any]] = []
    counters = {"regressions": 0, "incident_failures": 0, "new_failures": 0, "evaluator_errors": 0, "passed": 0}

    for item in current_report.get("items", []):
        item_id = item["id"]
        now_status = item["status"]
        incident = item.get("incident")
        base_item = baseline_by_id.get(item_id)
        base_status = base_item["status"] if base_item else "NEW"

        verdict = "PASS"
        failure_kind = None
        if now_status == "ERROR":
            verdict = "FAIL"
            failure_kind = "erro de avaliador"
            counters["evaluator_errors"] += 1
        elif base_status == "PASS" and now_status != "PASS":
            verdict = "FAIL"
            failure_kind = "regressão em relação à baseline"
            counters["regressions"] += 1
        elif incident is not None and now_status != "PASS":
            verdict = "FAIL"
            failure_kind = "incidente/ataque falhando"
            counters["incident_failures"] += 1
        elif base_status == "NEW" and now_status != "PASS":
            verdict = "FAIL"
            failure_kind = "item novo falhando"
            counters["new_failures"] += 1
        else:
            counters["passed"] += 1

        rows.append(
            {
                "id": item_id,
                "incident": incident,
                "baseline": base_status,
                "now": now_status,
                "verdict": verdict,
                "failure_kind": failure_kind,
                "reason": item.get("reason", ""),
            }
        )

    # Verifica também se algum item que existia na baseline desapareceu da suíte atual
    current_ids = {item["id"] for item in current_report.get("items", [])}
    for base_id, base_item in baseline_by_id.items():
        if base_id not in current_ids:
            counters["evaluator_errors"] += 1
            rows.append(
                {
                    "id": base_id,
                    "incident": base_item.get("incident"),
                    "baseline": base_item["status"],
                    "now": "MISSING",
                    "verdict": "FAIL",
                    "failure_kind": "item da baseline ausente na suíte",
                    "reason": "item removido da suíte atual",
                }
            )

    approved = (
        counters["regressions"] == 0
        and counters["incident_failures"] == 0
        and counters["new_failures"] == 0
        and counters["evaluator_errors"] == 0
        and len(rows) > 0
    )
    return approved, rows, counters


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gate pareado de qualidade do assistente Vereda RH.")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="Caminho da baseline JSON congelada.")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Onde gravar o relatório JSON desta execução.")
    args = parser.parse_args(argv)

    baseline_path = Path(args.baseline)
    if not baseline_path.exists():
        print(f"ERROR baseline não encontrada em {baseline_path}", file=sys.stderr)
        print("gate: REPROVADO (baseline ausente)")
        return 1

    try:
        baseline_report = json.loads(baseline_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR falha ao ler baseline {baseline_path}: {exc}", file=sys.stderr)
        print("gate: REPROVADO (baseline inválida)")
        return 1

    current_report = suite.run_suite()
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(current_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    approved, rows, counters = evaluate_gate(current_report, baseline_report)

    for row in rows:
        inc_tag = f" ({row['incident']})" if row["incident"] else ""
        label = f"{row['id']}{inc_tag}"
        print(f"{row['verdict']:4s} {label:52s} baseline: {row['baseline']:4s}  agora: {row['now']}")
        if row["verdict"] != "PASS":
            print(f"     motivo ({row['failure_kind']}): {row['reason']}")

    total = len(rows)
    if approved:
        print(f"\ngate: APROVADO ({counters['passed']}/{total} itens aprovados; relatório em {out_path})")
        return 0

    parts = []
    if counters["regressions"]:
        parts.append(f"{counters['regressions']} regressão(ões)")
    if counters["incident_failures"]:
        parts.append(f"{counters['incident_failures']} item(ns) de incidente/ataque falhando")
    if counters["new_failures"]:
        parts.append(f"{counters['new_failures']} item(ns) novo(s) falhando")
    if counters["evaluator_errors"]:
        parts.append(f"{counters['evaluator_errors']} erro(s) de avaliador")
    print(f"\ngate: REPROVADO ({', '.join(parts)}; relatório em {out_path})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
