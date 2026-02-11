# Results: Utility-First Scheduling Comparison

## 1) Problem reframing

This project treats scheduling as a **benefit vs. cost optimization** problem, not just a raw waiting-time minimization task. The objective is to maximize useful service to tasks under practical tradeoffs:

- **Benefit:** how many tasks get acceptable responsiveness (captured via `hit_200`).
- **Cost:** scheduling overhead (captured via dispatch count and potential dispatch cost).

So instead of saying “lowest average wait wins,” we use a policy-level objective:

- `utility = hit_200 - lambda * dispatch_cost`

With the current configuration (`SWITCH_COST = 0.0`), utility is numerically equal to `hit_200`, but the framework is already set up to penalize expensive dispatch behavior once a non-zero switch cost is enabled.

## 2) Metrics used

The analysis uses these metrics from the simulator output:

- `hit_200`: fraction of tasks whose first response time is <= 200 time units.
- `utility`: benefit-cost objective (`hit_200 - lambda * dispatch_cost`).
- `utilization`: `cpu_busy_time / (cpu_busy_time + idle_time)`.
- `avg_wakeup_latency`: average delay from I/O completion to next dispatch of that same task.
- `dispatches`: number of dispatch events (proxy for scheduler churn/overhead).

Supporting context metrics include `makespan`, waiting/turnaround percentiles, and I/O-specific values (`avg_io_time`, wakeup p95).

## 3) Benchmark summary across `tests/bench/`

### Where MLFQ wins

Across the 10 benchmark workloads in `tests/bench/`, MLFQ ties or leads on utility, and is the **only policy with best utility in all 10 workloads** (counting ties).

- Best-utility wins (ties counted):
  - `mlfq`: **10/10**
  - all other policies: 6/10 (mostly from tie-heavy I/O and mixed cases where utility saturates at 1.0)

MLFQ’s strongest practical advantage appears in CPU-heavy and stress mixes with interactive arrivals, where it significantly improves `hit_200` while keeping high utilization.

### Where RR/CFS wins (or is competitive)

RR and CFS are competitive in some dimensions, especially when utility saturates:

- In I/O-heavy and mixed workloads (`io_heavy_*`, `mixed_*`), many policies reach `utility = 1.0`, so RR/CFS “win” by tie on utility.
- CFS often improves wakeup latency relative to RR in heavy-contention scenarios (e.g., stress workloads), but still trails MLFQ on utility in hard mixes.

### Where Predicted SJF is less useful under blocking

Predicted SJF (non-preemptive) helps when job length ordering dominates, but its burst prediction is less decisive once repeated I/O blocking/wakeup dynamics dominate responsiveness.

- In several I/O-heavy/mixed workloads, predicted SJF ties with Oracle/regular SJF on utility because utility saturates and I/O wakeups dominate behavior.
- In stress workloads with many blocked/wakeup cycles, predicted SJF trails MLFQ despite accurate-ish ordering on CPU bursts, because queue-level interactive treatment matters more than static burst ordering.

## 4) Concrete observations from runs

1. **CPU-heavy gain from MLFQ (utility + responsiveness):**
   - `cpu_heavy_1.json`: MLFQ utility = **1.000** vs RR/CFS/SJF/predicted/oracle = **0.714**, FCFS = **0.286**.
   - Same workload wakeup latency: MLFQ **4.5** vs CFS **33.5** vs RR **183.5**.

2. **Stress-case separation:**
   - `stress_2.json`: MLFQ utility = **1.000** vs SJF/predicted/oracle = **0.643**, CFS/RR = **0.357**, FCFS = **0.143**.
   - Wakeup latency: MLFQ **12.778** vs CFS **38.333** vs RR **283.111**.

3. **Tie regime in easier/more forgiving workloads:**
   - `io_heavy_2.json`: all policies produce utility = **1.000** (full hit coverage), so utility alone cannot separate them.
   - However wakeup latency still varies (CFS **0.8**, RR **0.9**, MLFQ **2.9**, SJF-like >= **1.5**), showing second-order behavioral differences.

## 5) Limitations and next steps

1. **CFS implementation realism:**
   - Current CFS-lite uses linear scans; Linux-style RB-tree runnable entity management is not implemented.
   - Next: replace linear min-selection with RB-tree-like ordered structure for scalability/fidelity.

2. **Waiting metric semantics:**
   - Current wait/response are first-dispatch based.
   - For blocking workloads, add **total waiting over all ready intervals** as a primary fairness metric.

3. **MLFQ tuning surface:**
   - Queue count, quantum ladder, boost interval, and I/O promotion/retention rules are fixed heuristics.
   - Next: expose systematic tuning and sweep experiments (grid/Bayesian search).

4. **Dispatch cost realism:**
   - `SWITCH_COST` is currently 0, so utility ignores scheduling overhead despite tracking dispatches.
   - Next: calibrate non-zero switch cost to study efficiency/latency tradeoffs.

5. **Model scope limitations:**
   - Single-core CPU model, no context-switch time penalty, no cache effects, no multi-core balancing.
   - Next: incrementally add switch overhead and multi-core extensions.

6. **Learning integration (future):**
   - Predictor and policy hooks exist, but no online RL loop/state-reward training pipeline yet.
   - Next: add a policy interface for step-wise observations/actions and episodic training.
