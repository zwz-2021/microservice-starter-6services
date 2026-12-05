# 六 Schema 数据模型与迁移计划

## 2026-12-05 Phase 3.7 模型文件与采集元数据

本轮没有业务表、Flyway、日志 SQLite 或告警 SQLite schema 迁移。六服务仍各自持有业务数据；检测模型与采集协议保存在忽略的本地文件目录，不能加载外部任意 joblib。单日运行创建独立新卷，不复用或重置此前业务实验卷。

| 本地文件 | 所有权与约束 |
|---|---|
| `protocol.json`、负载标签中的 `protocolSha256`/`role` | 本次采集协议，采前冻结拟合、校准、发布验证、测试四角色及负载步骤；封包核对原协议摘要和实际步骤，日更入口拒绝与负载角色重叠却被重新分配的切分，`excluded` 可显式排除数据。旧归档没有该协议字段时保持既有读法。 |
| 日更目录的 `update-plan.json`、`archive-locations.json` | 固定更新时点、角色边界、原始归档摘要与位置；同一目录不能换输入。各服务的 `coverage.json` 保存独立数量缺口和排除原因。 |
| `<service>/candidate/{model.joblib,model.json,report.json,split-plan.json}` | 各服务独立的候选工件。`model.json.metadata` 保存 `service`、`usage=daily_candidate`、`updateAsOfUtc`、`trainingDataEndUtc`；末项必须等于真实入选拟合窗的最大结束时间。报告保留角色、支持区间、负载、向量及评分。 |
| 注册表 `<service>/versions/<version>/` | 四份候选文件组成一个不可变版本，版本号由文件摘要集合计算；服务、模型摘要、切分摘要、依赖、特征顺序与校准必须相互匹配。 |
| 注册表 `<service>/active.json` | 同时保存 `active` 和 `previous`，发布与回滚在服务级写锁内原子替换整份指针，不逐文件切换参数；失败保留旧指针。 |
| 注册表 `<service>/shadows/<version>.json` | 冻结发布验证段的重算分数、正常负载覆盖、固定门槛及旧版对照；发布重新核验该记录，不能只修改 `passed` 字段取得准入。 |

旧 Product 模型仍可由默认 `load_model` 读取，旧离线工件不会因读取而自动升级为可发布日更候选。窗口或模型失效仅影响 IF 分数，不删除、恢复或关闭现有规则告警。真实采集与运行目录约定见 [单日采集说明](SIX_SERVICE_ONE_DAY.md)。

## 2026-11-03 本地导入用户主键

本地测试账号可令 users.id=username，普通注册仍生成 UUID。既有 users.id 与各服务 user_id/actor_id 等 CHAR(36) 字段可以容纳3–32位规范账号；不新增列、不修改 Flyway 迁移，不改变 schema 所有权。API/JWT 层区分用户身份 ID 与其他资源 UUID，所有权比较不做模糊匹配。密码仅为 BCrypt hash。

重建必须在业务进程停止时先逐 schema 备份；用户已授权的删除与其他交易数据删除范围单独确认。全部交易清理获得授权后，按本库外键依赖删除业务表及原幂等记录，保留 flyway_schema_history。User 导入1管理员+50普通用户；Product 通过 API 创建50条完整商品；Inventory 通过 API 建立对应50条库存和 INITIAL 台账，可售数量来自本地清单，预留/已售/version初值0。具体账号及本次合成数据清单不写入版本库。

## 2026-11-03 管理员库存详情读取

新增管理只读 HTTP 查询使用现有 `ms_inventory.stocks` 的 product_id、available_qty、reserved_qty、sold_qty、version、updated_at，一次读取同一行并返回完整 Stock DTO。version 仍是既有 CAS 版本，不以 updated_at 或客户端输入代替；GET 不加行写锁、不改变数量/版本/时间，不写 stock_adjustments 或 api_dedup，也不读取 Product 库。

没有新增表、字段、索引、权限、Schema 或 Flyway 迁移；公开库存接口继续筛掉 reservedQty/soldQty/version。调整、预留、确认、释放仍由原事务更新库存并递增 version。本次测试只新增独立合成业务记录，禁止重置已有数据库。

## 2026-10-23 Order/Payment 实施补充

新增 ms_order（orders、order_items、order_operations、coordination_tasks）和 ms_payment（payments、api_dedup），各自 Flyway V1/V2 与 history。沿用下文所有权、业务唯一键、固定快照与终态栅栏；只允许本服务 SQL。新增 order_app/order_migrate/payment_app/payment_migrate，自库运行 DML 与迁移 DDL/DML 分离，root 仅通过临时环境用于增量 bootstrap，不保存到配置/日志。

Order 创建意图先提交；快照/金额和下一任务同事务，库存写成功后本地失败不会丢失恢复地址。任务保留固定 payload/hash、重试时间、租约及错误，凭据从运行环境装配，不写入业务表。Payment 同 orderId 唯一，金额/币种/键/指纹不可替换；关闭空订单产生可持久重放的 CLOSED 栅栏，禁止迟到创建。数据与幂等记录长期保留，脚本不 DROP/reset 既有库。

## 2026-10-23 Inventory/Cart 实施补充

按下文既定模型新增 ms_inventory（stocks、stock_adjustments、reservations、reservation_items、api_dedup）与 ms_cart（carts、cart_items、api_dedup、checkout_cleanups），分别 V1/V2 和各自 flyway_schema_history。运行 inventory_app/cart_app 仅本库 DML，inventory_migrate/cart_migrate 仅各自库 DDL/DML；不修改 ms_user/ms_product 迁移及既有数据，不跨库 SQL。

新服务命令幂等表同 User/Product 保留 response_status 与首次业务响应。库存管理台账/数量、预留头/明细/三种库存量在本地事务内提交；购物车变更/版本/条目revision/清理记录同事务。仅追加新 schema/账号，不重置数据库。开发配置脚本在执行非原子 DDL 之前保存随机凭据，失败保留现场，不 DROP/覆盖既有对象。

`checkout_cleanups.resulting_cart_version` 在同事务内的初始占位记录允许 NULL，只有计算并保存完整结果后才提交，以 orderId 唯一键串行清理；没有对外可见的未完成记录。stocks 的 available+reserved+sold 另有合计不超过 10^12 的 CHECK。

## 2026-10-15 User/Product 实施补充

用户授权在现有本机3306/MySQL8.0.44新建ms_user/ms_product，分别使用user_app/user_migrate、product_app/product_migrate（均host=127.0.0.1），密码各自随机生成。两份既有V1/V2未修改，已真实迁移与验证CHECK/权限；users当前仅初始化管理员，products/api_dedup无测试数据。既有其他Schema、账号和root密码保持原状，详情见 [LOCAL_DEVELOPMENT](LOCAL_DEVELOPMENT.md)。

本次创建 ms_user.users、ms_product.products 及各自 api_dedup 的 V1/V2 Flyway 迁移。api_dedup 使用联合主键 (actor_id,action,idempotency_key)，另存 response_status；命令先插入幂等占位，再同事务写资源/结果，事务失败整体回滚，并发唯一冲突后在新事务读取已提交结果。业务更新采用 expectedVersion 条件 SQL。BCrypt 固定强度 12。JDBC 运行账号仅自库 DML，迁移凭据单独注入；不使用跨库 SQL 或自动建表。所有时间以 UTC 保存/输出。

以下主体源自 2026-10-11 Phase 0 设计；六 Schema 的实现与运行证据按阶段记录于 TASK_LOG。与 [API_CONTRACT](API_CONTRACT.md)、[ARCHITECTURE](ARCHITECTURE.md) 配套，不能用 H2 代替 MySQL 锁/约束结论。

## 通用规则

六 Schema：ms_user/ms_product/ms_inventory/ms_cart/ms_order/ms_payment。分别六个运行账号，只授予自库 DML；六个迁移账号仅自库 DDL/DML，禁止跨库读取、外键、JOIN 和直接更新。账号/Schema 初始化由一次基础设施 bootstrap 创建，密钥仅 ignored env/secret，不用共享 root 或旧 `.env.example` 的共享 local_dev 账号。检测 SQLite 不访问这些库。

MySQL 8.4 候选，InnoDB、utf8mb4；ID `CHAR(36)` ASCII binary 比较，username 规范小写且唯一。所有必填列 NOT NULL；可空列下文列明。金额 DECIMAL(14,2)，Product 单价 DECIMAL(8,2)，币种 CHAR(3) CHECK='CNY'；价格>0，总额>0，支付栅栏金额可空。数量 INT（不依赖 unsigned 静默截断），CHECK 范围；累计库存/版本 BIGINT，库存 0..10^12、版本 0..9007199254740991。UTC `DATETIME(6)`，连接/服务使用 UTC；时间列 updated_at 不作为唯一版本，version 是 CAS 依据。状态 VARCHAR(32)+CHECK 枚举，不使用难扩展的 MySQL ENUM。每个 Schema 独立 flyway_schema_history。

事务使用 READ COMMITTED；对 Cart/Product 批量快照需要同事务一致性读/行锁，快照读期间无 HTTP。库存预留头/库存行锁序必须一致，SQL 锁等待预算 1s；完整事务 2s。不跨服务持锁。所有金额乘数量及求和检查溢出；sum 明细金额=订单总金额的跨行约束由应用事务和集成测试保证，不能声称 CHECK 可以访问别表。通用 api_dedup.resource_id 可空（虚拟空购物车的无变化命令），result_json 只含脱敏业务结果，不能存认证响应。

## User 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| users | id PK, username VARCHAR(32), password_hash VARCHAR(100), status, roles VARCHAR(32), version, created_at, updated_at | UNIQUE(username)，status ACTIVE/DISABLED，roles USER/ADMIN；password_hash 仅 BCrypt；版本非负 |
| api_dedup | actor_id, action, idempotency_key, request_hash CHAR(64), resource_id, result_json, created_at | UNIQUE(actor_id,action,idempotency_key)，只用于管理状态变更，不存密码/token |

注册靠 username 唯一索引解决并发，不存注册/登录明文请求或登录响应。管理员初始化首版为本地专用、幂等初始化流程，不能固定已知密码或公开角色写入。userId 供其他服务保存的是外部 ID，不建跨库 FK。

## Product 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| products | id PK, name VARCHAR(120), description VARCHAR(2000), unit_price DECIMAL(8,2), currency, status, version, created_at, updated_at | price 0.01..999999.99；DRAFT/ON_SALE/OFF_SALE；INDEX(status,id) |
| api_dedup | actor_id, action(含资源路径), idempotency_key, request_hash, resource_id, result_json, created_at | UNIQUE(actor_id,action,idempotency_key) |

商品不物理删除、不重用 ID。更新用 expectedVersion CAS；创建/修改与幂等记录同事务。库存初始化不与商品创建做共享事务。

## Inventory 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| stocks | product_id PK, available_qty, reserved_qty, sold_qty, version, created_at, updated_at | 三量非负且≤10^12；version 非负；product_id 外部 ID 无跨库 FK |
| stock_adjustments | id PK, product_id FK→stocks, actor_id, kind, request_key, request_hash, delta BIGINT, reason VARCHAR(200), created_at | UNIQUE(actor_id,product_id,kind,request_key)，INDEX(product_id,created_at)；INITIAL允许零，ADJUSTMENT要求非零 |
| reservations | id PK, order_id, reserve_key nullable, reserve_request_hash nullable, status, expires_at nullable, terminal_reason nullable, version, created_at, updated_at | UNIQUE(order_id)，UNIQUE(reserve_key)；status RESERVED/CONFIRMED/RELEASED/EXPIRED；INDEX(status,expires_at) |
| reservation_items | reservation_id FK→reservations, product_id FK→stocks, quantity | PK(reservation_id,product_id)，qty 1..999；只在 RESERVED 创建时一次写入 |
| api_dedup | actor_id, action(含资源路径), idempotency_key, request_hash, resource_id, result_json, created_at | UNIQUE(actor_id,action,idempotency_key)，覆盖管理初始化/调整与 confirm/release |

stock_adjustments 增加 kind INITIAL/ADJUSTMENT；INITIAL delta=initialQty≥0，ADJUSTMENT delta≠0。台账与可售量更新同事务；不修改预留和已售数量。库存守恒：initialQty+Σadjustment delta = available+reserved+sold。累计上限及每次调整后非负由 CHECK 和事务校验。没有独立退款扣减 sold。

reservations 对 orderId 唯一：预留头先插入/锁，冲突重读；固定请求指纹含 orderId、排序 items、expiresAt，不包括随机幂等键。同 orderId 异 items/期限 409；重放同请求返回原状态。release 先到则插入 RELEASED/EXPIRED 栅栏，reserve_key/hash/expires_at=null，无 items，禁止随后 reserve。真正预留需这些字段非空；终态也保留原明细供审计。expiresAt 只为到期扫描提示，Inventory 不自动释放。确认/释放按头锁→按 productId 升序库存锁→一次提交，任意项失败整批回滚。

## Cart 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| carts | id PK, user_id, version, created_at, updated_at | UNIQUE(user_id)；userId 外部 ID |
| cart_items | cart_id FK→carts, product_id, quantity, item_revision, updated_at | PK(cart_id,product_id)，qty 1..999；外部商品 ID 无 FK |
| api_dedup | actor_id, action(含资源路径), idempotency_key, request_hash, resource_id, result_json, created_at | UNIQUE(actor_id,action,idempotency_key)，增删改与幂等记录同事务 |
| checkout_cleanups | order_id PK, user_id, request_hash, removed_json, skipped_json, resulting_cart_version, created_at | orderId 唯一，重放返回已存清理结果 |

每次变更锁 carts 头、检查 expectedVersion，原子修改项和 cart.version。item_revision 使用本次新 cart.version，删除重加也递增，防 ABA；最多 100 项在同头锁内检查。首次创建竞争由 user_id 唯一索引处理，虚拟空车 version=0。远程商品校验在事务之前，进入本地事务再次核版本；不承诺上下架与 Cart 更新跨库原子。

snapshot 在一次本地锁定/一致性读读取 version+items；不保存永久跨服务锁。cleanup 逐项比较 quantity/revision，匹配才删除；所有比较/删项/结果记录/一次版本递增在同事务，无匹配则不增版本。orderId 重放不再清理新增内容。

## Order 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| orders | id PK, user_id, create_key, create_request_hash, cart_version, creation_deadline, snapshot_frozen_at nullable, status, total_amount nullable, currency nullable, reservation_id nullable, reservation_status, payment_id nullable, payment_status, expires_at nullable, failure_code nullable, compensation_target nullable, manual_review_required BOOL, version, created_at, updated_at | UNIQUE(user_id,create_key)；INDEX(user_id,created_at,id)，INDEX(status,expires_at)，INDEX(status,creation_deadline) |
| order_items | order_id FK→orders, product_id, product_name_snapshot VARCHAR(120), product_version, unit_price_snapshot DECIMAL(8,2), quantity, line_amount DECIMAL(14,2), cart_item_revision | PK(order_id,product_id)；qty 1..999；line_amount=unit_price_snapshot*quantity |
| order_operations | id PK, order_id FK→orders, user_id, action, operation_key, request_hash, result_code nullable, created_at | UNIQUE(user_id,order_id,action,operation_key)，action PAY/CANCEL；同键重放指向同订单 |
| coordination_tasks | id PK, order_id FK→orders, action, payload_json, request_hash, status, attempts, next_attempt_at, lease_until nullable, last_error_code nullable, created_at, updated_at | UNIQUE(order_id,action)；INDEX(status,next_attempt_at,lease_until)，attempts≥0 |

CREATING 可无明细/金额/币种/期限；只有固化快照后才能远程 reserve。CHECK 要求 snapshot_frozen_at 非空时 amount/currency/expiresAt 非空；正常 PENDING_PAYMENT/PAYING/PAYMENT_RECONCILING/STOCK_CONFIRMING/PAID 必须有已固化快照。补偿/CREATE_FAILED 可尚无快照。正常总额、币种与所有明细不允许更新。reservationId/paymentId 是远程引用无 FK；状态字段是最近核实的观察，UNKNOWN 不伪装终态。

订单状态枚举与转换见 ARCHITECTURE，compensation_target 仅 CREATE_FAILED/CANCELLED/EXPIRED/PAYMENT_FAILED 或 null。任务 action 为 BUILD_SNAPSHOT/RESERVE/SUBMIT_PAYMENT/QUERY_PAYMENT/CLOSE_PAYMENT/CONFIRM_STOCK/RELEASE_STOCK/CLEANUP_CART，按状态串行推进；固定 payload 不含用户 JWT/服务凭据，执行时从环境装配服务身份。意图/操作/下一任务与状态同事务提交，远程执行后 CAS 应用结果；失租约执行者结果不能覆盖更高版本。

任务状态 PENDING/RUNNING/DONE，租约过期可重新取；退避/扫描/人工关注见 ARCHITECTURE。每项 action 唯一确保恢复不新增另一支付；重置任务需保持请求指纹和已存资源 ID。清理任务仅 PAID 后创建。协调任务与终态订单长期保留；未来清理必须先定义旧键拒绝机制和归档，不直接删除幂等记录。

QUERY_PAYMENT 得到 PROCESSING/暂时404时 RUNNING→PENDING 并设置下次查询，不能标 DONE 后丢失对账；只有获得终态并持久化下一步才能 DONE。CLOSE_PAYMENT/CONFIRM_STOCK/RELEASE_STOCK 也须核实结果后 DONE。补偿目标首次写入后不被其他原因覆盖，SUCCESS 的转换优先；所有任务响应在 Order 本地状态/CAS 条件下应用。

## Payment 所有表

| 表 | 核心列 | 唯一/检查/索引 |
|---|---|---|
| payments | id PK, order_id, idempotency_key nullable, request_hash nullable, amount nullable, currency nullable, status, simulation_version nullable, planned_outcome nullable, resolve_at nullable, failure_code nullable, closed_reason nullable, version, created_at, updated_at | UNIQUE(order_id)，UNIQUE(idempotency_key)；INDEX(status,resolve_at)；status PROCESSING/SUCCESS/FAILED/CLOSED |
| api_dedup | actor_id, action(含资源路径), idempotency_key, request_hash, resource_id, result_json, created_at | UNIQUE(actor_id,action,idempotency_key)，记录 close 操作；create 使用 payments 业务唯一键 |

普通记录 amount/currency/key/hash/simulation_version/planned_outcome/resolve_at 非空且 amount>0；planned_outcome 只 SUCCESS/FAILED。未支付 close 建 CLOSED 栅栏，上述字段允许 null；已存在记录关闭仍保留金额和计划。CHECK 约束“status≠CLOSED 时这些字段非空”。close/create/settle 按 orderId 同行锁，未建时唯一插入竞争后重读；Payment 终态只 SUCCESS/FAILED/CLOSED，不保存永久 UNKNOWN，不保存支付卡号或随机重新采样结果。

支付金额与 Order 一致性由认证 Order 固定请求、Payment 同订单指纹比较和集成测试保障，不能靠跨 Schema CHECK；数据库仅允许正金额/CNY及本地状态约束。

## SQLite 检测数据边界

Phase 2 日志采集器独占一个本地 SQLite 文件。每个文件来源的读取游标和该段新解析的 `log_events` 在同一事务提交。事件保留服务、UTC 时间、级别、错误类别及请求关联字段，原始行和后台自由文本不入库。六个业务 Schema、日志采集库和规则告警库各自独立。

Phase 3.1 将采集库升级为 `user_version=2`。采集器核对库标识和已绑定的日志目录后，在事务内向 v1 库新增两张表，保留事件、索引及文件游标。升级前的轮次没有质量记录。v1 采集器只识别旧版本，升级后的库须用新版采集器续读。

| 表 | 键及用途 |
|---|---|
| `log_collection_rounds` | `id` 为主键，`observed_at` 为有索引的九位 UTC 轮次时间。开始扫描前先登记轮次，保留进程中断的证据。 |
| `log_source_quality` | 主键 `(round_id, service)`，`round_id` 引用轮次表。保存 `inserted, rejected, missing, deferred, discontinuities, error`。来源出错且未能盘点时，`missing` 可为 null。 |

每个服务的质量、入库事件和游标在同一事务提交。读文件失败会回滚读取进度，并记录该轮错误；数据库写入失败则该服务整笔回滚。分窗器以只读连接计算结果。旧版事件和游标不能补作历史质量证据。

Phase 3.3 的可回放样本使用独立文件包，日志库保持 v2。清单以 `runId` 标识采集批次，样本以 `(runId, service.name, evaluation_time)` 标识窗口。原始观测先写入 JSONL，每轮刷新；封包后通过 SHA-256 和离线重算验证压缩的证据与特征。批次结构及字段见[观测契约](OBSERVABILITY.md#连续特征采集与离线回放)。

### 规则告警结果库

Phase 3.4 首次打开空文件时创建 `application_id=0x414C5254`、`user_version=1` 的 SQLite 结果库。写入器先核对库标识与版本，日志库 v1/v2、已有其他表的文件以及未知版本都会被拒绝。首次部署直接创建独立文件。

| 表 | 已持久化的内容 |
|---|---|
| `alerts` | `id` 标识一次事件。`service, rule_id, rule_version` 标识对象及规则。`first_breach_at, fired_at, recovered_at` 分别为首次满足条件、确认开启、确认恢复的 UTC Unix 秒。`recovered_at IS NULL` 表示活动中。`trigger_value, threshold, recovery_threshold, recovery_value, score_at_open` 保留判定数值。 |
| `rule_states` | 主键 `(service, rule_id)`。保存版本、阶段、连续计时起点、上次求值和观测时间、最近有效求值、中断时刻、最近窗口末端及质量原因。HTTP 两条规则另存指标和请求量的最近源时间，防止跨批次重复使用同一次抓取。`open_alert_id` 外键在 FIRING/RECOVERING 阶段指向原事件。 |

`alerts.trigger_evidence` 与 `recovery_evidence` 的 JSON 包含原始证据文件名、`runId`、`queryUtc`、`service.name`、窗口两端和特征名，可定位同轮抓取、指标来源时刻与日志质量。每个环境内，同服务同规则最多有一条未恢复事件，由部分唯一索引保证。按服务和开启时刻查询使用 `(service, fired_at)` 索引。单个服务窗内，五条规则的进度与事件在一个写事务提交。SQLite 写入或提交失败时可用原输入重试。事件关联与人工处置在后续阶段建模。

## 六服务迁移与兼容计划

| Schema | 服务内迁移目录 | V1__core.sql | V2（Order 为 V2__coordination.sql，其余为 V2__idempotency.sql） |
|---|---|---|---|
| ms_user | user-service/src/main/resources/db/migration | users 及基础约束 | api_dedup |
| ms_product | product-service/src/main/resources/db/migration | products 及状态/价格约束 | api_dedup |
| ms_inventory | inventory-service/src/main/resources/db/migration | stocks/stock_adjustments/reservations/reservation_items | api_dedup |
| ms_cart | cart-service/src/main/resources/db/migration | carts/cart_items | api_dedup/checkout_cleanups |
| ms_order | order-service/src/main/resources/db/migration | orders/order_items | order_operations/coordination_tasks |
| ms_payment | payment-service/src/main/resources/db/migration | payments | api_dedup |

首版一次上线须同时应用 V1/V2，不能迁移半套就启业务。选 Flyway（core+flyway-mysql，BOM 管理版本）；当前用 JDBC 与 Flyway validate，不自动 update，不用业务程序 root 建库。实际迁移用专用账号；运行凭据不能访问他库。验收目标包括空库升级、同版本重启校验、V1→V2、错误 checksum 启动拒绝和他库访问被拒；具体哪些已运行以对应阶段证据为准，不把目标视为结果。

后续只追加版本化迁移，不改已应用脚本；先加可空/默认字段和索引，分批回填，验证，再升级读写、最后下一版本约束收紧/删除。增加状态先升级消费者，再允许写新状态；不同历史模板数据库不可擅自混用。回滚通过已备份数据+前向修复或已验证兼容的旧应用，不依赖自动逆向 DDL；不得自动 clean、baseline 未知库、reset 或删除数据卷。MySQL DDL 失败不能假定整体事务回滚，先在独立测试库演练并记录恢复方案。本段为迁移扩展原则；当前实际建库、迁移及保留的测试数据以分阶段 TASK_LOG 为准。
## 2026-11-02 UTC 与恢复扫描复核

本次不新增表、字段、索引或 Flyway 迁移，不改变六 Schema 的所有权与权限。MySQL `DATETIME(6)` 按 UTC 存储；Java 采用 JDBC 4.2 `LocalDateTime` 读写后显式关联 UTC，避免 `Timestamp` 被连接时区/JVM 默认时区重复转换。恢复扫描使用现有 deadline、next_attempt_at、lease_until 作为到期优先顺序。已有数据与幂等回执原样保留；如先前曾在非 UTC JVM 下写入预留，须另行只读核对历史记录，不能无依据批量平移。
