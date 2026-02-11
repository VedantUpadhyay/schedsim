# MLFQ Design (Planned Policy)

## Queue layout

Use 3 queues for a minimal but useful policy:
- Q0 (highest priority): quantum = 2
- Q1: quantum = 4
- Q2 (lowest priority): quantum = 8

Scheduling order is strict priority: always pick from the highest non-empty queue. Inside each queue, use FIFO/RR order.

## Demotion rule

If a task uses its full quantum at level `L` without blocking/completing, demote to `L+1` (capped at lowest queue).

Rationale: CPU-bound tasks naturally drift downward, leaving fast service capacity for interactive tasks.

## Promotion / starvation control

Run a global priority boost every `BOOST_INTERVAL` simulated time units (e.g., 20):
- move all runnable tasks to Q0
- reset per-level quantum accounting for moved tasks

Rationale: periodic boosts bound starvation and let long-waiting tasks re-compete at high priority.

## I/O behavior choice

Rule: if a task blocks for I/O before consuming its full quantum, keep it at the same level (no demotion, no immediate promotion).

Justification:
- Preserves interactive advantage relative to CPU-bound tasks (interactive tasks avoid demotion naturally).
- Avoids over-promoting bursty I/O jobs that could destabilize fairness.
- Keeps implementation simple and predictable for the project milestone.

## Nice value integration

Map `nice` to initial queue level at admission:
- lower nice (higher priority) starts higher (e.g., nice <= -5 -> Q0)
- neutral nice starts middle/high (e.g., -4..4 -> Q1 or Q0 by chosen default)
- higher nice starts lower (e.g., nice >= 5 -> Q2)

For a 3-queue POC, use a simple bucket map and clamp out-of-range values.

## Expected metric impact

MLFQ should improve:
- `utility`: better response hit rates (`hit_200`) with bounded dispatch overhead.
- `avg_wakeup_latency` and `p95_wakeup_latency`: interactive/wakeup tasks return to CPU faster.
- tail response (`p95_waiting`): reduced long waits for short/interactive jobs.

It may trade off:
- slightly higher `dispatches` (and `dispatch_cost` when switch cost > 0).
- potentially lower throughput for pure CPU-bound mixes compared with simple FCFS.

## Evaluation plan

Compare FCFS, RR, CFS-lite, and MLFQ on mixed CPU+I/O workloads and report:
- `utility`, `utilization`
- `avg_wakeup_latency`, `p95_wakeup_latency`
- `p95_waiting`, `avg_waiting`
- `dispatches` and `makespan`
