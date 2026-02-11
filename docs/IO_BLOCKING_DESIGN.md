# IO Blocking Design (Phase-Based Tasks)

## 1) Task JSON format (new)

Introduce phase-based tasks where each task has an ordered `phases` list:

```json
{
  "name": "io_demo",
  "tasks": [
    {
      "pid": "A",
      "arrival": 0,
      "phases": [
        {"type": "cpu", "duration": 3},
        {"type": "io", "duration": 5},
        {"type": "cpu", "duration": 2}
      ],
      "weight": 1024,
      "class": "best_effort"
    }
  ]
}
```

Rules:
- `phases` must be non-empty and alternate logically over time (any sequence allowed, but only `cpu` phases consume CPU).
- `type` is one of `cpu` or `io`.
- `duration` is a positive number.
- Existing optional task attributes (e.g., `weight`, `class`) stay on the task object.

## 2) Backward compatibility

Existing format remains valid:

```json
{"pid": "B", "arrival": 4, "burst": 7}
```

Compatibility mapping:
- A legacy `{burst}` task is interpreted as:
  - `phases = [{"type": "cpu", "duration": burst}]`
- Therefore existing testcases and CLI commands continue to work with no behavior change.

## 3) Simulator semantics

Discrete-event behavior with I/O blocking:
- A task is runnable only when its current phase is `cpu`.
- When a running task finishes a `cpu` phase:
  - if next phase is `io`, move task to blocked state and schedule an I/O completion (wakeup) event at `t + io_duration`.
  - if no phases remain, mark task finished.
- At wakeup time, the task advances past completed I/O and becomes runnable again (inserted into ready queue according to policy).
- Blocked tasks are never considered by `pick_next`.
- CPU may be idle when no runnable tasks exist; simulation clock jumps to next event (arrival or wakeup).

## 4) New metrics definitions

Add the following schedule-level metrics:
- `idle_time`: total simulated time with no running task while simulation is active.
- `cpu_busy_time`: total simulated time spent executing `cpu` phases.
- `utilization`: `cpu_busy_time / (cpu_busy_time + idle_time)`.
  - Define as `0.0` if denominator is zero.
- `avg_wakeup_latency`: average over wakeups of:
  - `(task_next_dispatch_time - io_completion_time)`
  - where dispatch is the first time the woken task actually gets CPU.
- `total_io_time` per task: sum of all completed I/O phase durations for that task.
- `avg_io_time` across tasks: mean of per-task `total_io_time`.

Notes:
- Waiting metrics continue to use dispatch-based start/response definitions.
- `cpu_busy_time + idle_time` should match simulated active interval length for single-CPU runs.
