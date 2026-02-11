#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
TESTCASE = "tests/plateau_demo.json"

RUNS: List[Tuple[str, float, List[str]]] = [
    ("rr", 0.0, ["--policy", "rr", "--quantum", "2", "--switch-cost", "0.0"]),
    ("mlfq", 0.0, ["--policy", "mlfq", "--switch-cost", "0.0"]),
    ("rr", 0.1, ["--policy", "rr", "--quantum", "2", "--switch-cost", "0.1"]),
    ("mlfq", 0.1, ["--policy", "mlfq", "--switch-cost", "0.1"]),
]

COLUMNS = [
    ("policy", "policy"),
    ("switch_cost", "switch_cost"),
    ("dispatches", "dispatches"),
    ("overhead_time", "overhead_time"),
    ("hit_200", "hit_200"),
    ("avg_wakeup_latency", "avg_wakeup_latency"),
    ("domain_score", "domain_score"),
]


def _run(extra_args: Sequence[str]) -> Dict[str, float]:
    cmd = [sys.executable, "-m", "schedsim", "run", TESTCASE, "--format", "json", *extra_args]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from command: {' '.join(cmd)}\n{proc.stdout}") from exc
    return payload["metrics"]


def _fmt(key: str, value: object) -> str:
    if key == "policy":
        return str(value)
    if key == "dispatches":
        return str(int(round(float(value))))
    return f"{float(value):.3f}"


def _table(rows: List[Dict[str, object]]) -> str:
    widths: Dict[str, int] = {}
    for key, title in COLUMNS:
        max_cell = max(len(_fmt(key, row[key])) for row in rows)
        widths[key] = max(len(title), max_cell)

    def render(row: Dict[str, object] | None = None) -> str:
        cells = []
        for key, title in COLUMNS:
            text = title if row is None else _fmt(key, row[key])
            cells.append(text.ljust(widths[key]))
        return " | ".join(cells)

    sep = "-+-".join("-" * widths[key] for key, _ in COLUMNS)
    out = [render(None), sep]
    out.extend(render(row) for row in rows)
    return "\n".join(out)


def _rank_line(rows: List[Dict[str, object]], switch_cost: float) -> str:
    subset = [row for row in rows if abs(float(row["switch_cost"]) - switch_cost) < 1e-9]
    winner = max(subset, key=lambda row: float(row["domain_score"]))
    return f"RANK switch={switch_cost:.1f}: {winner['policy']} (domain_score={float(winner['domain_score']):.3f})"


def main() -> int:
    rows: List[Dict[str, object]] = []
    for policy, switch_cost, args in RUNS:
        metrics = _run(args)
        rows.append(
            {
                "policy": policy,
                "switch_cost": switch_cost,
                "dispatches": metrics["dispatches"],
                "overhead_time": metrics["overhead_time"],
                "hit_200": metrics["hit_200"],
                "avg_wakeup_latency": metrics["avg_wakeup_latency"],
                "domain_score": metrics["domain_score"],
            }
        )

    print(_table(rows))
    print(_rank_line(rows, 0.0))
    print(_rank_line(rows, 0.1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
