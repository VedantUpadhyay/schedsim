from __future__ import annotations

from typing import Dict, Iterable, List, Mapping
import math

from .process import Task

MetricsDict = Dict[str, float]
SWITCH_COST = 0.0
LAMBDA = 0.001
DEFAULT_HIT_THRESHOLDS = (50, 200)
DEFAULT_UTILITY_THRESHOLD = 200
DOMAIN_INTERACTIVE_ALPHA = 0.7
DOMAIN_WAKEUP_TAU = 50.0
DEFAULT_DOMAIN_WEIGHTS = {
    "interactive": 0.5,
    "batch": 0.3,
    "overhead": 0.2,
}


def _nearest_rank(values: List[float], percentile: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    # Nearest-rank uses 1-based ranks and ceil(p/100 * n)
    rank = max(1, math.ceil(percentile / 100.0 * n))
    return sorted_vals[min(rank - 1, n - 1)]


def _resolve_thresholds(hit_thresholds: Iterable[int] | None) -> List[int]:
    thresholds = list(DEFAULT_HIT_THRESHOLDS if hit_thresholds is None else hit_thresholds)
    if not thresholds:
        raise ValueError("hit_thresholds must not be empty")
    normalized = sorted({int(threshold) for threshold in thresholds})
    if any(threshold <= 0 for threshold in normalized):
        raise ValueError("hit thresholds must be > 0")
    return normalized


def _utility_threshold(thresholds: List[int]) -> int:
    if DEFAULT_UTILITY_THRESHOLD in thresholds:
        return DEFAULT_UTILITY_THRESHOLD
    return thresholds[-1]


def _normalize_domain_weights(domain_weights: Mapping[str, float] | None) -> Dict[str, float]:
    raw = dict(DEFAULT_DOMAIN_WEIGHTS if domain_weights is None else domain_weights)
    required = ("interactive", "batch", "overhead")
    if any(key not in raw for key in required):
        missing = [key for key in required if key not in raw]
        raise ValueError(f"domain weights missing keys: {', '.join(missing)}")
    normalized = {key: max(0.0, float(raw[key])) for key in required}
    total = sum(normalized.values())
    if total <= 0.0:
        raise ValueError("domain weights must sum to > 0")
    return {key: value / total for key, value in normalized.items()}


def _domain_kind(task: Task) -> str:
    raw = (task.task_class or "batch").strip().lower()
    if raw in {"interactive", "io", "batch"}:
        return raw
    return "batch"


def compute_metrics(
    tasks: List[Task],
    context_switches: int,
    makespan: float,
    *,
    cpu_busy_time: float | None = None,
    idle_time: float | None = None,
    overhead_time: float | None = None,
    lambda_penalty: float = LAMBDA,
    hit_thresholds: Iterable[int] | None = None,
    domain_weights: Mapping[str, float] | None = None,
    interactive_alpha: float = DOMAIN_INTERACTIVE_ALPHA,
    interactive_tau: float = DOMAIN_WAKEUP_TAU,
) -> MetricsDict:
    if interactive_alpha < 0.0 or interactive_alpha > 1.0:
        raise ValueError("interactive_alpha must be in [0, 1]")
    if interactive_tau <= 0.0:
        raise ValueError("interactive_tau must be > 0")
    thresholds = _resolve_thresholds(hit_thresholds)
    utility_threshold = _utility_threshold(thresholds)
    resolved_domain_weights = _normalize_domain_weights(domain_weights)
    resolved_cpu_busy = sum(task.burst for task in tasks) if cpu_busy_time is None else cpu_busy_time
    resolved_idle = max(0.0, makespan - resolved_cpu_busy) if idle_time is None else max(0.0, idle_time)
    resolved_overhead = max(0.0, overhead_time if overhead_time is not None else 0.0)
    total_window = resolved_cpu_busy + resolved_idle + resolved_overhead
    utilization = (resolved_cpu_busy / total_window) if total_window > 0 else 0.0
    wakeup_samples = [lat for task in tasks for lat in task.wakeup_latencies]
    avg_wakeup_latency = (sum(wakeup_samples) / len(wakeup_samples)) if wakeup_samples else 0.0
    p95_wakeup_latency = _nearest_rank(wakeup_samples, 95)
    avg_io_time = (sum(task.total_io_time for task in tasks) / len(tasks)) if tasks else 0.0

    if not tasks:
        # Empty workload is treated as trivially successful: all SLO hits pass and utility is maximal.
        metrics: MetricsDict = {
            "completed_tasks": 0,
            "avg_wait": 0.0,
            "avg_total_wait": 0.0,
            "avg_turn": 0.0,
            "p95_wait": 0.0,
            "p95_total_wait": 0.0,
            "p95_turn": 0.0,
            "avg_response": 0.0,
            "dispatches": context_switches,
            "dispatch_cost": resolved_overhead,
            "utility": 1.0,
            "idle_time": resolved_idle,
            "cpu_busy_time": resolved_cpu_busy,
            "overhead_time": resolved_overhead,
            "utilization": utilization,
            "avg_wakeup_latency": avg_wakeup_latency,
            "p95_wakeup_latency": p95_wakeup_latency,
            "avg_io_time": avg_io_time,
            "makespan": makespan,
            "domain_score": 1.0,
            "domain_interactive_score": 1.0,
            "domain_batch_score": 1.0,
            "domain_overhead_score": 1.0,
            "domain_weight_interactive": resolved_domain_weights["interactive"],
            "domain_weight_batch": resolved_domain_weights["batch"],
            "domain_weight_overhead": resolved_domain_weights["overhead"],
            "domain_interactive_alpha": interactive_alpha,
            "domain_interactive_tau": interactive_tau,
        }
        for threshold in thresholds:
            metrics[f"hit_{threshold}"] = 1.0
        return metrics

    waits: List[float] = []
    total_waits: List[float] = []
    turns: List[float] = []
    responses: List[float] = []
    interactive_waits: List[float] = []
    interactive_wakeup_latencies: List[float] = []
    batch_turns: List[float] = []

    for task in tasks:
        start = task.start if task.start is not None else task.arrival
        finish = task.finish if task.finish is not None else start
        wait = start - task.arrival
        total_wait = task.waiting_time
        turnaround = finish - task.arrival
        response = start - task.arrival
        waits.append(wait)
        total_waits.append(total_wait)
        turns.append(turnaround)
        responses.append(response)
        kind = _domain_kind(task)
        if kind in {"interactive", "io"}:
            interactive_waits.append(wait)
            interactive_wakeup_latencies.extend(task.wakeup_latencies)
        if kind == "batch":
            batch_turns.append(turnaround)

    n = len(tasks)
    hit_values = {f"hit_{threshold}": sum(1 for wait in waits if wait <= threshold) / n for threshold in thresholds}
    dispatch_cost = resolved_overhead
    utility_hit = hit_values[f"hit_{utility_threshold}"]
    interactive_hit_200 = (
        sum(1 for wait in interactive_waits if wait <= 200) / len(interactive_waits)
        if interactive_waits
        else 1.0
    )
    avg_wakeup_latency_interactive = (
        sum(interactive_wakeup_latencies) / len(interactive_wakeup_latencies)
        if interactive_wakeup_latencies
        else 0.0
    )
    interactive_wakeup_score = 1.0 / (1.0 + (avg_wakeup_latency_interactive / interactive_tau))
    interactive_score = (
        interactive_alpha * interactive_hit_200 + (1.0 - interactive_alpha) * interactive_wakeup_score
    )
    batch_turn_avg = (sum(batch_turns) / len(batch_turns)) if batch_turns else (sum(turns) / n)
    batch_score = 1.0 / (1.0 + batch_turn_avg)
    overhead_score = 1.0 / (1.0 + dispatch_cost)
    domain_score = (
        resolved_domain_weights["interactive"] * interactive_score
        + resolved_domain_weights["batch"] * batch_score
        + resolved_domain_weights["overhead"] * overhead_score
    )
    metrics: MetricsDict = {
        "completed_tasks": n,
        "avg_wait": sum(waits) / n,
        "avg_total_wait": sum(total_waits) / n,
        "avg_turn": sum(turns) / n,
        "p95_wait": _nearest_rank(waits, 95),
        "p95_total_wait": _nearest_rank(total_waits, 95),
        "p95_turn": _nearest_rank(turns, 95),
        "avg_response": sum(responses) / n,
        "dispatches": context_switches,
        "dispatch_cost": dispatch_cost,
        "utility": utility_hit - lambda_penalty * dispatch_cost,
        "idle_time": resolved_idle,
        "cpu_busy_time": resolved_cpu_busy,
        "overhead_time": resolved_overhead,
        "utilization": utilization,
        "avg_wakeup_latency": avg_wakeup_latency,
        "p95_wakeup_latency": p95_wakeup_latency,
        "avg_io_time": avg_io_time,
        "makespan": makespan,
        "domain_score": domain_score,
        "domain_interactive_score": interactive_score,
        "domain_batch_score": batch_score,
        "domain_overhead_score": overhead_score,
        "domain_weight_interactive": resolved_domain_weights["interactive"],
        "domain_weight_batch": resolved_domain_weights["batch"],
        "domain_weight_overhead": resolved_domain_weights["overhead"],
        "domain_interactive_alpha": interactive_alpha,
        "domain_interactive_tau": interactive_tau,
    }
    metrics.update(hit_values)
    return metrics


_METRIC_LABELS = [
    ("avg_wait", "Avg Wait"),
    ("avg_total_wait", "Avg Tot Wait"),
    ("avg_turn", "Avg Turn"),
    ("p95_wait", "P95 Wait"),
    ("p95_total_wait", "P95 Tot Wait"),
    ("p95_turn", "P95 Turn"),
    ("avg_response", "Avg Resp"),
    ("dispatches", "Dispatches"),
    ("hit_50", "Hit <=50"),
    ("hit_200", "Hit <=200"),
    ("dispatch_cost", "Disp Cost"),
    ("utility", "Utility"),
    ("domain_score", "Domain Score"),
    ("idle_time", "Idle Time"),
    ("cpu_busy_time", "CPU Busy"),
    ("overhead_time", "Overhead"),
    ("utilization", "Util"),
    ("avg_wakeup_latency", "Wake Lat"),
    ("p95_wakeup_latency", "P95 Wake"),
    ("avg_io_time", "Avg IO"),
    ("makespan", "Makespan"),
]


def format_metrics(metrics: MetricsDict) -> str:
    """Return a human-friendly multiline string for a metrics dict."""
    lines = []
    for key, label in _METRIC_LABELS:
        value = metrics.get(key, 0.0)
        if key in {"dispatches"}:
            display = f"{int(round(value))}"
        else:
            display = f"{value:.2f}"
        lines.append(f"{label:>12}: {display:>10}")
    lines.append(f"{'Tasks':>12}: {int(round(metrics.get('completed_tasks', 0))):>10}")
    return "\n".join(lines)
