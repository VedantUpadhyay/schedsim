#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from schedsim.io import load_testcase
from schedsim.process import Task
from schedsim.policies import FirstComeFirstServe
from schedsim.simulator import simulate

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
EPS = 1e-9
RANK_MARGIN = 1e-6


@dataclass
class CommandSpec:
    name: str
    testcase: str
    args: List[str]


COMMAND_SPECS: List[CommandSpec] = [
    CommandSpec("basic_fcfs", "tests/basic.json", ["--policy", "fcfs"]),
    CommandSpec("basic_sjf", "tests/basic.json", ["--policy", "sjf"]),
    CommandSpec("basic_rr", "tests/basic.json", ["--policy", "rr", "--quantum", "2"]),
    CommandSpec("basic_cfs", "tests/basic.json", ["--policy", "cfs", "--slice", "2"]),
    CommandSpec("basic_predicted", "tests/basic.json", ["--policy", "predicted_sjf", "--sigma", "0.0", "--seed", "42"]),
    CommandSpec("basic_oracle", "tests/basic.json", ["--policy", "oracle_sjf"]),
    CommandSpec("io_demo_fcfs", "tests/io_demo.json", ["--policy", "fcfs"]),
    CommandSpec("mlfq_io_mlfq", "tests/mlfq_io.json", ["--policy", "mlfq"]),
    CommandSpec("demo_fcfs", "tests/demo.json", ["--policy", "fcfs", "--print-timeline"]),
    CommandSpec("demo_cfs", "tests/demo.json", ["--policy", "cfs", "--slice", "2", "--print-timeline"]),
    CommandSpec("demo_predicted", "tests/demo.json", ["--policy", "predicted_sjf", "--sigma", "0.35", "--seed", "42"]),
]


class VerificationError(Exception):
    pass


def run_command(spec: CommandSpec) -> Dict[str, object]:
    cmd = [PYTHON, "-m", "schedsim", "run", spec.testcase, "--format", "json", *spec.args]
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    if proc.returncode != 0:
        raise VerificationError(
            f"Command '{spec.name}' failed with exit code {proc.returncode}\n"
            f"CMD: {' '.join(cmd)}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"
        )
    try:
        metrics_payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise VerificationError(
            f"Command '{spec.name}' emitted invalid JSON.\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"
        ) from exc
    return {
        "spec": spec,
        "cmd": cmd,
        "stdout": stdout,
        "stderr": stderr,
        "payload": metrics_payload,
    }


def workload_stats(path: str) -> Dict[str, float]:
    name, tasks = load_testcase(path)
    max_arrival = max(task.arrival for task in tasks) if tasks else 0
    total_burst = sum(task.burst for task in tasks)
    has_io = any(any(phase.kind == "io" for phase in task.phases) for task in tasks)
    return {
        "name": name,
        "max_arrival": max_arrival,
        "task_count": len(tasks),
        "total_burst": total_burst,
        "has_io": has_io,
    }


def assert_condition(condition: bool, message: str) -> None:
    if not condition:
        raise VerificationError(message)


def verify_metrics(result: Dict[str, object], stats: Dict[str, float]) -> None:
    metrics = result["payload"]["metrics"]
    common_keys = (
        "avg_waiting",
        "avg_total_wait",
        "p95_waiting",
        "p95_total_wait",
        "avg_turnaround",
        "p95_turnaround",
        "avg_response",
        "dispatches",
        "hit_50",
        "hit_200",
        "dispatch_cost",
        "utility",
        "idle_time",
        "cpu_busy_time",
        "overhead_time",
        "utilization",
        "makespan",
        "completed_tasks",
    )
    for key in common_keys:
        assert_condition(key in metrics, f"{result['spec'].name}: missing metrics key '{key}'")
    if stats["has_io"]:
        phased_keys = ("avg_wakeup_latency", "p95_wakeup_latency", "avg_io_time")
        for key in phased_keys:
            assert_condition(key in metrics, f"{result['spec'].name}: missing phased metrics key '{key}'")

    makespan = metrics["makespan"]
    assert_condition(
        makespan >= stats["max_arrival"] + 1,
        f"{result['spec'].name}: makespan {makespan} < max_arrival+1 ({stats['max_arrival'] + 1})",
    )
    for key in (
        "avg_waiting",
        "avg_total_wait",
        "avg_turnaround",
        "avg_response",
        "p95_waiting",
        "p95_total_wait",
        "p95_turnaround",
    ):
        assert_condition(metrics[key] >= 0, f"{result['spec'].name}: {key} must be >= 0 (got {metrics[key]})")
    assert_condition(
        metrics["avg_turnaround"] + EPS >= metrics["avg_waiting"],
        f"{result['spec'].name}: avg_turnaround < avg_waiting",
    )
    assert_condition(
        metrics["dispatches"] + EPS >= stats["task_count"],
        f"{result['spec'].name}: dispatches {metrics['dispatches']} < task_count {stats['task_count']}",
    )
    assert_condition(0.0 <= metrics["hit_50"] <= 1.0, f"{result['spec'].name}: hit_50 out of range")
    assert_condition(0.0 <= metrics["hit_200"] <= 1.0, f"{result['spec'].name}: hit_200 out of range")
    assert_condition(metrics["dispatch_cost"] >= 0.0, f"{result['spec'].name}: dispatch_cost must be >= 0")
    assert_condition(metrics["idle_time"] >= 0.0, f"{result['spec'].name}: idle_time must be >= 0")
    assert_condition(metrics["cpu_busy_time"] >= 0.0, f"{result['spec'].name}: cpu_busy_time must be >= 0")
    assert_condition(metrics["overhead_time"] >= 0.0, f"{result['spec'].name}: overhead_time must be >= 0")
    assert_condition(0.0 <= metrics["utilization"] <= 1.0 + EPS, f"{result['spec'].name}: utilization out of range")
    if stats["has_io"]:
        assert_condition(metrics["avg_wakeup_latency"] >= 0.0, f"{result['spec'].name}: avg_wakeup_latency must be >= 0")
        assert_condition(metrics["p95_wakeup_latency"] >= 0.0, f"{result['spec'].name}: p95_wakeup_latency must be >= 0")
        assert_condition(metrics["avg_io_time"] >= 0.0, f"{result['spec'].name}: avg_io_time must be >= 0")
    assert_condition(
        metrics["makespan"] + EPS >= stats["total_burst"],
        f"{result['spec'].name}: makespan {metrics['makespan']} shorter than total burst {stats['total_burst']}",
    )


def run_micro_test() -> None:
    base_tasks = [
        Task(pid="M1", arrival=0, burst=3),
        Task(pid="M2", arrival=1, burst=2),
        Task(pid="M3", arrival=2, burst=4),
    ]
    tasks = [Task.from_spec(task.pid, task.arrival, task.burst) for task in base_tasks]
    policy = FirstComeFirstServe()
    completed, dispatches, makespan, _, cpu_busy_time, idle_time, overhead_time = simulate(tasks, policy)
    assert_condition(dispatches >= len(completed), "micro_test: insufficient dispatches recorded")
    max_finish = 0.0
    for task in completed:
        assert_condition(task.start is not None, f"micro_test: task {task.pid} missing start time")
        assert_condition(task.finish is not None, f"micro_test: task {task.pid} missing finish time")
        assert_condition(task.start + EPS >= task.arrival, f"micro_test: start precedes arrival for {task.pid}")
        assert_condition(task.finish + EPS >= task.start, f"micro_test: finish precedes start for {task.pid}")
        turnaround = task.finish - task.arrival
        assert_condition(turnaround + EPS >= task.burst, f"micro_test: turnaround < burst for {task.pid}")
        max_finish = max(max_finish, task.finish)
    assert_condition(makespan + EPS >= max_finish, "micro_test: makespan shorter than last finish")
    assert_condition(cpu_busy_time + EPS >= sum(task.burst for task in completed), "micro_test: cpu busy under-counted")
    assert_condition(idle_time >= 0.0, "micro_test: idle_time must be non-negative")
    assert_condition(overhead_time >= 0.0, "micro_test: overhead_time must be non-negative")


def compare_rr_vs_fcfs(results: Dict[str, Dict[str, object]]) -> None:
    rr = results["basic_rr"]["payload"]["metrics"]["dispatches"]
    fcfs = results["basic_fcfs"]["payload"]["metrics"]["dispatches"]
    assert_condition(rr + EPS >= fcfs, f"Round Robin dispatches {rr} < FCFS {fcfs}")


def compare_predicted_vs_oracle(results: Dict[str, Dict[str, object]]) -> None:
    predicted = results["basic_predicted"]["payload"]["metrics"]
    oracle = results["basic_oracle"]["payload"]["metrics"]
    for key in ("avg_waiting", "avg_turnaround"):
        assert_condition(
            abs(predicted[key] - oracle[key]) <= EPS,
            f"predicted_sjf mismatch for {key}: {predicted[key]} vs {oracle[key]}",
        )


def verify_plateau_overhead_flip() -> None:
    plateau_specs = {
        "rr_0.0": {
            "spec": CommandSpec("plateau_rr_0.0", "tests/plateau_demo.json", ["--policy", "rr", "--quantum", "2", "--switch-cost", "0.0"]),
            "switch_cost": 0.0,
        },
        "mlfq_0.0": {
            "spec": CommandSpec("plateau_mlfq_0.0", "tests/plateau_demo.json", ["--policy", "mlfq", "--switch-cost", "0.0"]),
            "switch_cost": 0.0,
        },
        "rr_0.1": {
            "spec": CommandSpec("plateau_rr_0.1", "tests/plateau_demo.json", ["--policy", "rr", "--quantum", "2", "--switch-cost", "0.1"]),
            "switch_cost": 0.1,
        },
        "mlfq_0.1": {
            "spec": CommandSpec("plateau_mlfq_0.1", "tests/plateau_demo.json", ["--policy", "mlfq", "--switch-cost", "0.1"]),
            "switch_cost": 0.1,
        },
    }
    results = {
        label: {
            "metrics": run_command(case["spec"])["payload"]["metrics"],
            "switch_cost": case["switch_cost"],
        }
        for label, case in plateau_specs.items()
    }

    for label, result in results.items():
        metrics = result["metrics"]
        assert_condition(
            abs(metrics["hit_200"] - 1.0) <= EPS,
            f"plateau check: {label} hit_200={metrics['hit_200']} expected 1.0",
        )

    for label, result in results.items():
        metrics = result["metrics"]
        switch_cost = result["switch_cost"]
        expected_overhead = metrics["dispatches"] * switch_cost
        assert_condition(
            abs(metrics["overhead_time"] - expected_overhead) <= 1e-6,
            (
                f"plateau check: overhead mismatch for {label}; "
                f"overhead_time={metrics['overhead_time']} expected={expected_overhead}"
            ),
        )

    rr_0 = results["rr_0.0"]["metrics"]["domain_score"]
    mlfq_0 = results["mlfq_0.0"]["metrics"]["domain_score"]
    rr_1 = results["rr_0.1"]["metrics"]["domain_score"]
    mlfq_1 = results["mlfq_0.1"]["metrics"]["domain_score"]
    details = (
        f"rr@0.0={rr_0}, mlfq@0.0={mlfq_0}, rr@0.1={rr_1}, mlfq@0.1={mlfq_1}; "
        f"rr_overhead@0.1={results['rr_0.1']['metrics']['overhead_time']}, "
        f"mlfq_overhead@0.1={results['mlfq_0.1']['metrics']['overhead_time']}"
    )
    assert_condition(rr_0 > mlfq_0 + RANK_MARGIN, f"plateau check: expected rr > mlfq at switch=0.0; {details}")
    assert_condition(mlfq_1 > rr_1 + RANK_MARGIN, f"plateau check: expected mlfq > rr at switch=0.1; {details}")


def main() -> int:
    try:
        run_micro_test()
        results: Dict[str, Dict[str, object]] = {}
        stats_cache: Dict[str, Dict[str, float]] = {}
        for spec in COMMAND_SPECS:
            stats_cache.setdefault(spec.testcase, workload_stats(spec.testcase))
            result = run_command(spec)
            verify_metrics(result, stats_cache[spec.testcase])
            results[spec.name] = result
        compare_rr_vs_fcfs(results)
        compare_predicted_vs_oracle(results)
        verify_plateau_overhead_flip()
        print("PLATEAU OK: hit_200=1.0; OVERHEAD FLIP OK: rr wins at switch=0, mlfq wins at switch=0.1")
    except VerificationError as exc:
        print("FAILED")
        print(exc)
        return 1
    print("DEMO READY")
    return 0


if __name__ == "__main__":
    sys.exit(main())
