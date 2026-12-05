# Repository Guide for Codex

## Mission and source priority
Build a **real six-business-service** Spring Boot e-commerce system and a separate microservice anomaly-detection platform. The **latest source task document** is `docs/reference/微服务异常检测系统(2).docx`, which recommends **6–10 simulated microservices**. The user specifically chooses **6 real business microservices**, exceeding the simulation-only scope without changing the original file. See `docs/REQUIREMENTS.md` and `docs/reference/requirement-update-six-services.md`; do not claim the task document specifies the six service names.

## Six-service non-negotiable architecture
- Exactly **6 independently startable business services**: `user-service`, `product-service`, `inventory-service`, `cart-service`, `order-service`, `payment-service`. **All 6 must implement real business logic, real persistence and meaningful APIs.** Neither API Gateway, MySQL, Prometheus, Jaeger, Flask detection platform nor Vue frontend counts toward the 6.
- User owns identity/authentication; Product owns catalog; Inventory owns stock and reservations; Cart owns user cart items; Order owns order lifecycle/snapshots; Payment owns persistent simulated payments.
- Separate runtime processes/containers, each service owns its own database/schema/tables; never join or mutate another service's data via SQL. Cross-service calls use explicitly documented HTTP APIs.
- Business path: login -> browse products -> manage cart -> create order from cart snapshot -> inventory reservation -> pay via Payment -> confirm/release reservation as appropriate -> query order. Design idempotency, timeout/unknown payment states, and compensation **before implementation**.
- `gateway` is optional infrastructure and **not a counted business service**; Python anomaly-detection components are an independent system and **not counted**.
- Detection platform: Python + Flask, Prometheus metrics, structured logs, optional OpenTelemetry/Jaeger traces, SQLite alert persistence, Rules/Statistics/Isolation Forest, Vue monitoring UI.

## Operational and security rules
- Fault injection: local/test only; opt-in, authenticated or network-restricted, bounded and reversible; never expose unauthenticated controls publicly.
- No real money handling; payment must be a persistent, deterministic local simulation, not a hard-coded random API response.
- No credentials, personal information, raw tokens, or large runtime datasets committed. Keep secrets in ignored env files.
- No fabricated metrics, test results, traces, or evaluation scores. Do not claim end-to-end success unless actually run and observed.

## Change process
- Work on one small, scoped task. Before altering service boundaries, API contracts, database ownership, or business state machines, consult and update `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `docs/DATA_MODEL.md` and associated tests. Telemetry/detector changes follow `docs/OBSERVABILITY.md` and `docs/DETECTION_DESIGN.md`.
- Do not silently change public APIs or add unapproved infrastructure. Prefer the smallest tested change; avoid unrelated refactoring.
- Every substantial coding task updates `docs/TASK_LOG.md`: changes, exact test commands/results, risks, and next task.
- Java: relevant Maven tests and actual multi-service integration tests when contracts change. Python: pytest. Vue: lint/build. Infrastructure: Compose validation and real smoke test when available.
- Do not commit, push, merge, delete branches, change Git history, or reset persistent databases without explicit authorization.

## Definition of done
1. State modified files and functional changes.
2. Show actual validation commands/results, including unrun tests and blockers.
3. List contract/database effects and outstanding risks.
4. Recommend one small next task.

## Skills
Use `contract-review` for interface/schema changes, `verify-change` for verification, and `fault-experiment` for labeled injections, when applicable.
