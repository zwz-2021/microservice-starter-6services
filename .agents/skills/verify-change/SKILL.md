---
name: verify-change
description: Verify a completed repository code change with scoped build, tests, and evidence before it is reviewed or merged.
---

Use only when the user asks to verify a code change or prepare it for review.

1. Inspect the changed files and identify relevant Java/Python/Vue/infra test commands from the repo, rather than running every suite.
2. Run the smallest relevant checks first, then wider checks only when required by dependency impact.
3. For cross-service edits, verify API contracts and real Compose-based smoke tests when environment is available.
4. Never report an unexecuted test as passing. Include commands, exit codes, and blockers.
5. Produce a short evidence report, outstanding risks, and whether merge-readiness has been demonstrated.
