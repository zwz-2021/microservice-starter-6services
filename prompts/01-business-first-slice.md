# Phase 1-A — 先实现 user-service + product-service
阅读 `AGENTS.md`、已确认的 `docs/ARCHITECTURE.md`、`docs/API_CONTRACT.md`、`docs/DATA_MODEL.md`、`docs/ROADMAP.md`。当前总目标仍是**六个**独立业务微服务，但本次只实现前两个。

范围：`user-service` 的注册/登录/JWT 与 `product-service` 的商品目录查询/管理，两个独立 Spring Boot 进程、各自 Schema 与迁移、Maven 单元测试与真实 HTTP smoke test。若已确认，可配置 Compose 基础设施。

明确禁止：这次不实现 `inventory-service`、`cart-service`、`order-service`、`payment-service`、检测模型、监控前端；不能把六个 service 写进同一个 Spring Boot 应用里充数。

验收：两个进程都真实启动、保存/查询数据、独立失败/成功用例通过；记录真实测试命令和结果。环境不足就报告未验证。更新相关文档和 TASK_LOG；不自动提交、合并或推送。
