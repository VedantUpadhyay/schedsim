#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
from typing import Dict, List, Sequence, Tuple

POLICIES: List[Tuple[str, List[str]]] = [
    ("fcfs", []),
    ("rr", ["--quantum", "50"]),
    ("cfs", ["--slice", "50"]),
    ("sjf", []),
    ("predicted_sjf", ["--sigma", "0.35", "--seed", "42"]),
    ("oracle_sjf", []),
    ("mlfq", ["--boost", "20"]),
]

COLUMNS = [
    ("policy", "policy"),
    ("utility", "utility"),
    ("hit_200", "hit_200"),
    ("utilization", "utilization"),
    ("avg_wakeup_latency", "avg_wakeup_latency"),
    ("dispatches", "dispatches"),
    ("makespan", "makespan"),
]


def _run_policy(testcase: str, policy: str, extra_args: Sequence[str]) -> Dict[str, float]:
    cmd = [
        "python3",
        "-m",
        "schedsim",
        "run",
        testcase,
        "--policy",
        policy,
        "--format",
        "json",
        *extra_args,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from command: {' '.join(cmd)}\nOutput:\n{proc.stdout}") from exc
    return payload["metrics"]


def _format_value(key: str, value: object) -> str:
    if key == "policy":
        return str(value)
    if key == "dispatches":
        return str(int(round(float(value))))
    return f"{float(value):.3f}"


def _render_table(rows: List[Dict[str, object]]) -> str:
    widths: Dict[str, int] = {}
    for key, title in COLUMNS:
        max_cell = max(len(_format_value(key, row[key])) for row in rows) if rows else 0
        widths[key] = max(len(title), max_cell)

    def line(row: Dict[str, object] | None = None) -> str:
        cells: List[str] = []
        for key, title in COLUMNS:
            text = title if row is None else _format_value(key, row[key])
            cells.append(text.ljust(widths[key]))
        return " | ".join(cells)

    sep = "-+-".join("-" * widths[key] for key, _ in COLUMNS)
    output = [line(None), sep]
    output.extend(line(row) for row in rows)
    return "\n".join(output)


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare schedsim policies on one workload")
    parser.add_argument("testcase", help="Path to testcase JSON")
    args = parser.parse_args()

    rows: List[Dict[str, object]] = []
    for policy, extra in POLICIES:
        metrics = _run_policy(args.testcase, policy, extra)
        rows.append(
            {
                "policy": policy,
                "utility": metrics["utility"],
                "hit_200": metrics["hit_200"],
                "utilization": metrics["utilization"],
                "avg_wakeup_latency": metrics["avg_wakeup_latency"],
                "dispatches": metrics["dispatches"],
                "makespan": metrics["makespan"],
            }
        )

    print(_render_table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
