---
name: fault-experiment
description: Plan, run, and evaluate labeled local microservice fault-injection experiments against anomaly detectors.
---

Use when implementing or executing fault-injection trials, or evaluating detection results.

1. Read `docs/TEST_PLAN.md` and `docs/DETECTION_DESIGN.md` as needed.
2. Confirm local-only environment, explicit opt-in, safe resource limits, and rollback/recovery steps.
3. Define an experiment ID, target service, fault severity, normal/abnormal windows, and ground-truth timestamps.
4. Capture raw telemetry references before evaluating models. Use identical held-out cases for all detector comparisons.
5. Prevent training/test leakage. Summarize event-level metrics and suspected root-service rankings.
6. Distinguish observed findings, missing data, and unrun experiments; do not invent metrics.

## Current system boundary
Fault targets are six independently running business services: user/product/inventory/cart/order/payment. Record the actual target; do not count Gateway or Python detector as a sixth business service.
