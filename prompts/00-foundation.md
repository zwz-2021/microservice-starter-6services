# Phase 0 — 六个真实业务微服务架构与契约定稿（只改文档）
你是审慎的微服务架构师和代码维护者。先读 `AGENTS.md`、`docs/REQUIREMENTS.md`、`docs/reference/requirement-update-six-services.md` 以及必要的 docs 文件。

**强制约束**：该项目需要 **6 个可独立运行且具有真实业务逻辑和数据所有权的 Spring Boot 微服务**：user、product、inventory、cart、order、payment。Gateway、监控组件和 Python 检测平台都不计入六个。最新版 `(2).docx` 原文建议 **6–10 个模拟服务**，用户明确选择其中的 **6 个真实业务服务**；上一版启动包的四服务设计已失效。不要把用户的六个业务服务名称误写成任务书原文。

本任务仅完成设计，不创建业务 Controller 或前端。请：
1. 对照最新 `(2).docx`、旧版 `(1).docx` 和用户明确的六服务设计约束完善需求追踪矩阵，不推测未知改动。
2. 核对并细化六服务边界、数据所有权、HTTP 依赖关系、业务主链路与 Mermaid 时序图。
3. 设计 User/Product/Inventory/Cart/Order/Payment 六组 API 请求/响应、错误码、鉴权与超时。
4. 设计库存批量原子预留/释放/确认、订单幂等、支付状态未知对账、跨服务失败补偿。
5. 细化六个 Schema 的数据库迁移与约束；提出版本兼容、端口和 Docker Compose 方案。
6. 完善逐服务开发的 ROADMAP 与验收门槛，确保每个服务有独立持久化与测试。
7. 写 DECISIONS 和 TASK_LOG，总结需要用户确认的关键取舍。

**范围**：只修改 docs/ 的设计文件与必要的项目级说明；禁止生成运行代码、改 .git、提交或推送。结束后等待 Phase 0 审核，不自动进入业务编码。
