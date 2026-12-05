# Phase 2 — 六业务服务可观测性
确认六个独立业务服务（user/product/inventory/cart/order/payment）业务测试通过，阅读 `docs/OBSERVABILITY.md` 与 `docs/ROADMAP.md`。

分别为六服务添加 Actuator/Micrometer Prometheus 采集和统一 JSON 日志，服务调用采用 OpenTelemetry Java Agent/Jaeger 追踪（若阶段计划允许可先分两步完成）。检测系统需要能够按独立 `service.name` 获取六套监控指标，而不是一个应用包装六个逻辑模块。

至少验证：六服务 QPS/5xx/延迟/CPU/JVM 真实抓取；日志中有正确 traceId；购物车->商品及订单->库存/支付等跨服务 Trace 有真实 Span；服务完全停用时产生明确的可用性缺失信号。

注意：用户服务登录 Trace 可以与下单 Trace 分开，不必虚构单条 Trace 包含全部六服务；不将 userId/orderId/traceId 放入 Prometheus 标签；不打开公网故障控制端点。记录 Compose 配置、验证命令和结果，更新 TASK_LOG。
