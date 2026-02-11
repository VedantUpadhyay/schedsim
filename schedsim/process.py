from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

EPS = 1e-9


@dataclass(frozen=True)
class Phase:
    kind: str
    duration: float

    def __post_init__(self) -> None:
        if self.kind not in {"cpu", "io"}:
            raise ValueError("phase kind must be 'cpu' or 'io'")
        if self.duration <= 0:
            raise ValueError("phase duration must be > 0")


@dataclass
class Task:
    """
    Runtime representation of a schedulable task.

    Fields are intentionally aligned with common OS textbooks so policies can
    reason about arrival/burst information as well as weights/predictions for
    ML-friendly schedulers.
    """

    pid: str
    arrival: float
    burst: float
    remaining: float = field(init=False)
    start: float | None = None
    finish: float | None = None
    vruntime: float = 0.0
    weight: int = 1024
    nice: int = 0
    predicted: float | None = None
    phases: List[Phase] = field(default_factory=list)
    phase_index: int = 0
    phase_remaining: float = field(init=False)
    task_class: str | None = None
    mlfq_level: int | None = None
    mlfq_quantum_left: float | None = None

    def __post_init__(self) -> None:
        if self.arrival < 0:
            raise ValueError("arrival must be >= 0")
        if self.burst <= 0:
            raise ValueError("burst must be > 0")
        # Keep phase data explicit on Task instead of opaque metadata so future
        # blocking/wakeup simulation can advance phase_index directly.
        if not self.phases:
            self.phases = [Phase("cpu", float(self.burst))]
        cpu_total = sum(phase.duration for phase in self.phases if phase.kind == "cpu")
        if cpu_total <= 0:
            raise ValueError("task must include at least one cpu phase")
        if abs(cpu_total - float(self.burst)) > EPS:
            self.burst = float(cpu_total)
        if self.phase_index < 0 or self.phase_index >= len(self.phases):
            self.phase_index = 0
        self.phase_remaining = float(self.phases[self.phase_index].duration)
        self.remaining = self.burst
        self._waiting_time: float = 0.0
        self._last_ready: float | None = None
        self._wakeup_ready_at: float | None = None
        self._wakeup_latencies: List[float] = []
        self._total_io_time: float = 0.0

    @classmethod
    def from_spec(
        cls,
        pid: str,
        arrival: float,
        burst: float,
        *,
        weight: int = 1024,
        nice: int = 0,
        predicted: float | None = None,
        phases: List[Phase] | None = None,
        task_class: str | None = None,
    ) -> "Task":
        return cls(
            pid=pid,
            arrival=arrival,
            burst=burst,
            weight=weight,
            nice=nice,
            predicted=predicted,
            phases=list(phases or []),
            task_class=task_class,
        )

    def clone(self) -> "Task":
        return Task.from_spec(
            pid=self.pid,
            arrival=self.arrival,
            burst=self.burst,
            weight=self.weight,
            nice=self.nice,
            predicted=self.predicted,
            phases=list(self.phases),
            task_class=self.task_class,
        )

    def mark_ready(self, now: float) -> None:
        self._last_ready = now

    def mark_dispatch(self, now: float) -> None:
        if self._last_ready is not None:
            self._waiting_time += max(0.0, now - self._last_ready)
        if self._wakeup_ready_at is not None:
            self._wakeup_latencies.append(max(0.0, now - self._wakeup_ready_at))
            self._wakeup_ready_at = None
        if self.start is None:
            self.start = now

    def mark_complete(self, now: float) -> None:
        self.finish = now
        self.remaining = 0
        self.phase_remaining = 0.0

    @property
    def current_phase(self) -> Phase | None:
        if self.phase_index >= len(self.phases):
            return None
        return self.phases[self.phase_index]

    @property
    def current_phase_kind(self) -> str | None:
        phase = self.current_phase
        return phase.kind if phase is not None else None

    @property
    def is_complete(self) -> bool:
        return self.phase_index >= len(self.phases)

    def consume_cpu(self, dt: float) -> None:
        if self.current_phase_kind != "cpu":
            raise ValueError(f"task {self.pid} is not in a cpu phase")
        if dt < 0:
            raise ValueError("cpu duration must be >= 0")
        self.phase_remaining = max(0.0, self.phase_remaining - dt)
        self.remaining = max(0.0, self.remaining - dt)

    def schedule_io(self, now: float) -> float:
        if self.current_phase_kind != "io":
            raise ValueError(f"task {self.pid} is not in an io phase")
        duration = self.phase_remaining
        self._total_io_time += duration
        return now + duration

    def complete_io_phase(self) -> None:
        if self.current_phase_kind != "io":
            raise ValueError(f"task {self.pid} is not in an io phase")
        self.phase_remaining = 0.0
        self.advance_phase()

    def advance_phase(self) -> None:
        self.phase_index += 1
        if self.phase_index < len(self.phases):
            self.phase_remaining = float(self.phases[self.phase_index].duration)
        else:
            self.phase_remaining = 0.0

    def mark_wakeup_ready(self, now: float) -> None:
        self._wakeup_ready_at = now

    @property
    def waiting_time(self) -> float:
        return self._waiting_time

    @property
    def turnaround_time(self) -> float:
        if self.finish is None:
            return 0.0
        return self.finish - self.arrival

    @property
    def wakeup_latencies(self) -> List[float]:
        return list(self._wakeup_latencies)

    @property
    def total_io_time(self) -> float:
        return self._total_io_time


@dataclass
class Workload:
    name: str
    tasks: List[Task]
    metadata: Dict[str, Any] = field(default_factory=dict)

    def fresh_tasks(self) -> List[Task]:
        return [task.clone() for task in self.tasks]
