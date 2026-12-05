---
name: contract-review
description: Check cross-service API or database contract changes for compatibility, state-machine correctness, and necessary tests.
---

Use only for changes to service-to-service HTTP contracts, shared event formats, database ownership, or order/payment/inventory state transitions.

1. Read the relevant sections of `docs/API_CONTRACT.md`, `docs/DATA_MODEL.md`, and `docs/ARCHITECTURE.md`.
2. Trace the affected caller and callee, request/response shape, error code, timeout and retry behavior.
3. Examine idempotency, stock reservations, failed/unknown payment states, and cross-service compensation.
4. Check that contract docs and tests change together, and list any backward-compatibility or migration impacts.
5. Provide actionable findings with paths/lines and reproduction, rather than an ungrounded approval.
