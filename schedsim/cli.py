from __future__ import annotations

import argparse
import json
from typing import Dict, List

from .io import TestcaseError, load_testcase
from .process import Workload
from .simulator import Simulator
from .metrics import format_metrics

POLICY_CHOICES = {
    "fcfs": "fcfs",
    "rr": "rr",
    "sjf": "sjf",
    "predicted_sjf": "predicted_sjf",
    "cfs": "cfs_lite",
    "oracle_sjf": "oracle_sjf",
    "mlfq": "mlfq",
}

DOMAIN_PROFILES = {
    "balanced": {"interactive": 0.5, "batch": 0.3, "overhead": 0.2},
    "interactive": {"interactive": 0.7, "batch": 0.15, "overhead": 0.15},
    "throughput": {"interactive": 0.25, "batch": 0.6, "overhead": 0.15},
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="schedsim", description="CPU scheduling simulator")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run a workload JSON with a scheduling policy")
    run_parser.add_argument("testcase", help="Path to workload JSON file")
    run_parser.add_argument(
        "--policy",
        choices=sorted(POLICY_CHOICES.keys()),
        default="fcfs",
        help="Scheduling policy to use",
    )
    run_parser.add_argument("--quantum", type=float, help="RR time quantum")
    run_parser.add_argument("--slice", type=float, help="CFS slice length")
    run_parser.add_argument("--sigma", type=float, default=0.25, help="Noise sigma for predicted SJF")
    run_parser.add_argument("--seed", type=int, help="Random seed for stochastic policies")
    run_parser.add_argument("--boost", type=float, help="MLFQ priority boost interval")
    run_parser.add_argument(
        "--lambda",
        dest="lambda_penalty",
        type=float,
        default=0.001,
        help="Penalty weight in utility = hit_target - lambda * dispatch_cost",
    )
    run_parser.add_argument(
        "--hit-thresholds",
        default="50,200",
        help="Comma-separated response-wait thresholds for hit metrics (e.g. 50,200)",
    )
    run_parser.add_argument(
        "--domain-profile",
        choices=sorted(DOMAIN_PROFILES.keys()),
        default="balanced",
        help="Domain scoring preset weights for interactive/batch/overhead",
    )
    run_parser.add_argument(
        "--interactive-alpha",
        type=float,
        default=0.7,
        help="Weight of hit_200_interactive in domain interactive score",
    )
    run_parser.add_argument(
        "--interactive-tau",
        type=float,
        default=50.0,
        help="Scaling factor for wakeup latency term in domain interactive score",
    )
    run_parser.add_argument("--switch-cost", type=float, default=0.0, help="Dispatch overhead per context switch")
    run_parser.add_argument("--format", choices=["text", "json"], default="text", help="Output format for metrics")
    run_parser.add_argument("--timeline", action="store_true", help="Print per-task start/finish")
    run_parser.add_argument(
        "--print-timeline",
        action="store_true",
        help="Print event timeline with time, running pid, and ready pids",
    )
    return parser


def _policy_kwargs(policy_key: str, args: argparse.Namespace) -> Dict:
    if policy_key == "rr":
        return {"quantum": args.quantum if args.quantum is not None else 4.0}
    if policy_key == "cfs_lite":
        return {"slice_ms": args.slice if args.slice is not None else 3.0}
    if policy_key == "predicted_sjf":
        return {"sigma": args.sigma, "seed": args.seed}
    if policy_key == "mlfq":
        return {"boost_interval": args.boost if args.boost is not None else 20.0}
    return {}


def _print_task_summary(tasks: List) -> None:
    print("\nPer-task timeline:")
    for task in sorted(tasks, key=lambda t: (t.start if t.start is not None else t.arrival)):
        start = task.start if task.start is not None else -1
        finish = task.finish if task.finish is not None else -1
        print(f"  {task.pid}: start={start:.2f} finish={finish:.2f} burst={task.burst}")


def _print_event_timeline(timeline: List[Dict[str, object]]) -> None:
    if not timeline:
        return
    print("\nEvent timeline:")
    prev = None
    for entry in timeline:
        key = (entry["time"], entry["running"], tuple(entry["ready"]))
        if key == prev:
            continue
        prev = key
        time = entry["time"]
        running = entry["running"] or "-"
        ready = entry["ready"]
        ready_str = ",".join(ready) if ready else "-"
        print(f"  t={time:>6.2f} | running={running:<4} | ready=[{ready_str}]")


def _normalize_metrics(metrics: Dict[str, float]) -> Dict[str, float]:
    normalized = {
        "avg_waiting": metrics["avg_wait"],
        "avg_total_wait": metrics["avg_total_wait"],
        "p95_waiting": metrics["p95_wait"],
        "p95_total_wait": metrics["p95_total_wait"],
        "avg_turnaround": metrics["avg_turn"],
        "p95_turnaround": metrics["p95_turn"],
        "avg_response": metrics["avg_response"],
        "dispatches": metrics["dispatches"],
    }
    for key in ("hit_50", "hit_200"):
        if key in metrics:
            normalized[key] = metrics[key]
    for key in sorted(k for k in metrics if k.startswith("hit_") and k not in {"hit_50", "hit_200"}):
        normalized[key] = metrics[key]
    for key in sorted(k for k in metrics if k.startswith("domain_")):
        normalized[key] = metrics[key]
    normalized.update(
        {
        "dispatch_cost": metrics["dispatch_cost"],
        "utility": metrics["utility"],
        "idle_time": metrics["idle_time"],
        "cpu_busy_time": metrics["cpu_busy_time"],
        "overhead_time": metrics["overhead_time"],
        "utilization": metrics["utilization"],
        "avg_wakeup_latency": metrics["avg_wakeup_latency"],
        "p95_wakeup_latency": metrics["p95_wakeup_latency"],
        "avg_io_time": metrics["avg_io_time"],
        "makespan": metrics["makespan"],
        "completed_tasks": metrics["completed_tasks"],
        }
    )
    return normalized


def _parse_hit_thresholds(raw: str) -> List[int]:
    values = [part.strip() for part in raw.split(",")]
    if not values or any(part == "" for part in values):
        raise ValueError("hit thresholds must be a comma-separated list of positive integers")
    try:
        parsed = sorted({int(part) for part in values})
    except ValueError as exc:
        raise ValueError("hit thresholds must be integers") from exc
    if any(value <= 0 for value in parsed):
        raise ValueError("hit thresholds must be > 0")
    return parsed


def handle_run(args: argparse.Namespace) -> int:
    try:
        workload_name, tasks = load_testcase(args.testcase)
    except TestcaseError as exc:
        print(f"error: {exc}")
        return 2

    workload = Workload(name=workload_name, tasks=tasks)
    simulator = Simulator(workload)
    if args.switch_cost < 0:
        print("error: --switch-cost must be >= 0")
        return 2
    if args.lambda_penalty < 0:
        print("error: --lambda must be >= 0")
        return 2
    if args.interactive_alpha < 0.0 or args.interactive_alpha > 1.0:
        print("error: --interactive-alpha must be in [0,1]")
        return 2
    if args.interactive_tau <= 0.0:
        print("error: --interactive-tau must be > 0")
        return 2
    try:
        hit_thresholds = _parse_hit_thresholds(args.hit_thresholds)
    except ValueError as exc:
        print(f"error: --hit-thresholds {exc}")
        return 2

    policy_key = POLICY_CHOICES[args.policy]
    kwargs = _policy_kwargs(policy_key, args)

    metrics, completed, timeline = simulator.run(
        policy_key,
        switch_cost=args.switch_cost,
        lambda_penalty=args.lambda_penalty,
        hit_thresholds=tuple(hit_thresholds),
        domain_weights=DOMAIN_PROFILES[args.domain_profile],
        interactive_alpha=args.interactive_alpha,
        interactive_tau=args.interactive_tau,
        **kwargs,
    )
    norm_metrics = _normalize_metrics(metrics)

    if args.format == "json":
        payload = {
            "workload": workload.name,
            "policy": policy_key,
            "domain_profile": args.domain_profile,
            "metrics": norm_metrics,
        }
        print(json.dumps(payload))
        return 0

    print(f"Workload: {workload.name}")
    print(f"Policy: {args.policy} ({policy_key})")
    print(format_metrics(metrics))

    if args.timeline:
        _print_task_summary(completed)
    if args.print_timeline:
        _print_event_timeline(timeline)
    return 0


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        return handle_run(args)
    parser.error("unknown command")
    return 2
