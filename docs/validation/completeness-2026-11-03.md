# 2026-11-03 前后端与课题完整性审计

审计对象为当前工作区源码、契约、迁移、测试入口和既有验收记录。**六个真实业务服务与 Vue 业务前端已经构成可运行的核心交易闭环；完整异常检测课题、完整管理查询和生产部署尚未完成。** 不用页面数量、目录数量或单次构建成功推算完成百分比。

本报告由只读审计智能体编写，主智能体在实现和实测后补充本轮执行记录。下文历史结果标明对应报告；本轮库存验证另见 [管理员库存验收](inventory-admin-2026-11-03.md) 和本报告末尾。不能从设计或测试代码存在推断通过。

## 判定口径和来源

- **已有且有联调依据**：实现源码与真实接口相符，已有报告明确记录真实业务进程或浏览器验收；仅限报告实际覆盖的环境与场景。
- **部分能力或验证缺口**：已有实现但缺少必要读取链路、交付部分或完整实测；不等于实现完全不存在。
- **未实现**：当前工作区只有设计、空目录或无对应运行代码/配置；不能把规划、模拟测试响应或历史业务故障实验当成检测功能。

需求来源是 [REQUIREMENTS](../REQUIREMENTS.md)、[最新任务书版本比较](../reference/phase0-source-comparison.md) 与用户的六真实服务约束；最新任务书建议 6–10 个模拟服务，没有指定六个电商服务名称。接口/状态边界以 [API_CONTRACT](../API_CONTRACT.md)、[ARCHITECTURE](../ARCHITECTURE.md)、[DATA_MODEL](../DATA_MODEL.md) 为准，课题分阶段目标见 [ROADMAP](../ROADMAP.md)、[OBSERVABILITY](../OBSERVABILITY.md)、[DETECTION_DESIGN](../DETECTION_DESIGN.md)。

## 六业务后端与业务前端矩阵

| 能力 | 后端/持久化证据 | 前端与验证证据 | 判定及边界 |
| --- | --- | --- | --- |
| 恰好六个独立业务服务 | 根 `pom.xml` 包含 user/product/inventory/cart/order/payment 六 Boot 模块；每个模块有独立 Application、pom、application.yml 与 Flyway V1/V2；配置分别使用六组 DB_URL | [2026-11-02 后端复核](backend-review-2026-11-02.md) 记录六 JVM 和六 schema；`scripts/smoke-six-services.py` 校验 PID、健康与库权限 | 已有且有联调依据。`service-support` 是共享库，Vite、MySQL 和未来 Flask 均不计入六服务；`business-system/.gitkeep` 也不是第七服务 |
| User 注册、登录、身份 | `user-service/.../Users.java`：BCrypt、RS256 JWT、`/users/me`、用户状态、管理员启动初始化；自库 `users`、`api_dedup` | `ShopLoginView.vue`、`AdminLoginView.vue`、`stores/auth.ts`、路由角色守卫；真实 UI 验证普通用户不能进入管理端 | 已有且有联调依据。两种登录页面共用身份服务，管理员注册/提权没有公开入口 |
| Product 商品读取与维护 | `product-service/.../Products.java`：公开在售分页/搜索、详情，管理员创建/PATCH、内部整批校验；自库 `products` | `CatalogView.vue`、`ProductDetailView.vue`、`admin/ProductsView.vue`；创建草稿、初始化库存、上架、用户检索已有真实 UI 证据 | 已有核心能力。全状态管理员分页列表仍缺，当前默认列表仅 ON_SALE，草稿/下架要按 ID 定位；没有商品图片字段或上传接口 |
| Inventory 库存与预留 | `inventory-service/.../Inventory.java`：初始化、增量调整、批量预留、confirm/release、迟到栅栏；`stocks`、`stock_adjustments`、`reservations`、`reservation_items` | 公开详情用于用户查看；管理页初始化/调整已有 UI 证据；MysqlTest 和真实 smoke 含库存守恒/竞争/回滚 | 已有且有联调依据。公开 DTO 有意不暴露预留/已售/version。管理员完整读取链路为本轮补齐项，见下一节 |
| Cart 购物车 | `cart-service/.../Carts.java`：本人读取、增改删、expectedVersion、itemRevision、按版本 snapshot、条件 cleanup；自库 carts/cart_items/checkout_cleanups | `CartView.vue` 与 `ProductDetailView.vue`；增加、改量、付款后清理已有真实 UI 证据；本地未知写入恢复记录按用户隔离 | 已有且有联调依据。全购物车结算；当前金额是商品实时查询的展示估算，不承诺等于随后订单快照 |
| Order 下单与本人查询 | `order-service/.../Orders.java`、`OrderCoordinator.java`：持久创建意图、冻结价格与明细、预留、版本 CAS；orders/order_items/order_operations/coordination_tasks | `OrdersView.vue`、`OrderDetailView.vue`；202 回执及 Location、失败 orderId、有界轮询、终态呈现 | 已有且有联调依据。状态筛选明确仅作用当前列表页；没有管理员全局订单列表/统计 API |
| Payment 模拟支付 | `payment-service/.../Payments.java`、`PaymentSimulation.java`：唯一 orderId、持久 plannedOutcome/resolveAt、close 栅栏；自库 payments/api_dedup | 前端只调用 Order `/pay`，由 Order 调 Payment；真实 UI 已观察 PAID/CONFIRMED | 已有且有联调依据。没有真实资金、退款或独立公开支付接口；这符合既定首版范围，不是前端缺少第六条直接代理 |
| 取消、失败、未知支付与补偿 | `OrderCoordinator.java` 持久任务、租约、固定下游键、UNKNOWN 对账、close→release、SUCCESS 优先及 manualReviewRequired | 真实前端取消至 CANCELLED；202/未知等客户端测试；后端历史 HTTP 场景含响应丢失、停机恢复和支付竞争 | 部分验证。主链已有真实证据，不能将客户端受控响应测试当作每个浏览器故障场景都已真实运行；完整 B-RACE/15 分钟真实截止竞争仍缺 |
| 管理员用户管理 | `Users.java` 仅 `PATCH /api/admin/users/{id}/status`，无管理员用户列表/详情 GET | `admin/UsersView.vue` 提示需核实用户 ID/version；真实 UI 验证合成用户停用及重新启用 | 部分能力。状态写入可用，日常用户检索与获取最新版本不能完全在网页闭环完成；不能称“完整用户管理” |
| 管理工作台 | `productApi.list({page:0,size:1})` 的 totalElements 与 `/me` 信息 | `DashboardView.vue` 明确展示在售数、当前身份和账号状态，无硬编码营收/订单曲线 | 已有其声明的能力。它是业务工作台，不是服务健康、异常检测总览或销售分析系统 |
| 浏览器安全与体验 | 各服务自行验证 JWT/角色/所有权；`SecurityConfiguration.java` 的 `/internal` 独立服务凭据及路径白名单 | 两种登录、loading/empty/error、路由守卫、过期跳转；`vite.config.ts` 只代理五服务公开 `/api`；API 客户端不自动重发写入 | 已有基础保护。JWT 最长 15 分钟且无服务端撤销/刷新，禁用后的残余有效期是既定设计；sessionStorage 关闭标签页后丢失，不能称跨设备操作恢复 |
| 前端构建与启动 | `frontend/package.json`、锁文件、TS/Vite/ESLint/Vitest/Playwright 配置；`scripts/test-frontend.py` 启动真实 JVM 和前端预览 | [业务前端验收](frontend-2026-11-03.md) 记录构建、lint、26 单元测试、2 组浏览器测试 | 已有本机交付依据。仅已验证 Node 24/Windows/Edge 组合；不是跨浏览器、性能、外网发布或生产部署验收 |

表中后端路径省略段统一为 `src/main/java/local/ms/<service>/`；迁移位于各服务 `src/main/resources/db/migration/`；页面位于 `frontend/src/views/`。数据库外键仅关联各自迁移内的本地表，跨服务权威数据通过 HTTP 获取。初始化脚本按 `ms_<service>.*` 授权；真实跨 schema 拒绝证据引用既有后端报告，不是本次重新执行权限测试。

## 本轮管理员库存读取补齐：实现与验收分开记录

原始缺口可以直接从源码复现：公开 `GET /api/inventory/{productId}` 只返回可售量和时间；管理员调整必须提交 `expectedVersion`，但首次查看既有库存时管理页无法从该公开响应获得版本，只能由维护者提供。初始化/调整响应虽返回完整 Stock，却不能替代刷新后的查询能力。

本轮已在 ARCHITECTURE/API_CONTRACT/DATA_MODEL 明确兼容新增 **`GET /api/admin/inventory/{productId}`**：ADMIN JWT、完整 Stock（productId/availableQty/reservedQty/soldQty/version/updatedAt）、无副作用、无 Product HTTP 依赖、不改公开 DTO，不增加表或迁移。Controller `adminStock()`、API `inventoryApi.getAdmin()`、页面 `InventoryView.vue` 和 `inventoryEditor.ts` 已落盘；**实现与范围测试、真实浏览器验证均已完成**。

验收明确区分以下各项，实际结果如下：

| 项目 | 必需观察 | 本审计记录 |
| --- | --- | --- |
| Controller 读取 | 仅自库读取，非法 UUID 400，未初始化 404；不得隐式初始化 | `Inventory.java:93` 的 `adminStock()` 复用 `stock(Checks.uuid(productId),false)`，无 Product 调用或写入；含新增非零数量/version、时间及读取无副作用用例的 8 项真实 MySQL 测试通过 |
| 权限边界 | 未认证 401、USER 403、ADMIN 200；公开 GET 仍无 version/reservedQty/soldQty | `InventoryAdminHttpTest.java` 6 项真实 MVC/安全 Filter/RS256、模拟 JDBC 测试通过；真实浏览器另验证 HTTP 状态与公开/管理字段隔离 |
| 管理页恢复操作 | 重新打开既有库存页自动读取完整数据和版本，刷新可更新；不要求用户手填版本 | `InventoryView.vue` 绑定管理 GET 和 readonly 版本，真实重新加载后读取版本 0 并调整成功；查询后输入框可操作的 ARIA 问题已修复并回归通过。Product 可选信息隔离由单测覆盖 |
| 版本竞争 | 读后并发变更导致 409；刷新取得新版本后让管理员重新确认；未知写入仍重放原键/原请求 | 真实版本 1→并发版本 2→旧页面 409→只读刷新 2→管理员再次确认 3 通过；原始未知请求锁定/刷新恢复、防旧响应覆盖与异常成功回执由客户端单测覆盖，不冒充故障集成实测 |
| API/数据库影响 | 兼容新增 ADMIN 只读公开 API；原公开/内部契约、六边界、数据库结构及状态机不变 | 静态复核与合同一致，复用已有表/DTO/授权规则；未见本轮数据库迁移或库存状态机修改 |

这项补齐只解决管理员库存读取。它不自动补齐管理员用户列表、全状态商品列表、库存列表/调整台账查询、全局订单管理或异常监控。

## 异常检测课题追踪矩阵

| 需求/交付 | 当前可见证据 | 判定 |
| --- | --- | --- |
| R-00/U-01 六业务进程 | 六 Boot 模块、六数据库配置、既有六 JVM 实测 | 六真实业务服务已实现；原生进程方式已有证据，Compose 未交付 |
| R-01 实时指标和新增日志采集 | 六服务均有 Actuator 依赖，但 application.yml 只 exposure `health`；没有 Prometheus registry/抓取配置。RequestLog 受 `app.request-logging.enabled=true` 开关控制，记录文本键值 | 部分基础：健康及关联日志已有；Prometheus 采集和统一 JSON 增量采集未实现 |
| R-02 时间/去重/错误映射/缺失填补 | 业务 UTC/JDBC 时间修复已有测试；Errors/RequestLog 有 requestId/traceId 基础 | 部分基础：采集偏移、轮转、去重、窗口均值/前值填补和 is_missing 流水线未实现；业务时区正确不等于采集预处理完成 |
| R-03 Rules 检测 | DETECTION_DESIGN 中阈值与窗口方案；无检测器代码 | 未实现 |
| R-04 滑动窗口统计基线 | 文档规划 Z-Score/MAD 与故障污染防护 | 未实现 |
| R-05 Isolation Forest | 文档规划特征、正常训练、模型版本、分数方向；无 Python 依赖锁、训练/预测/模型文件 | 未实现 |
| R-06 归一化、融合与严格 >0.7 | 文档有 [0,1]、融合权重示意和严格阈值要求 | 未实现；无边界测试或真实分数 |
| R-07 告警关联与初步定位 | 业务 HTTP 依赖关系与 traceparent 关联日志存在；无告警关联器或定位结果 | 未实现检测功能。业务调用链设计不能替代关联算法 |
| R-08 监控总览/告警列表/详情/过滤/状态 | 当前 router 只有业务商店与管理页，未见 `/monitor` 页面或告警客户端 | 未实现。业务订单筛选与商品后台不属于该需求 |
| R-09 SQLite 结果持久化 | DATA_MODEL 有检测库设计；`detection-platform/` 仅 `.gitkeep` | 未实现；业务 MySQL 不能替代要求的告警 SQLite |
| R-10 每日模型更新 | 文档定义最近一天正常数据、线下训练/在线预测及回滚 | 未实现；无训练任务、正常筛选证据或版本回滚验证 |
| R-11 20–30 次标注注入与评价 | `scripts/smoke-six-services.py` 有真实故障验证支持；既有报告记录 6 个有界恢复场景，但无检测模型/结果 | 部分测试基础。不是 20–30 次检测评价语料；无 Precision/Recall/延迟/误报率，不报告虚构分数 |
| R-12 技术栈评分口径 | Java/MySQL/Vue 已实现；ELK/EFK、Prometheus、SQLite、PyTorch/TensorFlow 的课题口径见 ADR-003 | 仍待落实/确认；不能把未实现技术自行声明为免做 |
| R-13 采集→检测→关联→持久化→展示 | 目前只有业务链和测试脚本，没有该完整检测流水线 | 未实现。邮件是可选项，未实现不等于核心流程完成 |
| R-14/D-05 延迟、错误、CPU 等受控故障 | 已有本机测试代理延迟、特定保存回滚、停止测试 JVM 的场景；本轮没有执行新注入 | 部分。没有完整 CPU/资源/日志采集与检测定位实验矩阵 |
| D-04 OTel/Jaeger（可选增强） | traceparent 透传与文本 traceId；没有 Java Agent/OTLP/Jaeger 配置或 Span 证据 | 未实现分布式追踪增强；已有日志关联不得称为 Jaeger 链路 |

目录检查：`detection-platform/`、`infrastructure/`、`experiments/`、`business-system/` 当前各只有 `.gitkeep`。仓库源文件搜索未见 Flask 应用、collector、Rules/Statistics/Isolation Forest 实现、SQLite 告警读写、Prometheus 抓取配置、OTel/Jaeger 配置、Dockerfile 或 Compose 文件。这里的“未见”限定当前工作区，不推断其他仓库或用户机器上不存在相关系统。

## 测试与交付证据边界

| 证据来源 | 已记录/已存在 | 不能推出的结论 |
| --- | --- | --- |
| [backend-review-2026-11-02.md](backend-review-2026-11-02.md) | 记录 Maven 90 项通过，其中 29 项真实 MySQL；六 JVM 22 组/470 次 HTTP、6 个有界恢复场景 | 这些是 11-02 的执行证据，不是本轮新 API 的回归；没有覆盖全部 B-RACE、真实 15 分钟截止竞争或生产压测 |
| [frontend-2026-11-03.md](frontend-2026-11-03.md) | 记录 26 客户端单元测试、lint/build、真实浏览器 2 组（0 跳过），商品→库存→下单→支付/取消与角色控制 | 用的是当时既有接口/JAR；不能覆盖后来新增管理员库存读取，也不是监控页面验收 |
| 各 `*MysqlTest.java` | 六服务有环境变量条件 `@EnabledIfEnvironmentVariable`；Inventory/Order/Payment 有真实 DB 并发、栅栏和恢复测试 | 未设置对应 `*_IT_DB_URL` 等环境变量时可跳过。默认 Maven 成功不等于所有持久化测试通过 |
| `frontend/tests/e2e/commerce.spec.ts` | 双登录与移动布局测试；真实业务测试使用独立浏览器上下文和真实 HTTP，无业务路由 mock | 无运行时管理员凭据时业务用例 `test.skip`；不能以“测试进程 exit 0”忽略跳过计数 |
| `scripts/test-frontend.py` | 真实六 JVM、现有 MySQL、Vite preview/开发模式、Edge 测试、脱敏证据；只清理本轮进程，不重置数据库 | 原生本机运行不等于 Docker/Compose 或生产服务器部署；测试会保留合成业务记录 |
| 前端 Vitest | API 回执、幂等恢复、身份隔离、金额和超时逻辑；使用受控 fetch 响应 | 证明客户端处理，不证明真实跨服务故障都被浏览器触发并恢复 |
| 构建产物 `dist/` | 静态 SPA 可构建；Vite 配有本机同源 API 代理 | 生产 HTTPS、静态托管、history fallback、反向代理超时/头保留和运维交付没有完整部署验证；Vite preview 不是生产托管方案 |

独立 OpenAPI 文件尚未实现；目前合同为 Markdown、提供者/消费者测试与 HTTP 证据。端到端自动化为本机脚本，未发现已交付的持续集成流水线。前端公共 Element Plus 分块的体积警告、浏览器覆盖和性能基准限制见既有前端报告。

## 可执行缺口与优先级

1. **本轮管理员库存读取缺口已关闭。** 真实浏览器从“已有库存、重新打开页面”读取新 GET 与自动 version，并通过 401/403/404/400、公开 DTO 隔离、并发冲突刷新及支付/取消后的数量版本检查。Product 不可用时的隔离由后端无远程调用测试与前端受控失败测试证明；没有声称实际停止 Product 的故障实验已运行。
2. **管理检索能力仍不完整。** 若目标是日常后台管理，应另立小任务设计 ADMIN 用户分页/详情（返回脱敏 User 与 version），以及商品全状态分页；当前源码清楚地只提供用户状态写入和公开 ON_SALE 列表。不要在浏览器使用服务凭据读取 `/internal` 来绕过缺失 API。
3. **课题主线下一阶段是可观测性。** 先让六服务导出真实且有界标签的 Prometheus 指标，完成一次抓取与服务停止的 missing 信号验证，再做日志预处理、检测、SQLite/Flask 和监控 UI。当前没有足够数据支持训练或宣称检测准确率。
4. **交付验证还需要完整化。** 将真实截止竞争、全部 B-RACE 切点、干净环境启动、独立 OpenAPI 与最终部署分成后续任务，不能由当前支付成功的一条主路径替代。

当前只读审计未确认新的、已复现的生产缺陷；以上明确区分能力缺口、已知设计限制和未验证风险。不能据此得出“系统没有 bug”或“可直接生产使用”。

## 本次审计操作与实际执行记录

本审计实际执行了源码/文档读取与 `rg` 搜索，例如：

```powershell
rg --files -uu detection-platform infrastructure experiments business-system
rg -n 'Mapping|admin' user-service/src/main/java/local/ms/user/Users.java product-service/src/main/java/local/ms/product/Products.java inventory-service/src/main/java/local/ms/inventory/Inventory.java
rg -n 'CREATE TABLE|UNIQUE|FOREIGN KEY' user-service product-service inventory-service cart-service order-service payment-service -g '*.sql'
rg -n 'EnabledIf|IT_DB_URL' user-service/src/test product-service/src/test inventory-service/src/test cart-service/src/test order-service/src/test payment-service/src/test -g '*.java'
```

本审计修改了本报告及 REQUIREMENTS/ROADMAP 的当前状态摘要，将“Vue 尚未完成”纠正为“业务 Vue 已实现，异常监控 Vue 未实现”，保留历史阶段证据。未改源码、API、数据库或原始任务书。

主智能体完成的本轮验证：

| 实际命令 | 结果 |
| --- | --- |
| `mvnw.cmd -B -ntp -pl inventory-service -am verify`，启用现有库 `INVENTORY_IT_DB_*` | exit 0，37 项通过（含 8 项真实 MySQL），0 失败/错误/跳过 |
| Node 24 下 `npm.cmd run lint`、`npm.cmd test`、`npm.cmd run build` | 均 exit 0；6 文件/38 项客户端测试通过，无跳过 |
| `python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe` | 最终 exit 0，真实六 JVM/MySQL/Edge 的 2 组通过、0 跳过，20.3 秒 |
| `git -c core.autocrlf=false diff --check` | exit 0 |

最终证据为 `.local/phase1c-20261103T110425Z-2e934a/`，完整命令环境、修改文件、首次 ARIA 失败及修复、库存版本轨迹见 [库存验收](inventory-admin-2026-11-03.md)。这关闭了本轮库存读取缺口，没有关闭上表中的用户/商品管理检索、可观测性、检测、监控 UI 或部署缺口。
