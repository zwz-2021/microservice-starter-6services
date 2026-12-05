# 微服务异常检测系统 — Codex 六业务微服务启动包

> **Phase 3.7 云端准备**：Codex 云端依赖、Linux Docker 短采准备与验收边界见 [云端环境说明](docs/CODEX_CLOUD.md)，新任务使用 [云端继续提示词](prompts/phase37-cloud-continue.md)。

> **2026-11-29 检测端日志采集**：六服务 JSON 日志支持增量入库、断点恢复、普通与 gzip 轮转补读。原生及 Compose 接入命令见[日志采集说明](docs/OBSERVABILITY.md#启用日志增量采集)，六服务实测见[验收记录](docs/validation/log-collector-2026-11-29.md)。

> **2026-11-06 六服务可观测性**：六个独立服务提供 Prometheus 业务指标和 JSON 请求日志，OpenTelemetry Java Agent 将真实跨服务 Span 写入 Jaeger。检测端按服务读取指标和缺失标记。见[本地 Compose 启动方法](infrastructure/README.md)、[指标与日志契约](docs/OBSERVABILITY.md)及[实测结果](docs/validation/observability-2026-11-06.md)。

> **本地演示数据维护**：支持账号型用户 ID 和显式 local/test 短密码登录策略；两阶段脚本先备份并重建账号，再通过真实 API 创建商品及库存。运行方法、清理范围与恢复边界见 [本地演示数据说明](docs/LOCAL_DEMO_DATA.md)，具体账号与凭据仅在 ignored 本机文件中保存。

> **2026-11-03 管理员库存详情与版本查询已补齐。** 新增 ADMIN 只读接口，管理页自动读取可售、预留、已售及版本；版本冲突刷新后需要再次确认。接口和数据库边界见 [库存验收](docs/validation/inventory-admin-2026-11-03.md)，剩余功能与验证缺口见 [前后端完整性审计](docs/validation/completeness-2026-11-03.md)。后续按 [完整性检查清单](docs/TEST_PLAN.md) 对照页面、API、鉴权/持久化与实际证据检查。

> **2026-11-03 业务 Web 前端：Vue 3 + Element Plus 用户商店与管理员中心。** 独立登录入口、真实角色校验、商品/库存/账户管理、购物车与订单模拟支付已接入六服务。源码在 `frontend/`，架构、页面原型、启动方法和已有后端查询限制见 [前端说明](docs/FRONTEND.md)。本次验证见 [前端验收](docs/validation/frontend-2026-11-03.md)。独立异常检测与监控 UI 仍待实现。

> **2026-11-02 后端复核：六个真实业务服务的核心闭环可用，修复时区、订单恢复公平性和 HTTP 错误映射问题。** 本次 90 项 Java 测试全通过（含 29 项真实 MySQL），东八区六 JVM 实跑 22 组/470 次 HTTP 通过。完整项目仍缺可观测性、异常检测/Vue、Compose 和部分交付验收，不能等同生产就绪。详见 [本次复核报告](docs/validation/backend-review-2026-11-02.md)。

本机开发配置已扩展为六服务：MySQL3306 上六个独立 Schema/十二个受限账号、JWT 密钥和 `.env`；IDEA 选择六服务各自的 Local 配置运行。构建与启动见 [六服务运行说明](docs/RUN_SIX_SERVICES.md)，本机配置见 [LOCAL_DEVELOPMENT](docs/LOCAL_DEVELOPMENT.md)。

> **2026-10-23 当前实现：User + Product + Inventory + Cart + Order + Payment，六个独立 Spring Boot 服务。** 最终82项Java测试、20组/475次真实HTTP验收通过，含支付超时对账与保存失败补偿。Order使用真实HTTP协调快照、定价、库存与付款；Payment为持久化本地模拟。证据及未测边界见 [Phase 1-C验收](docs/validation/phase1c-2026-10-23.md) 和 [TASK_LOG](docs/TASK_LOG.md)。独立检测平台仍待实现，下方10-11说明为历史背景。

> **2026-10-11 更新：六个真实业务微服务，不是旧文件中的三个模拟微服务，也不是上一版启动包中的四个。**
> 10-11 时本仓库只有规范、设计、任务模板；当前六业务模块的实际验收以 TASK_LOG 为准。新版《微服务异常检测系统(2).docx》已纳入 `docs/reference/`，其原文建议 **6–10 个模拟服务**；用户进一步明确选取 **6 个真实业务服务**，具体设计取舍记录于 `docs/reference/requirement-update-six-services.md`。旧版 DOCX 留存供版本对比。

## 六个业务微服务

| 服务 | 业务边界 | 核心行为 |
|---|---|---|
| `user-service` | 用户与认证 | 注册、登录、用户信息 |
| `product-service` | 商品目录 | 商品详情、价格、上架状态 |
| `inventory-service` | 实际库存 | 可售库存、预留、确认、释放 |
| `cart-service` | 购物车 | 添加、更新、删除、查看 |
| `order-service` | 订单 | 购物车快照、订单创建、查询、取消、支付协调 |
| `payment-service` | 内部模拟交易 | 支付、查询、幂等、失败/未知状态 |

**计数规则**：这六个服务各自独立启动、独立持久化、通过真实 API 协作。Gateway、MySQL、Prometheus、Jaeger、Python 检测平台、Vue 页面都不计入六个业务服务。

## 开始使用

后端使用 [六服务运行说明](docs/RUN_SIX_SERVICES.md) 构建和启动；业务前端使用 [前端说明](docs/FRONTEND.md)。后续可观测性与检测平台仍按独立任务推进。

1. 查看 `AGENTS.md`、`docs/REQUIREMENTS.md` 和 `docs/reference/requirement-update-six-services.md`，了解版本差异；以 `(2).docx` 为最新任务书。
2. 审核 `docs/ARCHITECTURE.md`、`docs/API_CONTRACT.md`、`docs/DATA_MODEL.md`，先完成 Phase 0，**不要第一步生成全部服务**。
3. 准备 Git、Codex CLI、JDK、Maven/Wrapper、Python、Node.js、Docker/Compose（参见 `docs/ENV_SETUP.md`）。
4. 仓库根目录运行 `codex`，输入 `prompts/00-foundation.md` 中的提示词。
5. 用短期 feature 分支开发：先用户+商品，再库存+购物车，再订单+支付，然后可观测性和检测平台。实际检查、测试、审查后再合并。

## 核心资料
- `docs/REQUIREMENTS.md`：原始课程需求及新增加的六服务约束
- `docs/ARCHITECTURE.md`：六服务职责与 Mermaid 调用关系
- `docs/API_CONTRACT.md`：六服务 v1 请求/响应、权限、错误、超时及幂等候选
- `docs/DATA_MODEL.md`：六 Schema 约束、持久协调/栅栏及独立迁移计划
- `docs/ROADMAP.md`：里程碑、验收标准
- `docs/DECISIONS.md`：架构决策和待审问题
- `docs/OBSERVABILITY.md`, `docs/DETECTION_DESIGN.md`：可观测性及三类检测算法
- `docs/CODEX_WORKFLOW.md`, `docs/TASK_LOG.md`：分支/Worktree/交接规范
- `prompts/00-foundation.md` → `01-business-first-slice.md` → `01b-inventory-cart.md` → `02-order-pay-flow.md` → 其余阶段
- `.agents/skills/`：contract-review、verify-change、fault-experiment

## 验收底线
无真实跨服务调用不能宣称六个服务完成；无实验标注不能宣称异常检测准确；未实际运行的测试必须标明未验证。谨慎区分“原始文档规定”和“用户最新明确要求”。
