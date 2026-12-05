# Phase 1-B — 独立库存服务与购物车服务
先阅读 AGENTS.md 和已确认的 ARCHITECTURE / API_CONTRACT / DATA_MODEL / ROADMAP；确认 Phase 1-A 已通过并检查现有代码。

本任务只新增/完善 `inventory-service` 与 `cart-service`，使业务服务总数达到 4/6：
1. Inventory：独立 Schema、库存读写，订单商品批量预留（必须原子化且支持幂等）、预留确认、释放、过期保护以及并发测试。
2. Cart：独立 Schema、购物车增删改查，调用 Product 的真实 HTTP 接口校验商品是否存在/可售，提供 Order 使用的内部快照 API。
3. 两服务分别独立启动，有自己的健康检查、日志和失败码。两服务及 Product 之间必须真实通信，不以 mock 代替集成证据。

限制：不要开始 Order/Payment 业务，不增加 Redis、Kafka 等未经确认依赖，不改变 User/Product 已公开契约（如确需调整，先说明并更新文档和测试）。

验收：库存不足、并发预留、幂等确认/释放、无效商品和购物车增删改查均有测试；Docker/HTTP smoke test 证明四个独立服务可运行，并记录验证证据。完成后停止，更新 TASK_LOG。
