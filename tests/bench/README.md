# Benchmark Workloads

This folder contains 10 deterministic benchmark workloads for policy comparison.

- `io_heavy_1..3`: Mostly interactive/IO-bound tasks with short CPU bursts and long IO phases, plus at least one CPU-only (`burst`) task for backward-compatibility coverage.
- `cpu_heavy_1..2`: Dominated by long CPU-only tasks with a small number of phased IO tasks.
- `mixed_1..3`: Balanced workloads containing both medium CPU-only jobs and phased IO/interleaved jobs.
- `stress_1..2`: Larger mixes with many long CPU jobs and several phased tasks to stress queueing and wakeup behavior.

Design constraints applied to every file:

1. Includes phased tasks (`cpu/io` alternation).
2. Includes at least one CPU-only task in legacy `burst` form.
3. Uses fixed arrivals/durations (no randomness in the workload definitions).
