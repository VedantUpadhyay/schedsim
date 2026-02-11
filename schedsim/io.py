from __future__ import annotations

import json
from pathlib import Path
from typing import List, Tuple

from .process import Phase, Task


class TestcaseError(ValueError):
    pass


def _as_non_negative_number(value: object, *, field_name: str, task_index: int) -> float:
    if not isinstance(value, (int, float)):
        raise TestcaseError(f"Task entry at index {task_index} has non-numeric {field_name}: {value!r}")
    number = float(value)
    if number < 0:
        raise TestcaseError(f"Task entry at index {task_index} must have {field_name} >= 0")
    return number


def _as_positive_number(value: object, *, field_name: str, task_index: int) -> float:
    if not isinstance(value, (int, float)):
        raise TestcaseError(f"Task entry at index {task_index} has non-numeric {field_name}: {value!r}")
    number = float(value)
    if number <= 0:
        raise TestcaseError(f"Task entry at index {task_index} must have {field_name} > 0")
    return number


def _parse_phases(raw_phases: object, *, task_index: int) -> List[Phase]:
    if not isinstance(raw_phases, list) or not raw_phases:
        raise TestcaseError(f"Task entry at index {task_index} must have a non-empty 'phases' list")
    phases: List[Phase] = []
    has_cpu = False
    for phase_idx, phase_entry in enumerate(raw_phases):
        if not isinstance(phase_entry, dict):
            raise TestcaseError(
                f"Task entry at index {task_index} has invalid phase at index {phase_idx}: {phase_entry!r}"
            )
        phase_kind = phase_entry.get("type")
        if phase_kind not in {"cpu", "io"}:
            raise TestcaseError(
                f"Task entry at index {task_index} phase {phase_idx} has invalid type {phase_kind!r}"
            )
        duration = _as_positive_number(
            phase_entry.get("duration"),
            field_name=f"phases[{phase_idx}].duration",
            task_index=task_index,
        )
        phases.append(Phase(kind=phase_kind, duration=duration))
        if phase_kind == "cpu":
            has_cpu = True
    if not has_cpu:
        raise TestcaseError(f"Task entry at index {task_index} must include at least one cpu phase")
    return phases


def load_testcase(path: str | Path) -> Tuple[str, List[Task]]:
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text())
    except FileNotFoundError as exc:
        raise TestcaseError(f"Testcase file not found: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise TestcaseError(f"Invalid JSON in {file_path}") from exc

    tasks_data = data.get("tasks")
    if not isinstance(tasks_data, list):
        raise TestcaseError("Testcase JSON must include a 'tasks' list")

    default_weight = int(data.get("default_weight", 1024))
    parsed: List[Task] = []
    for idx, task_entry in enumerate(tasks_data):
        if not isinstance(task_entry, dict):
            raise TestcaseError(f"Task entry at index {idx} must be an object: {task_entry}")
        try:
            pid = str(task_entry["pid"])
            arrival = _as_non_negative_number(task_entry["arrival"], field_name="arrival", task_index=idx)
        except (KeyError, TypeError, ValueError) as exc:
            raise TestcaseError(f"Invalid task entry at index {idx}: {task_entry}") from exc

        raw_phases = task_entry.get("phases")
        if raw_phases is not None:
            phases = _parse_phases(raw_phases, task_index=idx)
            burst = sum(phase.duration for phase in phases if phase.kind == "cpu")
        else:
            burst = _as_positive_number(task_entry.get("burst"), field_name="burst", task_index=idx)
            phases = [Phase(kind="cpu", duration=burst)]

        try:
            weight = int(task_entry.get("weight", default_weight))
            nice = int(task_entry.get("nice", 0))
        except (TypeError, ValueError) as exc:
            raise TestcaseError(f"Task entry at index {idx} has invalid weight/nice values") from exc
        predicted_value = task_entry.get("predicted")
        predicted = float(predicted_value) if predicted_value is not None else None
        raw_kind = task_entry.get("kind", task_entry.get("class", "batch"))
        task_class = str(raw_kind).strip().lower() if raw_kind is not None else "batch"
        parsed.append(
            Task.from_spec(
                pid=pid,
                arrival=arrival,
                burst=burst,
                weight=weight,
                nice=nice,
                predicted=predicted,
                phases=phases,
                task_class=task_class,
            )
        )

    workload_name = str(data.get("name", file_path.stem))
    return workload_name, parsed
