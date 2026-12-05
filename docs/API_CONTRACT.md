# 六业务服务 HTTP 契约 v1

## 2026-12-05 Phase 3.7 本地采集与 IF 组件边界

本轮未变更六业务服务的 HTTP 方法、请求响应、鉴权、错误码、超时或订单/支付/库存状态机。单日采集先通过已有 API 建立真实成功交易，然后调用六服务现有读取接口。Payment 读取仍为 `GET /internal/payments/by-order/{orderId}`，必须携带既有 `X-Service-Token` 中的 Order 凭据；本次 Compose 覆盖只把该服务端口绑定到 `127.0.0.1`。负载客户端将凭据限制在该回环 Payment GET，不向其他服务或地址转发。此流量标注为内部支付查询，不能据此声称持续执行了同等数量的支付交易。

检测端本轮提供本地 Python/CLI 接口，未新增 Flask HTTP API。`prepare_splits`、`train`、`save_model`、`load_model` 使用关键字 `service`，默认仍为 `product-service`；明确拒绝六业务服务以外的名称，加载模型时核对工件服务。`six_service_update.py` 接收冻结切分、归档路径与更新时点，返回每个服务的 `BLOCKED`、`READY_TO_TRAIN`、`OFFLINE_CANDIDATE` 或 `FAILED` 及覆盖原因，不执行发布。

`if_registry.py` 提供 `stage`、`shadow`、`promote`、`rollback`、`status`、`score` 本地操作。模型状态区分 `UNTRAINED`、`READY`、`STALE`、`FAILED`；本次窗口不可评分时为 `UNAVAILABLE`，分数为 null，并给出原因及 `rules_only` 模式。`if_stream.py` 输出活动/影子结果、服务、时间窗、版本和质量原因，显式 `emitsAlerts=false`；这些输出不是告警 HTTP 契约，也不改写既有规则事件。调用与受控/真实验证边界见 [检测端说明](../detection-platform/README.md#六服务按日候选注册与在线评分) 和 [单日采集说明](SIX_SERVICE_ONE_DAY.md)。

## 2026-11-03 本地演示身份兼容

用户身份 ID（JWT sub、User 管理/内部状态路径、Cart snapshot/cleanup 的 userId）兼容既有规范小写 UUID，或与规范化 username 一致的 `[a-z0-9_]{3,32}`。资源归属仍以已验签主体逐字匹配；商品、订单、支付、预留 ID 继续要求 UUID。普通注册仍生成 UUID；本地数据导入可令用户 id=username，管理员同样如此。下文较早的“所有 ID 必须为 UUID”对用户身份由本段覆盖。

默认登录和管理员初始化仍使用 10–72 UTF-8 字节密码。仅 `LOCAL_DEMO_PASSWORDS_ENABLED=true` 且激活 `local` 或 `test` profile 时，登录及管理员初始化接受 6–72 字节；在其他 profile 开启此选项必须拒绝启动。公开注册继续要求 10–72 字节，数据库继续仅保存 BCrypt。该选项不新增 HTTP 管理/重置接口，不能用于生产配置。

## 2026-11-03 管理员库存只读查询补充

兼容新增 `GET /api/admin/inventory/{productId}`，仅 ADMIN JWT 可访问，成功返回完整 Stock：`{productId,availableQty,reservedQty,soldQty,version,updatedAt}`。无请求体、无 Idempotency-Key；查询没有写入、副作用或 Product HTTP 依赖。未认证 401 UNAUTHENTICATED，已认证非管理员 403 FORBIDDEN；合法 UUID 未建库存 404 RESOURCE_NOT_FOUND，非法 UUID 400 VALIDATION_ERROR。字段格式、整数范围、UTC 时间及错误信封沿用下文。

完整库存和 version 来自 Inventory 自库同一条记录的一次读取；version 是读取时的快照，不承诺后续写入成功，也不锁定业务库存。调整仍使用既有 expectedVersion CAS：遇到 409 VERSION_CONFLICT，管理前端重新查询最新库存，保留调整数量与原因供用户再次核对确认，不自动使用新版本重发。网络未知写入保留原 body/key，通过原键确认，不用新查询覆盖待恢复请求。

公开 `GET /api/inventory/{productId}` 继续只返回 productId、availableQty、updatedAt；普通用户与匿名请求不能通过公开接口取得 reservedQty/soldQty/version。本次不变更内部接口、库存转移或订单支付状态机。

## 2026-10-23 Order/Payment 实施补充

本次落实下文已确认的 Order/Payment API。Order 仅接受已验签的本人身份和 cartVersion；客户端金额/状态/模拟结果字段拒绝。Payment 仅接受 Order 服务身份，无公开支付接口。固定的 reserve/pay/confirm/release/close/cleanup 键始终由 orderId 派生；支付 UNKNOWN/PROCESSING 不触发库存释放，404 也不视为失败。

创建意图一旦接受，依赖故障返回带 Location/Retry-After 的 202 并持久恢复；已核实的业务拒绝经关闭/释放后返回原失败码和 details.orderId/status。已提交意图但本库暂不可读取完整 DTO 时，202 可返回统一回执 code=ORDER_ACCEPTED_RECOVERY_PENDING、details={orderId,accepted:true}，仍须按 Location 查询或重放原键，不能解释成支付结果。取消目标首次固定，支付已成功时优先确认库存，不能声称取消成功。支付失败为该订单终态，不以换 pay key 重付。所有下游请求均在本地事务外执行并有完整响应截止时间。

traceparent 在真实调用中透传，合法非零 W3C traceId 写入请求日志/错误；这只是日志关联证据，不等于已安装 OTel 或生成 Jaeger span。前四服务 API 的请求字段、方法、权限和业务错误语义保持不变。实际验收与限制见本次 validation/TASK_LOG。

## 2026-10-23 Inventory/Cart 实施补充

本次落实下文 Inventory/Cart 已确认接口，不改变 User/Product 的公开方法、字段及错误语义。库存初建同键重放为 200，Cart 与管理命令保存首次结果；确认/释放重复不能重复改变库存，reserve 按 orderId/规范化请求返回当前状态。内部 API 仅接受 Order 凭据；模拟 HTTP 验收客户端使用该身份不算新增 Order 服务。

两服务使用各自 schema 与 Flyway V1/V2。Product 校验为真实只读 HTTP：不存在 404 RESOURCE_NOT_FOUND、不可售 409 PRODUCT_NOT_PURCHASABLE、不可达 503 DEPENDENCY_UNAVAILABLE、总预算耗尽 504 DEPENDENCY_TIMEOUT；失败不写本地业务数据。Inventory 初始化传 false，Cart 新增/增加传 true；减量/删除不依赖 Product。没有新增到期自动释放 API。

预留曾成功时，同 orderId/同规范请求重放返回当前状态（包括 CONFIRMED/RELEASED/EXPIRED），不会重新扣库存；release 先到且没有原始预留指纹的栅栏拒绝迟到 reserve，返回 409 STATE_CONFLICT。Cart PATCH 数量与当前相同视为无变化，不升版本；实际编辑仍必须递增版本/revision。

## 2026-10-15 User/Product 实施补充

本次落实下文 User/Product 接口，不改变其余四服务合同。管理命令相同主体/方法/路径/键重放返回首次保存的脱敏响应（商品创建仍为 201），不会重新执行；不同请求为 409。显式 null 的 PATCH 字段拒绝；金额输入必须为两位小数字符串。所有 ID 必须为规范 UUID。登录采用每进程按来源地址的有界固定窗口限流（每分钟 60 次，429 RATE_LIMITED，重启清零），JSON 请求上限 16 KiB（413 PAYLOAD_TOO_LARGE）；受控本机部署，不信任 X-Forwarded-For。内部凭据分别以 ORDER/CART/INVENTORY_SERVICE_TOKEN 配置；未配置则拒绝，JWT 不可替代。管理员通过 User 启动时可选专用初始化输入创建，已存在普通用户不可提升。公钥配置只接受指定 kid，首版本单 key，轮换需独立扩展。

以下主体源自 2026-10-11 Phase 0 设计；六服务已分阶段实现，实际 HTTP 验收以对应日期和阶段的证据为准。相较更早草案新增按订单查询/关闭栅栏、购物车版本/清理、管理端库存台账，删除“覆盖库存值”的含糊语义。

## 统一字段与传输

- 路径沿用 `/api`（外部）和 `/internal`（服务间），本合同版本 v1；未来破坏性变化另开 `/api/v2` 和 `/internal/v2`，不原地更改类型/必填项/终态含义。
- HTTPS 用于离开受控本机的部署；首版 localhost/Docker 隔离网络可 HTTP。JSON UTF-8，成功直接返回资源，无额外 data 包装。空请求 `{}`，无业务参数的 GET 无 body。拒绝未知写入字段，防止客户端注入价格、角色或状态。
- ID 是 UUID 字符串；数量整型 1–999；批量 1–100 个不同 productId；购物车最多 100 项。金额是固定两位十进制字符串（如 `"39.90"`），只支持 CNY，单价 0.01–999999.99，总额 0.01–999999999999.99；Java BigDecimal，禁止二进制浮点计算。UTC ISO 8601 时间带 `Z`，数据库微秒精度。
- 分页 `page` 从 0 起、`size` 默认 20 最大 100；稳定排序 createdAt DESC,id DESC，商品可按 id ASC。响应 `{items,page,size,totalElements}`。版本为非负整数，更新必须匹配版本。
- 出站 HTTP 传播 W3C Trace 上下文；使用 Agent 时延续同一 traceId，并由客户端 Span 设置新的父 Span ID。无 Agent 时可透传合法入站头。响应 `X-Request-Id`；错误 `traceId` 取活动 Trace（无可用上下文时为 null），同时有 requestId。日志隐藏密码/token，异常不得返回 SQL、密钥、堆栈。
- 写接口除注册/登录外，表中标记 K 的都必须 `Idempotency-Key`：1–64 位 `[A-Za-z0-9._:-]`。同作用域同键同标准化请求复用同资源/结果；异请求 409 IDEMPOTENCY_CONFLICT。标准化包含调用主体、方法、规范路径、业务 body（金额规范化，批量按 ID 排序）；SHA256 指纹不含 token/trace。业务键/栅栏首版不删除，防旧请求复活。
- Order 创建的作用域 `(userId, CREATE, key)`，pay/cancel 为 `(userId, action, orderId, key)`；Inventory 预留 `(orderId)` + 指纹，Payment `(orderId)` + 固定键/指纹。不同 pay key 不得产生第二支付。重复请求先鉴权/所有权，再查已存操作，不因当前状态变化重新执行。
- Order 向下游使用固定键 `reserve:{orderId}`、`pay:{orderId}`、`confirm:{orderId}`、`release:{orderId}`、`close:{orderId}`、`cleanup:{orderId}`（全部≤64字符），不转用每次客户端pay键。管理及Cart命令作用域为 `(actorId,method+资源路径,key)`；数据库索引与这些作用域一致。

错误格式示例（示例 ID/时间均为协议示意，非运行记录）：

```json
{"code":"INSUFFICIENT_STOCK","message":"库存不足","requestId":"req-example","traceId":null,"retryable":false,"details":{"productId":"33333333-3333-4333-8333-333333333333"}}
```

| HTTP | code | 行为 |
|---|---|---|
| 400 | VALIDATION_ERROR / IDEMPOTENCY_KEY_REQUIRED | 不重试同错误请求 |
| 401 | UNAUTHENTICATED / INVALID_SERVICE_CREDENTIAL | 用户 JWT 或服务凭据无效 |
| 403 | FORBIDDEN / USER_DISABLED | 权限不足或已禁用 |
| 404 | RESOURCE_NOT_FOUND / PAYMENT_NOT_FOUND / RESERVATION_NOT_FOUND | 其他用户的资源也 404，防枚举；支付 404 不等于未执行 |
| 409 | USERNAME_EXISTS / VERSION_CONFLICT / CART_VERSION_MISMATCH / CART_EMPTY | 刷新/纠正；购物车冲突用新创建键 |
| 409 | PRODUCT_NOT_PURCHASABLE / INSUFFICIENT_STOCK / STOCK_NOT_INITIALIZED | 拒绝整个业务批次 |
| 409 | IDEMPOTENCY_CONFLICT / STATE_CONFLICT / PAYMENT_CLOSED | 不能用新键绕过终态 |
| 409 | AMOUNT_MISMATCH / STOCK_ADJUSTMENT_CONFLICT | 人工核对金额或库存版本 |
| 503 | DEPENDENCY_UNAVAILABLE / DB_UNAVAILABLE / STOCK_BUSY | 可有界重试；写结果可能未知，查询同资源 |
| 504 | DEPENDENCY_TIMEOUT | 仅在未接受持久业务意图时使用；已接受 Order 意图返回 202 |
| 500 | INTERNAL_ERROR | 隐去内部信息，写结果先查询 |

## 鉴权与超时

外部权限：公开=商品读取、注册、登录；U=USER/ADMIN 的 JWT；A=ADMIN JWT；O=仅允许 order-service；P=product-service 内部读；C=cart-service 内部读；I=inventory-service 内部读。各服务对自己的 `/api` 验签和授权，不能只依赖网关。

User 以 RS256 签发 15 分钟 JWT，包含 sub=userId、roles、iss=`ms-user`、aud=`ms-business`、iat、exp、kid；校验签名、固定算法、issuer/audience/到期，时钟宽限 30 秒。私钥仅 User 的 ignored 文件/secret 挂载；公钥只读给五服务，无刷新 token/登出撤销；重新登录获取 token。注册不能传 roles；ADMIN 通过本地专用初始化操作创建，不提供公开提权 API。禁用账号不能登录；现有 token 最长 15 分钟残留，Order 新创建/新支付主动检查 User status（该取舍见 DECISIONS）。对账不要求用户在线。

`/internal` 使用独立 `X-Service-Token`，每调用服务一个随机高强度凭据，被调用方映射 caller 并按路径白名单授权；用户 JWT 不能替代它。Cart/Product/User 内部读只授予图中调用者；Inventory reserve/confirm/release 与 Payment 全部只授予 Order。不能信任任意 `X-Service-Name`。不转发用户 token 至下游；userId 只来自已验签 sub 或 Order 已持久化身份。默认只本机/Docker 网络暴露；服务凭据不写入文档或日志。将来跨主机使用 TLS/mTLS，属于后续明确变更。

| 请求类别 | 连接超时 | 单次总截止时间 | 重试 |
|---|---|---|---|
| User status、Product batch、Cart snapshot、按订单 GET | 500ms | 2s | 请求内最多一次，含 100ms 退避且受总预算约束 |
| Cart→Product 校验、Inventory 初始化→Product | 500ms | 2s | 同上；失败不修改本地业务数据 |
| Inventory 写、Payment create/close、Cart cleanup | 500ms | 3s | 请求内不盲重发；Order 持久任务查询后用同键/指纹重试 |
| 外部 User/Product/Cart/库存管理接口 | — | 服务处理预算 5s | 客户端 GET 可重试；命令同键重放 |
| Order create/pay/cancel | — | 服务处理预算 8s | 到预算且已持久接受则 202；客户端等待建议 10s，再查询 Location |

单次总截止时间必须覆盖连接+读写，不能只设 socket 无限读超时。数据库锁等待初始 1s，整事务预算 2s，SQL 不在远程 HTTP 期间持锁。后台重试与到期扫描见 ARCHITECTURE。202 响应带 `Location: /api/orders/{id}` 和 `Retry-After: 2`；表示接受处理，不表示付款成功。

## User

User DTO：`{id,username,status,roles,createdAt,version}`，status ACTIVE/DISABLED；不会返回 passwordHash。username 3–32 位 ASCII 字母/数字/下划线，服务端转小写，password 10–72 UTF-8 字节，BCrypt；错误登录统一 401，不区分用户名/密码。请求大小限制和登录速率限制应测试。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| POST `/api/users/register` | 公开 | `{username,password}` | 201 User，roles 固定 USER | 400；409 USERNAME_EXISTS |
| POST `/api/auth/login` | 公开 | `{username,password}` | 200 `{accessToken,tokenType:"Bearer",expiresIn:900,userId}` | 401；禁用返回通用认证失败 |
| GET `/api/users/me` | U | 无 | 200 User | 401/403 |
| PATCH `/api/admin/users/{id}/status` | A,K | `{status,expectedVersion}` | 200 User | 404；409 VERSION_CONFLICT；禁止禁用自己 |
| GET `/internal/users/{id}/status` | O | 无 | 200 `{userId,status,version}` | 404 |

## Product

Product DTO：`{id,name,description,unitPrice,currency,status,version,createdAt,updatedAt}`；name 1–120 字符，description 最多 2000；status DRAFT/ON_SALE/OFF_SALE。外部列表默认仅 ON_SALE；详情下架可显示状态但不可购买。不提供删除 API，防引用 ID 复用。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| GET `/api/products` | 公开 | page,size,q(≤120字符) | 200 Page<Product>，仅 ON_SALE | 400 |
| GET `/api/products/{id}` | 公开 | 无 | 200 Product | 404 |
| POST `/api/admin/products` | A,K | `{name,description,unitPrice,currency:"CNY",status}` | 201 Product | 400 |
| PATCH `/api/admin/products/{id}` | A,K | `{expectedVersion,name?,description?,unitPrice?,status?}`，至少一个修改项 | 200 Product | 404；409 VERSION_CONFLICT |
| POST `/internal/products/batch-validate` | Order/Cart/Inventory | `{productIds:[...],requireOnSale:true或false}` | 200 `{products:[{id,name,unitPrice,currency,status,version}]}` | 任意缺失 404；requireOnSale=true 且任意非上架 409 PRODUCT_NOT_PURCHASABLE，整批失败 |

batch-validate 是只读 POST，可安全重复；以一次本地一致性读取获得完整批次。Order/Cart 传 true；库存初始化传 false，仅验证存在。

## Inventory

Stock DTO：`{productId,availableQty,reservedQty,soldQty,version,updatedAt}`；公开只返回 `{productId,availableQty,updatedAt}`。Reservation DTO：`{id,orderId,status,items:[{productId,quantity}],expiresAt,terminalReason,version}`；栅栏记录 items=[]、expiresAt=null。status RESERVED/CONFIRMED/RELEASED/EXPIRED。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| GET `/api/inventory/{productId}` | 公开，只读 | 无 | 200 公开 Stock | 404 STOCK 未初始化 |
| GET `/api/admin/inventory/{productId}` | A，只读，无 K | 无 | 200 完整 Stock（含 reservedQty/soldQty/version） | 401/403；400 非规范 UUID；404 RESOURCE_NOT_FOUND（库存未初始化） |
| PUT `/api/admin/inventory/{productId}/stock` | A,K | `{initialQty:0..1000000000}` | 首建 201 Stock；同键重放 200 | 已建后异操作 409 STATE_CONFLICT，绝不覆盖存量 |
| POST `/api/admin/inventory/{productId}/adjustments` | A,K | `{delta:非零整数,expectedVersion,reason:1..200字符}` | 201 `{adjustmentId,stock:Stock}` | 409 VERSION_CONFLICT；负调整使 available<0 为 STOCK_ADJUSTMENT_CONFLICT |
| POST `/internal/inventory/reservations` | O,K | `{orderId,items:[{productId,quantity}],expiresAt}` | 新建 201 Reservation；同请求已有 200 | 409 缺货/未初始化/指纹冲突/已释放；503 STOCK_BUSY |
| GET `/internal/inventory/reservations/by-order/{orderId}` | O | 无 | 200 Reservation | 404 RESERVATION_NOT_FOUND，不据此取消晚到写请求 |
| POST `/internal/inventory/reservations/by-order/{orderId}/confirm` | O,K | `{}` | 200 CONFIRMED Reservation | 404；409 STATE_CONFLICT（已释放） |
| POST `/internal/inventory/reservations/by-order/{orderId}/release` | O,K | `{reason:"CANCELLED"或"EXPIRED"或"PAYMENT_FAILED"或"CREATE_FAILED"}` | 200 RELEASED/EXPIRED Reservation；不存在则建终态栅栏 | 409 STATE_CONFLICT（已确认） |

确认/释放以 orderId 为恢复地址，不依赖响应曾返回 reservationId。初始 expiresAt 由 Order 固化，不延长重放请求；新预留过期请求返回 409 STATE_CONFLICT，同请求已有预留仍返回当前状态。release 重放已释放记录不再次增库存，若新 reason 不同则返回原记录，不改首个终态原因；同一个幂等键异 body 仍 409。确认后的 reserve 重放返回 CONFIRMED。原子、锁序、到期由 Order 协调的规则见 ARCHITECTURE，测试覆盖取消先到、预留后到。

管理写入首建/调整台账只改 available，不能覆盖 reserved/sold。上架不自动建库存；管理端需分两步，缺初始化时订单整体失败。

## Cart

Cart DTO：`{id,userId,version,items:[{productId,quantity,itemRevision}],updatedAt}`，未建购物车 GET 返回 `id:null,version:0,items:[]`，首次变更创建。条目只存 ID/数量，展示价格由客户端请求 Product；不承诺显示价格等于下单时价格。每次变更增 cart.version 和被变更项 revision，删除重加也不能复用旧 revision。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| GET `/api/cart` | U | 无 | 200 Cart | 401 |
| POST `/api/cart/items` | U,K | `{productId,quantity,expectedVersion}`，quantity 是增加量 | 200 Cart；已有项累加，总量≤999 | 409 VERSION_CONFLICT/PRODUCT_NOT_PURCHASABLE；400 超限 |
| PATCH `/api/cart/items/{productId}` | U,K | `{quantity,expectedVersion}`，quantity 是目标值 | 200 Cart | 404 项不存在；409 版本/非上架 |
| DELETE `/api/cart/items/{productId}` | U,K | query expectedVersion | 200 Cart，项已不存在视同无变化 | 409 VERSION_CONFLICT |
| GET `/internal/carts/{userId}/snapshot` | O | query expectedVersion | 200 `{cartId,userId,cartVersion,items:[{productId,quantity,itemRevision}],capturedAt}` | 409 CART_EMPTY/CART_VERSION_MISMATCH |
| POST `/internal/carts/{userId}/checkout-cleanup` | O,K | `{orderId,items:[{productId,quantity,itemRevision}]}` | 200 `{orderId,removedProductIds,skippedProductIds,cartVersion}` | 409 同键冲突 |

只在添加或增加数量时 Cart→Product requireOnSale=true；减量/删除下架商品应可执行。snapshot 在 Cart 的一次本地一致性读中核版本并读取，不锁住购物车。cleanup 只删除当前 quantity 和 itemRevision 都等于购买快照的项；有任何编辑即跳过整项，避免删掉购买期间的新添加。清理结果按 orderId 去重、重放返回同一结果；不是整体清空，也不强行扣除当前数量。

## Order

Order DTO：`{id,userId,status,cartVersion,items:[{productId,productName,productVersion,unitPrice,quantity,lineAmount,itemRevision}],totalAmount,currency,reservationId,reservationStatus,paymentId,paymentStatus,expiresAt,failureCode,compensationTarget,manualReviewRequired,version,createdAt,updatedAt}`。CREATING 尚未冻结时 totalAmount/currency/expiresAt 可 null、items=[]；未发支付 paymentStatus=`NOT_STARTED`，请求不确定为 `UNKNOWN`，其余对应 Payment 状态。reservationStatus 未观察到时 `UNKNOWN`；状态不由客户端写。

status 枚举：CREATING、PENDING_PAYMENT、PAYING、PAYMENT_RECONCILING、STOCK_CONFIRMING、COMPENSATING、PAID、CANCELLED、EXPIRED、PAYMENT_FAILED、CREATE_FAILED。reservationStatus 为 UNKNOWN/RESERVED/CONFIRMED/RELEASED/EXPIRED；paymentStatus 为 NOT_STARTED/UNKNOWN/PROCESSING/SUCCESS/FAILED/CLOSED。各状态和终态约束见 ARCHITECTURE。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| POST `/api/orders` | U,K | `{cartVersion}`，全购物车结算，不传 userId/价格 | 201 已完成创建的 Order；处理中 202 Order；重放 200/202 同订单 | 403 用户禁用；接受前 400/503；接受后的业务拒绝 409 + details.orderId/status 或尚待补偿 202 |
| GET `/api/orders` | U | page,size | 200 Page<Order>，仅本人 | 401 |
| GET `/api/orders/{id}` | U | 无 | 200 Order，仅本人 | 404（不存在或他人） |
| POST `/api/orders/{id}/pay` | U,K | `{}`，无金额/模式字段 | 200 PAID 或 PAYMENT_FAILED Order；未完成 202 Order | 409 STATE_CONFLICT；403 用户禁用 |
| POST `/api/orders/{id}/cancel` | U,K | `{}` | 200 已 CANCELLED Order；处理中 202 Order | PAID/STOCK_CONFIRMING 409 STATE_CONFLICT；CREATE_FAILED/EXPIRED/PAYMENT_FAILED 返回当前终态，不重复释放 |

创建先记录同用户/键唯一意图；按 cartVersion 读 Cart，Product 批量查 true，保存快照/金额和库存固定请求，再预留。Order DTO 的 failureCode 保留业务拒绝原因供 GET 读取。第一次创建最终 CREATE_FAILED 的重放继续返回 409 及同 orderId；第一次成功创建后订单已过期/已支付的重放返回当前 Order，不再创建。CREATING 不能 pay；库存 RESERVED 且未过期才允许一次 PENDING_PAYMENT→PAYING CAS。到期拒绝新 pay 并启动补偿。

pay 同键返回同支付/当前订单，异键但该订单已有支付也复用唯一支付，不二次扣款；异键不能把失败订单重新付款。cancel 与 pay 并发通过 Order 行版本竞争；支付已持久 SUCCESS 就走确认链路，可能使先接受的 cancel 最终未成功。取消用户查询时明确显示 PAID 和失败取消原因，不声称取消成功。取消不主动重发创建支付；对账 GET 404 时，到期/取消先 close，仍处理中的已接受 pay 可用原固定请求/键重发。

取消/到期/失败的 compensationTarget 在首次进入 COMPENSATING 时固定，后到的另一补偿命令不覆盖它；只有已核实 SUCCESS 可以转向 STOCK_CONFIRMING。重复取消可返回原目标及状态，不能保证把已开始的 EXPIRED 改成 CANCELLED。客户端超时必须查询/重放原创建键，不能生成新键赌原请求失败；首版不同创建键视为不同订单，不提供跨键重复购物快照去重。

## Payment

所有接口只授予 Order，无公开支付接口。Payment DTO：`{id,orderId,amount,currency,status,resolveAt,failureCode,closedReason,version,createdAt,updatedAt}`；关闭空记录 amount/currency/resolveAt=null。amount 来自 Order 已固化金额，服务身份认证保护来源，不再反向调用 Order，避免同步循环。

| 方法与路径 | 权限/幂等 | 请求 | 成功响应 | 主要拒绝 |
|---|---|---|---|---|
| POST `/internal/payments` | O,K | `{orderId,amount,currency:"CNY"}` | 首建终态 201/处理中 202 Payment；重复 200/202 | 409 指纹/金额冲突；已关闭 PAYMENT_CLOSED |
| GET `/internal/payments/{paymentId}` | O | 无 | 200 Payment | 404 PAYMENT_NOT_FOUND |
| GET `/internal/payments/by-order/{orderId}` | O | 无 | 200 Payment | 404 PAYMENT_NOT_FOUND |
| POST `/internal/payments/by-order/{orderId}/close` | O,K | `{reason:"CANCELLED"或"EXPIRED"或"PAYMENT_FAILED"或"CREATE_FAILED"}` | 200 Payment；若已 SUCCESS 返回 SUCCESS，调用方必须确认库存 | 503/超时保持未知，不能释放 |

支付行为是持久化本地模拟：默认 SUCCESS、无真实资金。local/test 可在启动配置设置固定结果 SUCCESS/FAILED 和 0–30 秒完成延迟；不暴露客户端指定支付结果的接口。首建保存 simulationVersion、plannedOutcome、resolveAt；重复请求/进程重启/配置变化均不重新抽样。延迟时 PROCESSING，Payment 定时任务或查询在行锁下到 resolveAt 后落定 SUCCESS/FAILED。UNKNOWN 仅表示远程观察不确定，不存为不可解释的永久状态。

create/settle/close 都争用同一 orderId 唯一行并在本地事务串行。close 先结算已到 resolveAt 的 PROCESSING，再检查：SUCCESS 原样返回；FAILED/CLOSED 原样返回；未到期 PROCESSING→CLOSED；未建记录则插入 CLOSED 栅栏。CLOSED/FAILED 之后不能 SUCCESS，迟到 create 不能绕过 CLOSED；并发唯一键冲突须重读。终态与指纹保留，无退款或失败重付。

## 检测平台接口边界

Phase 3.4 的检测输入为 3.3 原始观测文件或版本 1 特征批次。规则进程通过本地控制台报告已提交的 `OPENED` 和 `RECOVERED`，两次转换使用同一 SQLite 告警 ID。运行入口和输出字段见[规则告警与回放](OBSERVABILITY.md#规则告警与回放)，存储字段见[检测结果库](DATA_MODEL.md#规则告警结果库)。六服务 HTTP 契约及鉴权继续沿用上文。

Flask `/api/monitor/overview`、`/alerts`、`/services/{name}`、`PATCH /alerts/{id}/status` 属独立检测平台，不是第七业务服务；保持已有功能规划，本阶段不冻结其完整字段/认证实现。Phase 4 在 OBSERVABILITY/DETECTION_DESIGN 基础上另做监控合同评审。六业务 API 的 ADMIN/服务凭据不能自动赋予监控权限。

## 契约落地及兼容门槛

独立 OpenAPI 3 文件仍是待完成交付，当前合同由本文、提供者/消费者测试与真实 HTTP 证据共同校验，不声称已生成 OpenAPI。后续文件须覆盖字段/枚举/null/响应码/权限/幂等。只有经审核的新增可选字段可兼容；新增状态必须先让消费者处理，再由提供者发送。部署顺序先提供者新增端点，后消费者使用，再移除旧端点；数据库采用 expand→backfill→消费者升级→contract。后续变更必须兼容已经运行的六服务及持久数据；未知状态保留处理中并告警，不能当作支付失败。
## 2026-11-02 兼容性复核说明

本次修复不增加或删除接口、请求字段、响应字段及错误码。所有 `createdAt`、`updatedAt`、`expiresAt` 等 UTC 时间字段在非 UTC JVM 下也必须指向真实 UTC 时刻；Inventory 持久化及返回的预留 `expiresAt` 必须与 Order 发来的值一致（微秒精度）。恢复扫描公平性属于内部执行策略，不改变订单/支付/预留状态机及幂等语义。数据库既有错误时间数据不在本次自动重写范围内。

纠正 HTTP 协议错误映射：不支持的 Content-Type 返回 415，不支持的方法返回 405 并保留 Allow，不可满足的 Accept 返回 406；三者使用现有 `VALIDATION_ERROR` JSON 错误信封、retryable=false。此前前两种输入被通用异常处理误报为 500，Accept 不匹配时错误信封也可能无法输出；客户端不应重试这些输入错误。业务接口、状态机和鉴权规则不变。
