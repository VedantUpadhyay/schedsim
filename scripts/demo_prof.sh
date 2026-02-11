#!/usr/bin/env bash
set -euo pipefail

python3 verify_poc.py
python3 scripts/compare_policies.py tests/prof_demo.json
python3 -m schedsim run tests/prof_demo.json --policy mlfq --format text --print-timeline
python3 -m schedsim run tests/prof_demo.json --policy rr --quantum 50 --format text --print-timeline
python3 -m schedsim run tests/prof_demo.json --policy cfs --slice 50 --format text --print-timeline
