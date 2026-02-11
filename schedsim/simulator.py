from __future__ import annotations

import heapq
import itertools
from typing import Dict, List, Mapping, Tuple, Type

from .process import Task, Workload
from .policies import POLICIES, Policy
from .metrics import compute_metrics, MetricsDict

EPS = 1e-9


def simulate(
    tasks: List[Task], policy: Policy, switch_cost: float = 0.0
) -> Tuple[List[Task], int, float, List[Dict[str, object]], float, float, float]:
    """Discrete-event CPU scheduling simulation."""
    if not tasks:
        return [], 0, 0.0, [], 0.0, 0.0, 0.0

    pending = sorted(tasks, key=lambda task: task.arrival)
    total = len(pending)
    expected_cpu_time = sum(task.burst for task in pending)
    completed: List[Task] = []
    future_idx = 0
    t = float(pending[0].arrival)
    start_time = t
    running: Task | None = None
    slice_budget = 0.0
    dispatches = 0
    cpu_busy_time = 0.0
    idle_time = 0.0
    overhead_time = 0.0
    timeline: List[Dict[str, object]] = []
    wakeups: List[Tuple[float, int, Task]] = []
    blocked: Dict[str, float] = {}
    wake_order = itertools.count()

    def schedule_wakeup(task: Task, now: float) -> None:
        wake_time = task.schedule_io(now)
        blocked[task.pid] = wake_time
        heapq.heappush(wakeups, (wake_time, next(wake_order), task))

    def _activate_task(task: Task, ready_time: float, queue_time: float, *, from_wakeup: bool = False) -> None:
        if task.is_complete:
            task.mark_complete(ready_time)
            completed.append(task)
            return
        if task.current_phase_kind == "cpu":
            task.mark_ready(ready_time)
            if from_wakeup:
                task.mark_wakeup_ready(ready_time)
            policy.on_arrival(task, queue_time)
            return
        if task.current_phase_kind == "io":
            schedule_wakeup(task, ready_time)
            return
        raise RuntimeError(f"task {task.pid} has invalid phase state")

    def release_arrivals(current_time: float) -> None:
        nonlocal future_idx
        while future_idx < total and pending[future_idx].arrival <= current_time + EPS:
            task = pending[future_idx]
            _activate_task(task, float(task.arrival), current_time)
            future_idx += 1

    def release_wakeups(current_time: float) -> None:
        while wakeups and wakeups[0][0] <= current_time + EPS:
            wake_time, _, task = heapq.heappop(wakeups)
            if blocked.get(task.pid) is None:
                continue
            if abs(blocked[task.pid] - wake_time) > EPS:
                continue
            del blocked[task.pid]
            if task.current_phase_kind != "io":
                continue
            task.complete_io_phase()
            _activate_task(task, wake_time, current_time, from_wakeup=True)

    release_arrivals(t)
    release_wakeups(t)

    def snapshot() -> None:
        ready = policy.ready_state()
        timeline.append(
            {
                "time": t,
                "running": running.pid if running else None,
                "ready": list(ready),
                "blocked": sorted(blocked.keys()),
            }
        )

    snapshot()

    while len(completed) < total:
        if running is None:
            if policy.has_ready():
                running = policy.pick_next(t, getattr(policy, "ready", None), running)
                dispatches += 1
                if switch_cost > EPS:
                    # Dispatch overhead is modeled as atomic scheduler time.
                    t += switch_cost
                    overhead_time += switch_cost
                running.mark_dispatch(t)
                slice_budget = max(EPS, policy.time_slice(t, running))
                snapshot()
            else:
                next_arrival = float(pending[future_idx].arrival) if future_idx < total else float("inf")
                next_wakeup = wakeups[0][0] if wakeups else float("inf")
                next_event = min(next_arrival, next_wakeup)
                if next_event < float("inf"):
                    idle_time += max(0.0, next_event - t)
                    t = next_event
                    release_arrivals(t)
                    release_wakeups(t)
                    snapshot()
                    continue
                break

        if running.current_phase_kind != "cpu":
            raise RuntimeError(f"task {running.pid} dispatched while not cpu-runnable")

        run_amount = min(slice_budget, running.phase_remaining, running.remaining)
        t += run_amount
        cpu_busy_time += run_amount
        running.consume_cpu(run_amount)
        policy.on_run_completed(running, run_amount)
        slice_budget -= run_amount
        release_arrivals(t)
        release_wakeups(t)
        snapshot()

        while running is not None and running.current_phase_kind == "cpu" and running.phase_remaining <= EPS:
            running.advance_phase()

        if running is None:
            continue

        if running.is_complete or running.remaining <= EPS:
            running.mark_complete(t)
            policy.on_task_done(running, t)
            completed.append(running)
            running = None
            slice_budget = 0.0
        elif running.current_phase_kind == "io":
            policy.on_blocked(running, t)
            schedule_wakeup(running, t)
            running = None
            slice_budget = 0.0
        elif slice_budget <= EPS:
            running.mark_ready(t)
            policy.on_preempted(running, t)
            running = None
            slice_budget = 0.0

    makespan = (max((task.finish or t) for task in completed) - start_time) if completed else 0.0
    if abs(cpu_busy_time - expected_cpu_time) > 1e-6:
        raise RuntimeError(
            f"cpu accounting mismatch: ran {cpu_busy_time:.6f} expected {expected_cpu_time:.6f}"
        )
    return completed, dispatches, makespan, timeline, cpu_busy_time, idle_time, overhead_time


class Simulator:
    def __init__(self, workload: Workload) -> None:
        self.workload = workload

    def available_policies(self) -> Dict[str, Type[Policy]]:
        return dict(POLICIES)

    def run(
        self,
        policy_name: str,
        *,
        switch_cost: float = 0.0,
        lambda_penalty: float = 0.001,
        hit_thresholds: Tuple[int, ...] = (50, 200),
        domain_weights: Mapping[str, float] | None = None,
        interactive_alpha: float = 0.7,
        interactive_tau: float = 50.0,
        **policy_kwargs: float,
    ) -> Tuple[MetricsDict, List[Task], List[Dict[str, object]]]:
        if policy_name not in POLICIES:
            raise ValueError(f"Unknown policy '{policy_name}'. Choices: {', '.join(POLICIES)}")
        policy = POLICIES[policy_name](**policy_kwargs)
        tasks = self.workload.fresh_tasks()
        completed, dispatches, makespan, timeline, cpu_busy_time, idle_time, overhead_time = simulate(
            tasks, policy, switch_cost=switch_cost
        )
        metrics = compute_metrics(
            completed,
            dispatches,
            makespan,
            cpu_busy_time=cpu_busy_time,
            idle_time=idle_time,
            overhead_time=overhead_time,
            lambda_penalty=lambda_penalty,
            hit_thresholds=hit_thresholds,
            domain_weights=domain_weights,
            interactive_alpha=interactive_alpha,
            interactive_tau=interactive_tau,
        )
        return metrics, completed, timeline
