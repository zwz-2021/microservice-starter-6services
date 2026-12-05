# 六业务微服务与独立检测平台架构

## 2026-12-05 Phase 3.7 六服务日更与单日采集

六个业务服务和各自 MySQL 所有权保持不变。检测端复用既有四维特征、采集归档和锁定的 Python 依赖，以 `six_service_update.py` 为六服务分别审计和训练候选；`product_if_data.py`、`product_if_model.py`、`product_if_train.py` 增加服务参数，原 Product 调用继续兼容。拟合、校准和发布验证均受最近 24 小时、完整 120 秒支持区间和至少 180 秒标签成熟约束，逐服务至少需要 256/100/100 个不重叠块，并有独立测试窗。某服务样本不足或失败不授权其他服务共用其模型，也不降低该服务门槛。

`if_registry.py` 在忽略的本地目录保存服务专属不可变模型版本。模型、特征定义、校准参数、切分和报告作为同一个工件校验；活动与上一版本由一个 `active.json` 原子替换。发布前重算冻结 `release_validation` 的影子评分，与仍有效的旧版对相同输入比较；最终测试评分不参与发布准入。注册表采用预先固定的 `six_service_if_release_v1` 工程门槛，详情见 [IF 设计](ISOLATION_FOREST_DESIGN.md#8-模型更新与失效处理)。超过实际拟合末窗 48 小时、兼容性或完整性失败时停止正式 IF 评分，显示 `rules_only`；回滚也不能恢复过期版本。

`if_stream.py` 连续读取六服务采集文件，只构建特征和预测，可同时输出活动与指定影子版本。它不训练、不发布、不写告警，IF 告警持续性、融合和监控查询仍由后续阶段接入。受控组件测试已经覆盖成功发布、拒绝及回滚；这不代表真实六服务模型已发布。

为 12 月 6 日单日采集新增 `scripts/run-six-service-day.py` 与 `capture-six-service-day.py`。每次运行创建独立 Compose 项目、新卷及日志目录，九个容器仍为六业务服务、MySQL、Prometheus 和 Jaeger。先通过既有 HTTP API 完成真实登录、加购、下单、支付，再并行驱动六服务正常读取；Payment 只在本次覆盖配置中绑定 `127.0.0.1`，使用 Order 凭据读取真实持久支付，未新增公开支付接口。采前冻结四个数据角色和三档负载，逐分钟核对真实请求日志后封包；结束停止本次进程和容器，保留证据及卷，不重置既有数据。准备、运行和验收边界见 [单日采集运行说明](SIX_SERVICE_ONE_DAY.md)。

## 2026-11-03 本地测试数据与身份兼容

本地导入账号允许 id=username（规范化小写账号或11位手机号），User 继续拥有身份；JWT subject 和跨服务用户引用兼容已有 UUID 与账号型 ID，服务边界/数据库归属不变。商品、订单等资源 ID 不放宽。默认注册仍生成 UUID。短测试密码只在 User 的显式 `LOCAL_DEMO_PASSWORDS_ENABLED=true` 与 local/test profile 同时启用时用于登录/管理员初始化，公开注册保持原强度。

数据重建由离线本机维护脚本执行，分别连接六个自有 schema，不引入跨库 SQL 或服务访问其他服务表。先停止业务进程、完整备份，再按用户明确授权范围清理；保留 Flyway 历史和表结构。商品创建和库存初始化通过既有管理员 HTTP API，保证库存台账/幂等记录与业务规则一致。手机号只是本地合成账号，不验证号码归属、不发送短信；具体账号、密码和备份只保存在 ignored 本机文件。

## 2026-11-03 管理员库存查询与业务前端

Vue 业务前端已按 [FRONTEND](FRONTEND.md) 接入现有六服务，不计作业务服务，也不代替独立异常检测平台。为补齐库存管理读取链路，本次兼容新增 Inventory 的 `GET /api/admin/inventory/{productId}`：由 Inventory 自身校验 ADMIN JWT，从自库库存行读取完整数量和 version，不调用 Product、不新增数据库或基础设施。公开库存 DTO 保持不变，服务间接口和六服务职责不变。

管理员页面读取完整库存后自动携带版本调整，刷新可重取当前版本。查询只是已提交行快照，后续订单预留/确认/释放可能推进 version；既有写入事务与 CAS 继续处理并发。版本冲突先刷新并要求重新确认，未知写入保持原键及请求内容。该改动不改变订单、支付、预留状态机、补偿顺序或幂等表生命周期。

## 2026-11-02 后端复核与缺陷修复边界

本次检查既有六业务服务并修复可复现缺陷，不新增服务或基础设施。前四服务的 MySQL `DATETIME(6)` 读写统一通过 `LocalDateTime` 按 UTC 解释，避免 JDBC `Timestamp` 与 JVM 默认时区相互转换；六个 JVM 应在 UTC 和 Asia/Shanghai 下保持同一 API 时间含义。订单恢复扫描按最早到期的任务/截止时间公平取批，重试推进下一次执行时间，避免持续失败的前 50 个订单阻塞后续订单。订单、支付、库存状态转换和 close→release 顺序保持既有设计。

实际验证结果及未覆盖边界将记录于本次 validation 和 TASK_LOG，历史阶段通过不能替代本次执行。

## 2026-10-23 Phase 1-C 实施边界

Gate 1A/1B 的既有真实运行证据已核对。本次按用户授权在同一 Maven 工程新增 Order/Payment 两个独立 Boot/JDBC/Flyway 进程，达到六业务服务；沿用下文已确认的 HTTP 依赖、状态机与数据所有权，不改前四服务公开契约。新增 ms_order/ms_payment、自库 app/migrate 账号及 ignored env/IDEA 配置。没有真实资金、MQ、Kubernetes 或新的部署基础设施。

Order 在任何远程写之前提交创建意图与固定请求，通过持久任务、租约和版本 CAS 恢复。Payment 持久化本地确定性支付计划，默认 SUCCESS；延迟与 FAILED 仅显式 local/test 启动配置可用。支付超时进入对账并保留库存；取消/到期必须先核实 Payment 终态或建立关闭栅栏，再释放库存。预留成功但订单后续提交失败由原固定任务恢复，取消仍遵循 close→release。成功后 Cart cleanup 比对冻结 quantity/revision，不删除后来的编辑。

本机功能验收使用已有 MySQL、六个真实 JVM 与真实 HTTP，受控故障只影响本轮测试进程并最终恢复。实际命令、结果及尚未覆盖项以 Phase 1-C validation/TASK_LOG 为准；不以设计段落作为通过证据。Compose/OTel/检测平台仍属后续范围。

## 2026-10-23 Phase 1-B 实施边界

用户授权在同一 Maven 工程按 User/Product 模式新增 Inventory、Cart 两个独立 Boot/JDBC/Flyway 服务，业务进程达到 4/6。新增 ms_inventory/ms_cart 及各自 app/migrate 账号；默认本机端口 8083/8084。只复用协议、安全、日志工具，不共享业务表。User/Product 公开 API 保持不变；Order/Payment 仍只有设计，没有新增 Redis、Kafka 或 Docker 依赖。

Inventory 初始化与 Cart 增加商品通过 Product 真实 HTTP batch-validate，在本地事务外完成，有 500ms 连接和 2s 总预算。之后本地事务重新核版本。库存头锁与排序库存行锁保护批量原子性，release 可先建栅栏；expiresAt 不驱动自动释放。Cart 头锁串行编辑，itemRevision 使用递增 cart.version，snapshot 一致性读，cleanup 按数量和 revision 条件删除并持久去重。具体运行结果以本次 validation/TASK_LOG 为准。

## 2026-10-15 本次实施边界

本机开发部署已按用户指定落在现有127.0.0.1:3306/MySQL8.0.44，只有ms_user/ms_product，运行与迁移账号分离；两服务迁移、权限、HTTP及重启实测见 [LOCAL_DEVELOPMENT](LOCAL_DEVELOPMENT.md)。先前隔离MySQL8.4.6仍为历史验收基线，旧测试实例已清理；没有升级/重启本机数据库或引入其他服务。

用户明确以本架构及配套合同为已确认依据，授权 Phase 1-A 的 User/Product 实现。总体仍为六业务服务，本次只创建两个独立可执行 JAR、两个 Spring Boot 进程及 ms_user/ms_product。其余四服务、检测和前端保持设计状态。共享模块仅承载协议、安全与校验工具，不含业务实体或 Repository。数据库访问采用 Spring JDBC 显式 SQL 和本地事务；Flyway 迁移账号与运行账号分离。暂不引入 Compose，优先使用本机隔离测试实例验证。

以下主体源自 2026-10-11 Phase 0 设计；User/Product 在 10-15、Inventory/Cart 与 Order/Payment 在 10-23 分阶段实现。API 字段以 [API_CONTRACT](API_CONTRACT.md) 为准，持久化以 [DATA_MODEL](DATA_MODEL.md) 为准，实际运行证据见 TASK_LOG，历史“本次范围”不代表当前六服务状态。

## 服务边界与数据所有权

| 独立 Spring Boot 进程 | Schema | 业务职责 | 明确边界 |
|---|---|---|---|
| user-service | ms_user | 注册、密码校验、签发 JWT、用户状态管理 | 不保存购物车、订单、支付 |
| product-service | ms_product | 商品、CNY 价格、上下架、版本 | 不拥有库存；下架阻止新购物/订单，已保存快照不追溯修改 |
| inventory-service | ms_inventory | 可售/预留/已售量、调整台账、批量预留和终态 | 不计算价格、不认定支付结果、不擅自释放到期预留 |
| cart-service | ms_cart | 本人购物车、数量、版本、读取快照、条件清理 | 不锁库存、不把缓存价格作为交易依据 |
| order-service | ms_order | 权威商品快照、生命周期、持久化 HTTP 协调/对账/补偿 | 不直接改库存表和支付表；无跨数据库事务 |
| payment-service | ms_payment | 持久化确定性模拟支付、按订单查询、关闭栅栏 | 不接收真实资金；不接受客户端支付金额 |

可共用一个 MySQL 实例，但六套独立账号只访问各自 Schema；只有 Schema 内外键。共享库最多放协议/日志工具，不能共享 Repository/实体来读取他人表。每服务自己的可执行 JAR、镜像、配置、迁移和测试，可以在其他业务服务停止时启动；依赖不可用时返回明确错误或持久处理中状态。

## HTTP 依赖

箭头表示真实请求方向，业务路径没有 Product→Inventory 的隐式写入。

```mermaid
flowchart LR
    Client[业务客户端] --> User[user-service]
    Client --> Product[product-service]
    Client --> Cart[cart-service]
    Client --> Order[order-service]
    Client --> Inventory[inventory-service 只读]
    Cart -->|添加或增加数量校验| Product
    Inventory -->|管理端初建库存校验商品存在| Product
    Order -->|创建和支付前检查用户状态| User
    Order -->|按版本读取快照及付款后条件清理| Cart
    Order -->|批量权威价格及上架状态| Product
    Order -->|预留 查询 确认 释放| Inventory
    Order -->|创建 查询 关闭| Payment[payment-service]
```

User JWT 公钥以只读配置分发，其他服务本地验签，没有每次请求调用 User 的隐式依赖；Order 新建/新支付前额外检查 ACTIVE。对账和补偿使用服务身份，不依赖用户 token。管理端分别调用 Product 创建商品、Inventory 初始化库存；两 API 不原子，可重试初始化。Inventory→Product 仅库存首次建立校验存在，确认/释放不校验商品状态，确保下架不会阻止补偿。

## 正常业务时序

Order 首先保存创建意图，避免预留完成却没有本地恢复记录。HTTP 全部在本地数据库事务之外；每次推进以本地事务保存结果和下一任务。

```mermaid
sequenceDiagram
    actor U as 用户
    participant A as User
    participant P as Product
    participant C as Cart
    participant O as Order
    participant I as Inventory
    participant Pay as Payment
    U->>A: 注册 登录
    A-->>U: JWT
    U->>P: 浏览商品
    U->>C: 编辑本人购物车 expectedVersion
    C->>P: 校验商品
    C-->>U: cart version
    U->>O: 创建订单 cartVersion + Idempotency-Key
    O->>A: 检查 ACTIVE
    O->>O: 提交 CREATING 意图及恢复任务
    O->>C: 按 cartVersion 读取快照
    O->>P: 查询权威价格和状态
    O->>O: 固化明细 金额 截止时间 预留请求
    O->>I: 原子预留 orderId + 固定请求
    I-->>O: RESERVED
    O->>O: PENDING_PAYMENT
    O-->>U: 201 或 202 + Location
    U->>O: pay + Idempotency-Key
    O->>A: 检查 ACTIVE
    O->>O: PAYING 及固定支付请求
    O->>Pay: 创建唯一订单支付
    Pay-->>O: SUCCESS
    O->>O: STOCK_CONFIRMING
    O->>I: 确认预留
    I-->>O: CONFIRMED
    O->>O: PAID + 条件清理任务
    O->>C: 清理购买时未被再次编辑的条目
    U->>O: 查询本人订单
    O-->>U: PAID + 支付及库存状态
```

购物车不承诺跨服务价格事务。订单采用 Product 一次批量查询时的服务器价格；之后涨价/下架不改快照，首次冻结后重试不重新定价。支付截止初始为冻结快照后 15 分钟；前端显示订单最终金额。购物车版本不符时刷新并用新创建键提交。

## 支付未知与取消时序

UNKNOWN 是 Order 对远程结果的观察，不是 Payment 随机返回的数据库终态。Payment 持久状态为 PROCESSING/SUCCESS/FAILED/CLOSED。GET 404 不能证明之前 POST 不会迟到；成功持久化关闭栅栏才证明不会再成功付款。

```mermaid
sequenceDiagram
    participant O as Order
    participant Pay as Payment
    participant I as Inventory
    O->>Pay: 创建支付
    Note over O,Pay: 响应超时或丢失
    O->>O: PAYMENT_RECONCILING + 持久查询任务
    O->>Pay: 按 orderId 查询
    alt SUCCESS
        O->>O: STOCK_CONFIRMING
        O->>I: confirm 重复安全
        I-->>O: CONFIRMED
        O->>O: PAID
    else PROCESSING 或暂时不可达
        O->>O: 保留库存 定期对账
    else 用户取消或截止时间已到
        O->>Pay: close 按 orderId 关闭栅栏
        alt 已经 SUCCESS
            Pay-->>O: SUCCESS 不能关闭
            O->>I: confirm
            O->>O: 确认成功后 PAID 取消未成功
        else FAILED 或 CLOSED
            Pay-->>O: 终态 无后续成功可能
            O->>I: release 按 orderId 创建释放栅栏
            I-->>O: RELEASED 或 EXPIRED
            O->>O: CANCELLED 或 EXPIRED 或 PAYMENT_FAILED
        else close 超时
            O->>O: COMPENSATING 重试关闭 保留库存
        end
    end
```

## 状态机与持久协调

| Order 当前状态 | 事件/已核实结果 | 下一状态和动作 |
|---|---|---|
| CREATING | 固化快照/定价，预留 RESERVED | PENDING_PAYMENT |
| CREATING | 业务拒绝、创建 60 秒仍未完成、取消 | COMPENSATING；关闭支付，释放预留；最终 CREATE_FAILED/CANCELLED |
| PENDING_PAYMENT | pay 原子抢占且未到期 | PAYING；保存固定支付请求及任务，提交后调用 Payment |
| PAYING | PROCESSING/超时/5xx | PAYMENT_RECONCILING；按 orderId 查询，不生成新支付 |
| PAYING/PAYMENT_RECONCILING/COMPENSATING | Payment SUCCESS | STOCK_CONFIRMING；成功优先，不能释放 |
| STOCK_CONFIRMING | Inventory CONFIRMED | PAID；条件清理购物车作为独立任务 |
| PAYING/PAYMENT_RECONCILING | Payment FAILED | COMPENSATING，释放后 PAYMENT_FAILED |
| PENDING_PAYMENT/PAYING/PAYMENT_RECONCILING | cancel 或支付截止时间到 | COMPENSATING；保存目标 CANCELLED/EXPIRED，先 close 再 release |
| COMPENSATING | close 为 FAILED/CLOSED 且 release 已核实 | 提交记录中的目标终态 |
| 终态 | 同命令重复 | 返回已存结果；异操作 409，不逆转 |

终态为 PAID/CANCELLED/EXPIRED/PAYMENT_FAILED/CREATE_FAILED。首版每订单一个支付，FAILED 不再次付款，需新订单；PAID 不取消/退款。`manualReviewRequired` 是异常标记，不替代状态。Order 每 5 秒扫描本库到期订单和持久任务。

补偿目标在首次进入 COMPENSATING 时固定，后到取消/过期不会覆盖；仅核实支付 SUCCESS 可以转 STOCK_CONFIRMING。客户端超时重放原创建键；不同创建键可能创建同一购物车快照的不同订单，首版不做跨键去重。

任务表保存 action、固定 payload/hash、attempt、nextAttemptAt、leaseUntil、最后错误和 PENDING/RUNNING/DONE。意图与任务同事务；租约建议 30 秒，状态更新用版本 CAS，旧工作结果不能覆盖取消决定。租约过期可重取，即使旧执行者仍发 HTTP，close/release 栅栏阻止复活。失败退避 1/2/4/8/16/30 秒及少量抖动，稳定 30 秒后持久重试。超过 5 分钟标记人工关注并告警，不删除任务、不假装成功；恢复不依赖内存队列。首版单 Order 实例，租约及唯一索引仍防重复工作线程。

## 库存算法及过期策略

一次最多 100 个不同商品，每项 1–999，重复商品 ID 拒绝。先按 orderId 唯一插入/锁预留头，再按 productId 排序锁 stocks；所有项足量才一起 `available -= qty; reserved += qty` 并提交明细。任意缺货整批不动；锁等待/死锁回滚整个事务，重试保持固定 orderId/指纹。确认原子 `reserved -= qty; sold += qty`；释放原子 `reserved -= qty; available += qty`。

RESERVED→CONFIRMED/RELEASED/EXPIRED；CONFIRMED 不释放，释放后不确认。release 在尚无预留时也保存终态栅栏（无明细），阻止迟到 reserve；同 orderId 同请求复用，冲突指纹 409。

`expiresAt` 是协调截止时间，**Inventory 不按本地时钟自动释放**。到期由 Order 先关闭/核对 Payment，SUCCESS 则确认，明确 FAILED/CLOSED 才释放为 EXPIRED。Order/Payment 不可达期间保留预留，允许临时占用以防付款成功后再售；恢复对账，长占用告警。Inventory 可扫描超期并告警，不修改库存终态。

## 失败补偿矩阵

| 失败位置 | 已持久证据 | 恢复动作及不变量 |
|---|---|---|
| 创建意图提交失败 | 无订单，未远程写 | 503，同键可重试 |
| Cart/Product/User 不可达 | CREATING 或尚无订单 | 读有界重试；未固化不预留，超创建期限补偿 |
| 批量缺货 | CREATING + 固定明细 | 预留事务回滚；关闭/释放栅栏后 CREATE_FAILED |
| reserve 成功但响应/本地后续提交失败 | 意图/请求 + Inventory orderId | 查询恢复；取消时 release 栅栏防迟到请求 |
| 支付成功但响应丢失 | 唯一支付请求及任务 | 按 orderId 查询；超时不等于失败，不释放 |
| close/release 丢响应 | COMPENSATING + 固定目标 | 重复命令或查询，全部确认后才终态 |
| SUCCESS 后 confirm 失败 | STOCK_CONFIRMING + 支付凭据 | 重试 confirm，保留库存，不重复扣款、不转支付失败 |
| SUCCESS 却库存已释放/金额不符 | 不变量破坏 | 保持处理中并人工关注/告警，停止错误转换；不能伪造 PAID |
| PAID 后购物车清理失败 | PAID + 清理任务 | 不回滚支付；条件重试，新增/改动条目保留 |
| 任意进程崩溃 | 本地事务 + 唯一键 | 重启扫描，终态重复执行不产生额外库存/支付 |

## 部署和独立检测平台

2026-11-06 本地观测 Compose 已实现：MySQL、六个业务容器、Prometheus、Jaeger。每个业务容器运行一个独立 JAR，分别用服务名 DNS 调用依赖。服务启动只依赖 MySQL 健康；各自负责 Flyway 迁移，账号初始化属基础设施。容器库和凭据与开发环境隔离；停止验收时保留数据卷。

| 服务 | 容器端口 | 本地调试绑定 | Schema |
|---|---|---|---|
| user-service | 8081 | 127.0.0.1:18081 | ms_user |
| product-service | 8082 | 127.0.0.1:18082 | ms_product |
| inventory-service | 8083 | 127.0.0.1:18083 | ms_inventory |
| cart-service | 8084 | 127.0.0.1:18084 | ms_cart |
| order-service | 8085 | 127.0.0.1:18085 | ms_order |
| payment-service | 8086 | 仅 Compose 网络 | ms_payment |

本地观测栈默认开启 Prometheus（宿主回环 9090）与 Jaeger（宿主回环 UI 16686，容器内部 OTLP HTTP 4318）。MySQL 及 Payment 保留在内部网络；其余业务调试口仅绑定宿主回环。Prometheus 在受限网络内读取指标；服务间业务 API 仍校验各自凭据。完整启动方式及镜像固定值见[运行说明](../infrastructure/README.md)。

检测端通过 Prometheus 读取六服务指标，通过只读文件访问增量采集各服务的 JSON 日志。日志采集器独占写入日志 SQLite，保存事件、读取游标和逐服务的轮次质量。连续采集器每 15 秒取得记录规则的实际求值时刻，只读日志库并对齐同一 120 秒窗口。原始观测、标签和服务样本可按批次归档、校验及回放。

Phase 3.4 的规则进程消费观测文件或已校验批次，按服务和规则维护持续触发、恢复确认状态。检测端用独立的结果 SQLite 原子提交状态与告警，提交后提示控制台。每个本地观测环境使用自己的结果库。[运行规则与回放](OBSERVABILITY.md#规则告警与回放)

Phase 3.5 统计回放读取同一批次的有效观测与 3.4 规则判定，在内存中按服务、指标和特征版本维护有界滑动历史，输出可从批次重建的逐窗 JSONL。Product 与其他五个服务使用同一套 P95 计算口径和独立参考分布。后续阶段交付 IF、融合、事件关联、Flask 与监控 Vue。[统计回放](OBSERVABILITY.md#滑动统计基线回放)
