# 六服务契约与恢复验收计划

## 2026-11-03 前后端完整性检查与管理员库存读取

业务前端的实际页面/接口映射见 [FRONTEND](FRONTEND.md)，当前功能缺口与证据见 [完整性审计](validation/completeness-2026-11-03.md)。以后检查前后端是否完整时，逐项记录“页面操作 → API → 鉴权/持久化 → 验证证据”，区分已实现、仅有设计和未覆盖；业务页面完成不能代替异常监控页面、检测算法或部署验收完成。

管理员库存本轮必验：

- 新增 ADMIN GET 返回完整六字段；USER 403、匿名 401、非法 UUID 400、未建库存 404；公开 GET 仍仅三个公开字段。
- 真实库存预留/确认/释放后的数量和版本正确，重复 GET 不改变版本、时间或台账；不依赖 Product 查询，不新增跨库访问。
- 刷新管理页后自动读取完整库存/版本，不依赖之前的写入响应；调整原子地校验 expectedVersion。
- 浏览器真实操作覆盖库存查询的加载前后切换：初始化/调整输入框的 native disabled 与 aria-disabled 必须一致；数据就绪后可通过键盘和无障碍角色定位操作，不能只检查状态模型。
- 另一管理员调整使原版本失效时，页面接收409后刷新，保留数量/原因并等待用户再次确认；刷新不能自动写入。网络未知意图仍使用原请求与原键恢复。
- `npm run lint`、`npm test`、`npm run build`；`python scripts/test-frontend.py --node <Node22.12或24路径>` 验证真实六服务浏览器链路。执行器新起六服务前，应停止另一套使用相同库的业务进程，保留 MySQL。

后端范围验证使用 `mvnw.cmd -B -ntp -pl inventory-service -am verify`，启用 ignored .env 对应 `INVENTORY_IT_DB_URL/USER/PASSWORD`；默认跳过的 MySQL 测试不能算通过。实际结果随后记录在 TASK_LOG/本轮验收报告，不以本清单替代执行证据。

## 2026-10-23 Phase 1-C 实际入口

六业务模块和共享协议库已纳入根 `./mvnw.cmd -B -ntp verify`。最终启用 `INVENTORY_IT_DB_URL/USER/PASSWORD`、`ORDER_IT_DB_URL/USER/PASSWORD`、`PAYMENT_IT_DB_URL/USER/PASSWORD` 与 Order 测试迁移凭据后，实际 **82 项通过，failures/errors/skipped 均 0**：support12、User3、Product4、Inventory14、Cart16、Order19、Payment14。真实 MySQL 测试仅使用各自 schema 的随机记录，不 clean/reset。Order 数据库测试中的可控依赖只证明本地状态机；其跨服务证据由真实六 JVM HTTP 提供。

`python -u scripts/smoke-six-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21` 使用既有 MySQL 和六个真实 Spring Boot JAR。覆盖注册登录、Product/Cart、权威快照、库存竞争和多行不足回滚、重复订单/支付、取消竞态、金额篡改拒绝、User 禁用、FAILED/PROCESSING、真实 HTTP 响应丢失/超时、Payment 停机、Order 重启及预留成功后本地保存回滚补偿。完整结果以 Phase 1-C validation 与 TASK_LOG 为准。

超时代理只转发真实 Payment 的响应，loopback 绑定、内存 opt-in、5 秒延迟且 12 秒窗口；实际 Payment 数据已提交后才延迟返回。Order 保存回滚注入只允许 local/test、loopback 且每进程最多一次。每次记录实验 ID、目标、UTC 起止和恢复；不运行或评价异常检测模型。没有 Compose/OTel/Jaeger 成功声明，未覆盖的完整 B-RACE 矩阵仍保留为后续目标。

## 2026-10-23 Phase 1-B 实际入口

`./mvnw.cmd -B -ntp verify` 已纳入 Inventory/Cart，42项默认测试；设置 `INVENTORY_IT_DB_URL/USER/PASSWORD` 后 `./mvnw.cmd -B -ntp -pl inventory-service -am test` 另执行6项真实MySQL事务/并发测试。`python -u scripts/smoke-four-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21` 实际启动四个JVM/自库连接，以真实Product HTTP验证依赖，覆盖并发、库存守恒、CRUD、幂等、ABA、离线依赖、V1→V2和重启。两轮各17组PASS，完整命令/边界/结果见 [Phase 1-B验收](validation/phase1b-2026-10-23.md)。本次使用已有本机MySQL及随机业务测试记录，保留数据，不DROP/reset，不运行Docker或Order/Payment。

## 2026-10-15 已落地的 Phase 1-A 验收入口

`./mvnw.cmd -B -ntp verify` 执行 User/Product 与安全协议单元测试并分别打包；`python scripts/smoke-two-services.py --mysql-home .local/tools/mysql-8.4.6-winx64 --java-home D:/JDK/JDK21` 单独执行真 MySQL8.4.6、双 JVM、监听端口 HTTP、V1→V2、CHECK、权限拒绝、并发重放、独立启动、服务/数据库重启及 checksum 拒绝。脚本每次仅创建新测试 datadir，保留失败现场，不复用/清理开发库。详细通过数、命令、exit code 与未测项见 TASK_LOG；完整操作见 RUN_TWO_SERVICES。无 Docker/Testcontainers/Compose 通过声明，没有运行其余四服务或六服务 E2E。下方矩阵仍是全项目后续目标。

2026-10-11 Phase 0：这里只定义将来实现必须覆盖的测试，本次未运行任何业务/模型/前端/Compose测试。当前只有设计文档，没有 pom.xml、Wrapper、服务源码、测试套件或 compose.yaml。文档检查实际结果见 TASK_LOG。

## 测试层次与共用门槛

每服务均需领域单测、真实 MySQL Testcontainers 迁移/约束/事务测试、带实际监听端口的独立 HTTP 测试，以及重启持久化。消费者超时可用受控 stub 细测，但 Gate 1C 必须实际六服务 HTTP 和独立 Schema，不能用 mock/静态 JSON 冒充。测试用专用临时库/Compose项目名，不重置开发持久数据库。

所有服务测试：无鉴权/角色不足/他人数据/伪造服务身份、JSON字段边界、金额格式、UTC、幂等同键/异body、未知状态安全处理。每 Schema 用自身账号尝试他库 SELECT/UPDATE 应被拒绝；FK只在自库。新库V1/V2、重复启动、V1升级V2、checksum错误拒绝和运行账号无他库/DDL权限。

## 逐服务验收

| 测试组 | 必测行为 | 实际成功标准 |
|---|---|---|
| B-U User | 注册/大小写用户名并发唯一、登录/密码hash、JWT算法/issuer/audience/exp、禁用/版本、角色注入拒绝 | 数据库不存明文密码，HTTP不泄露hash/token；旧JWT残留窗口与主动检查符合ADR-006 |
| B-P Product | 管理创建/更新/版本冲突、上下架、分页、Decimal边界、批量商品完整性 | 所有批次一次一致性读；缺项/下架整批拒绝；已创建订单价格不随改价变动 |
| B-I Inventory | 初始化/调整台账、不允许覆盖存量、负调整拒绝、批量缺货/未建stock | 任意项不足全部无变化；守恒 initial+delta=available+reserved+sold |
| B-I 并发/重放 | 初始库存10，20个独立订单各预留1；多商品反序请求；同键100次；confirm/release竞争 | 仅10个不同订单成功，available=0,reserved=10（确认前），均不负；死锁完整回滚；重放不重复占用/售出 |
| B-I 栅栏/到期 | release先到再迟到reserve、confirm后release、过期但支付未知 | 迟到reserve被拒；CONFIRMED不释放；Inventory不会自行TTL减reserved |
| B-C Cart | 增删改查、版本冲突、下架减量/删除、真实Product校验、100项/999数量边界 | 版本与条目revision单调；冲突不局部更新；只存ID/数量 |
| B-C 快照/清理 | snapshot版本不符、ABA删除重加、付款期间加量/新项、cleanup丢响应重放 | 未编辑购买项清除；编辑/新增项保留；重放不再删后来的项 |
| B-O Order | 同键并发创建/异body、Cart版本、权威价格/金额、归属检查、用户禁用、一次支付 | 同用户键只有一个订单；客户端不能传价格/身份；他人GET为404 |
| B-PAY Payment | 同orderId多键、金额冲突、确定结果/延迟、重启配置变化、close与settle竞争 | 一个支付；不重抽样；CLOSED/FAILED不变SUCCESS；close空记录挡住晚到POST |

测试组名 B-P 是商品，B-PAY 是支付，不能混淆。库存并发测试初始量/确认前断言是计划，不是本次实测数字。

## B-RACE 崩溃、丢响应和并发矩阵

通过可控请求代理/测试夹具在本地制造切点；开关默认关闭、鉴权或网络隔离、持续时间有上限、测试后恢复。故障动作不能在生产接口默认开放。模拟支付固定延迟与结果不是随机故障注入，也不是算法实验标签。

| 注入切点/并发操作 | 需观察的中间态 | 恢复后断言 |
|---|---|---|
| 意图事务失败 | 无Order，未请求reserve | 同键可重试，无孤立预留 |
| 已存CREATING后杀Order | CREATING+任务 | 重启恢复同orderId；原cartVersion若变更则安全拒绝/补偿 |
| 库存提交后丢响应/Order事务失败 | 远端RESERVED，本地意图在 | 按orderId恢复；至多一预留；本地失败不丢恢复责任 |
| create取消与迟到reserve | COMPENSATING，release可能先到 | 栅栏阻止重新占库存，最终CANCELLED |
| Payment提交SUCCESS后丢响应 | PAYMENT_RECONCILING/UNKNOWN | 查询SUCCESS→CONFIRMED→PAID，不释放，不再付 |
| Payment返回PROCESSING，接近15分钟截止 | 保留RESERVED | close核对结果；SUCCESS确认，其余关闭再释放，绝不TTL直接释放 |
| Payment GET404同时旧POST仍在途 | UNKNOWN/COMPENSATING | 404不作为释放证据；close栅栏后迟到POST不能SUCCESS |
| 用户cancel与pay/settle并发 | 原子抢占/close锁竞争 | 要么SUCCESS→PAID+CONFIRMED，要么CLOSED→CANCELLED+RELEASED，没有PAID+RELEASED |
| close响应丢失 | COMPENSATING | 重放/查询同终态，未确认关闭前不释放 |
| confirm提交后丢响应 | STOCK_CONFIRMING | 重放或查询CONFIRMED，仅一次sold增量，最终PAID |
| SUCCESS后Inventory持续不可用 | STOCK_CONFIRMING，manualReviewRequired | 不假报PAID/PAYMENT_FAILED，恢复确认；保留任务 |
| release提交后丢响应 | COMPENSATING | 重放不多增available，最终目标终态 |
| 工作线程失租约仍发旧请求 | 新状态/高version+旧请求 | CAS不覆盖新状态，close/release栅栏防晚到复活 |
| PAID后Cart停止/新增项 | PAID+cleanup任务 | 付款不回滚；恢复条件清理，新内容保留 |
| Order/Payment长时间停止再恢复 | 库存超期被保留、任务存续 | 5分钟人工关注，持久重试；恢复对账不依赖用户token |

测试读取库存/支付状态应通过服务 API；单服务集成测试可用自身Schema断言。跨服务测试不可用跨库SQL“修复”或改变状态，管理员台账也不当作失败补偿。每次保存orderId、操作键摘要、状态时间序列、脱敏请求结果、错误码及恢复证据。

## B-E2E 六服务真实验收

1. 独立测试环境启动mysql+六业务容器，逐个检查健康和自库迁移；记录进程/容器，不把监控算入六个。
2. 管理端创建两个ON_SALE商品，并分别初始化库存；用户注册/登录、浏览商品、编辑购物车取得version。
3. 创建订单观察不可变商品/金额快照和RESERVED，再支付并查询PAID/CONFIRMED；只清理未编辑条目；重启查询数据仍在。
4. 固定FAILED模拟支付：支付失败经release后PAYMENT_FAILED，库存可售恢复；固定延迟/丢响应：观察UNKNOWN对账最终成功或安全关闭。
5. 实际多商品缺货、重复订单键、并发pay/cancel、服务停止/恢复，核对B-RACE不变量。任何未收敛场景保留中间态及风险，不宣称E2E全部通过。
6. 每服务在其他业务服务停机时独立启动；依赖操作得到明确错误/处理中状态，不因启动依赖形成循环。

## 实现阶段拟用命令

以下六服务候选命令不作为已通过证据；10-15 实际执行入口见本文开头及 TASK_LOG。当前 Surefire 跑单测，真实 MySQL/双 JVM HTTP 另由 smoke 脚本执行，不能仅凭 Maven verify 宣称集成通过。后续具备 Docker 时再接入 Failsafe/Testcontainers 与六服务 Compose；Docker 不可用就记录，不能标成通过。

```powershell
# 每次只指定当前完成的服务；下面六条是各阶段候选，不是一次全跑
.\mvnw.cmd -pl user-service -am verify
.\mvnw.cmd -pl product-service -am verify
.\mvnw.cmd -pl inventory-service -am verify
.\mvnw.cmd -pl cart-service -am verify
.\mvnw.cmd -pl payment-service -am verify
.\mvnw.cmd -pl order-service -am verify
# 对应Compose/真实HTTP测试脚本落地后
docker compose --env-file .env.test -p msad-test config --quiet
docker compose --env-file .env.test -p msad-test up -d --wait
pwsh -File scripts/smoke-six-services.ps1 -BaseHost http://127.0.0.1
# 后续检测/前端目录落地并确定构建脚本后
python -m pytest detection-platform/tests
npm --prefix monitoring-ui run lint
npm --prefix monitoring-ui run build
```

需要准备独立.test env与测试端口，具体名称在实现时冻结；不向测试项目挂载开发数据卷。清理测试环境保留审计证据，不自动执行持久数据库reset/卷删除。真实依赖环境未具备时可以先做单测，但相关Gate保持未通过。

## 数据采集、故障和评价

2026-11-06 已有可执行验收：`scripts/smoke-observability.py` 使用六个独立 JVM、真实 Prometheus 与 Jaeger，检查业务请求、日志对应的 SERVER Span、跨进程 CLIENT→SERVER 的父子关系、六套指标和缺失。显式 `--check-outage` 才停止/重启本轮自己的 Product。容器验收通过专用 Compose 项目暂时暂停测试 MySQL，核对六服务均出现真实 5xx 并检查恢复。命令及逐服务实测值见[可观测性验收](validation/observability-2026-11-06.md)。

六服务分别采真实QPS/5xx/P95/CPU/JVM；真实histogram、日志增量/轮转/去重/时区/脱敏/缺失标记/低流量。Trace只含真实经过的服务；IF顺序/分数方向/预处理复用/模型加载/0.7严格边界/融合都需pytest。

24次注入提案：6类（接口延迟、5xx、数据库连接、CPU高、服务不可用、内部依赖超时）×4次，目标分布覆盖多个服务；不等于六服务各4次。增加无故障高/低流量及负载突变对照。每次runId、目标、类型/强度、UTC起止、负载、预期影响接口、首次检测、定位候选、模型版本、恢复证据。

按事件计算Precision/Recall/F1、每次故障至首告警延迟、正常窗口误报率和附加Top-1/Top-3；漏检单列，不以零延迟代替。原文“准确率”按告警正确比例解释，不混同分类accuracy。实验前冻结事件匹配窗口、告警去重、误报分母及延迟目标；正常训练、调参和测试按时间/批次分开。没有任务书给定数值目标，不编造检测成绩。本阶段不运行注入；真正注入任务使用fault-experiment技能，代码评审验证使用verify-change。
## 2026-11-02 后端复核增补

已运行的最新证据见 [后端复核](validation/backend-review-2026-11-02.md)：90 项 Java 测试（29 项真实 MySQL）、Asia/Shanghai 六 JVM 22 组/470 次 HTTP。新增 UTC/上海/洛杉矶 JDBC 时间映射、Inventory 微秒截止时间保存/跨时区重读/幂等、51 单恢复取批公平性、MVC 415/405/406 及真实 HTTP 协议错误/时间断言。旧 JAR 东八区实跑先失败，再用新 JAR 完整回归通过。未执行的 B-RACE、15 分钟到期竞争、部署/检测/UI 验收仍待实施，不由本次结果推断通过。
