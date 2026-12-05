# 六服务后端进度复核与缺陷修复

2026-11-02，Asia/Shanghai。结论：**已具备六个真实业务微服务和可运行的核心交易闭环；尚不能称为完整项目交付或无缺陷系统。** 本次从源码、真实数据库测试、六个独立 JVM 和真实 HTTP 重新验证，未仅采信历史阶段报告。

脱敏机器摘要：[backend-review-2026-11-02.evidence.json](backend-review-2026-11-02.evidence.json)。原始日志保留在 ignored `.local/review-2026-11-02/` 及本轮 smoke 目录。

## 当前进度

| 业务服务 | 实际实现与持久化 | 当前判断 |
|---|---|---|
| User | 注册、BCrypt 登录、JWT、本人信息、用户状态；ms_user | 核心业务已实现 |
| Product | 商品管理、价格/上下架、分页与内部批量权威校验；ms_product | 核心业务已实现 |
| Inventory | 初始化/调整台账、批量预留、确认、释放、迟到请求栅栏；ms_inventory | 核心业务已实现 |
| Cart | 增删改查、版本/revision、快照、付款后条件清理；ms_cart | 核心业务已实现 |
| Order | 持久创建意图、冻结快照/金额、支付与取消、UNKNOWN 对账、恢复任务；ms_order | 核心业务已实现，首版单实例 |
| Payment | 持久且确定性的本地模拟、幂等、PROCESSING/终态、close 栅栏；ms_payment | 核心业务已实现，无真实资金 |

每个服务均有独立 pom、Boot main、可执行 JAR、自有迁移和数据 Schema；跨服务业务通过 HTTP。共享 service-support 是库，不计作业务服务。六个服务本轮实际同时健康运行。Order/Payment 本轮还分别在其他五个服务全部离线时独立健康启动；前四服务的单独启动历史证据见 Phase 1A/1B，不冒充本轮逐个复测。

Phase 1 业务核心已落地。Phase 2 可观测性尚未交付：已有健康检查及请求关联日志，未接通 Prometheus 抓取或 OTel/Jaeger。Phase 3/4 的 Flask 检测、Rules/Statistics/Isolation Forest、SQLite 告警、Vue UI 与实验评价尚未实现。相应目录为占位，不以目录存在代表功能。Compose 部署、独立 OpenAPI、完整 B-RACE 和干净环境交付仍有缺口，不给缺乏依据的整体完成百分比。

## 本次修复

1. **前四服务时间读写受 JVM 默认时区影响。** 真实 Connector/J 9.7.0 + MySQL 只读探针显示：数据库 `2026-11-02 01:02:03.123456` 在 Asia/Shanghai 下旧读取返回 `09:02:03.123456Z`，Inventory 旧 Timestamp 写参被解释为前日 `17:02:03.123456`。旧 JAR 六服务实跑也在 User.createdAt 的 UTC 窗口断言失败（exit 1）。修复为 LocalDateTime 读写并显式按 UTC 解释，保持微秒。新增三项真实 JDBC 映射测试及一项真实库存预留保存/跨时区重读/幂等回归，覆盖 UTC、上海、洛杉矶。三项映射测试使用 SELECT CAST，不冒充持久化重启；Inventory 单测切换同一 JVM 的默认时区，实际进程重启另由 smoke 验证。
2. **订单恢复批次可能长期阻塞后续订单。** 原查询无序 LIMIT 50，持续超时且一轮处理超过退避间隔时可能反复选相同订单。现在聚合创建截止、支付截止、重试时间和租约到期，按最早到期时间、订单 ID 取批。新增 51 单真实 MySQL 查询回归：首 50 单重试时间推进但仍到期后，原遗漏订单进入下一批首位。测试仅作用于自身 UUID 并完成自身取消路径；HTTP 依赖为 scripted 夹具，只证明本地调度性质，不声称完成大积压真实 HTTP 压测。
3. **HTTP 输入错误被误报为服务故障。** 新增 MVC 回归在修复前 3 项失败：不支持 Content-Type/方法分别被报 500，不可满足的 Accept 缺少 JSON 错误体。修复后分别返回 415/405/406，使用现有 VALIDATION_ERROR、retryable=false；保留 Allow 等协议头。三项 MVC 回归和真实六服务 HTTP 断言均通过。

源码修改：`user-service/.../Users.java`、`product-service/.../Products.java`、`inventory-service/.../Inventory.java`、`cart-service/.../Carts.java`、`order-service/.../OrderCoordinator.java`、`service-support/.../Errors.java`（省略段均为 `src/main/java/local/ms/<对应包>/`）。Payment 业务源码未改。

测试修改：新增 UserMysqlTest、ProductMysqlTest、CartMysqlTest、ErrorsTest；扩展 InventoryMysqlTest、OrderMysqlTest。脚本修改：`scripts/smoke-four-services.py`、`scripts/smoke-six-services.py` 增加 `--jvm-timezone`、时间与协议错误断言，报告保存实际 JVM 时区。文档同步 README、ARCHITECTURE、API_CONTRACT、DATA_MODEL、ROADMAP、REQUIREMENTS、RUN_SIX_SERVICES、TEST_PLAN、TASK_LOG 及本次 MD/JSON。

## 实际验证

工作目录为仓库根，JDK21，既有 MySQL8.0.44 / 127.0.0.1:3306。未新建或重置 Schema，不修改密码，不删除现有业务数据。测试随机记录保留；只停止自己启动的 JVM。

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
$reviewSettings=@{}
foreach($line in Get-Content -LiteralPath .env) {
  if($line -match '^([A-Z][A-Z0-9_]*)=(.*)$') {
    $reviewSettings[$Matches[1]]=$Matches[2].Trim().Trim('"').Trim("'")
  }
}
foreach($service in @('USER','PRODUCT','INVENTORY','CART','ORDER','PAYMENT')) {
  foreach($part in @('URL','USER','PASSWORD')) {
    [Environment]::SetEnvironmentVariable(($service+'_IT_DB_'+$part),$reviewSettings[$service+'_DB_'+$part],'Process')
  }
}
foreach($name in @('ORDER_MIGRATION_USER','ORDER_MIGRATION_PASSWORD')) {
  [Environment]::SetEnvironmentVariable($name,$reviewSettings[$name],'Process')
}
.\mvnw.cmd -B -ntp verify
python -u scripts/smoke-six-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --jvm-timezone Asia/Shanghai
python -m py_compile scripts/smoke-four-services.py scripts/smoke-six-services.py
git -c core.autocrlf=false diff --check
```

| 实际命令/执行阶段 | 结果 | 原始记录 |
|---|---|---|
| 原始源码 Maven verify（启用既有 Inventory/Order/Payment MySQL 测试） | exit 0，82 项全通过；既有测试未捕获时区缺陷 | `.local/review-2026-11-02/verify-baseline.log` |
| 旧 JAR + 新时区断言的上述 smoke | exit 1，User.createdAt 超出真实 UTC 窗口 | `.local/phase1c-20261102T133701Z-1bff39/evidence.json`、`smoke-before-fix.log` |
| `.\mvnw.cmd -B -ntp -pl service-support '-Dtest=ErrorsTest' test`，修复前/后 | exit 1，3 项失败 / exit 0，3 项通过 | `http-errors-before-fix.log`、`http-errors-after-fix.log` |
| 修复后全 reactor verify，启用六模块 MySQL 测试环境变量 | **exit 0，90 项，失败/错误/跳过均 0，六个 Boot JAR 打包成功** | `.local/review-2026-11-02/verify-final.log`、各模块 Surefire XML |
| 修复后上述六服务 smoke，Asia/Shanghai | **exit 0，22 组 PASS、470 次实际 HTTP、6 个有界恢复场景** | `.local/phase1c-20261102T134008Z-b9a790/evidence.json`、`smoke-final.log` |
| 两脚本 py_compile；最终 diff --check | exit 0 | 本次终端执行记录 |

90 项明细：support 15、User 4、Product 5、Inventory 15、Cart 17、Order 20、Payment 14。真实 MySQL 共 29 项：User1、Product1、Inventory7、Cart1、Order12、Payment7。默认不设置环境变量会跳过这些测试，不应据默认 Maven 成功推断数据库验证通过。

本轮六服务实跑完成于北京时间 21:42:55。真实覆盖登录→浏览→Cart→冻结订单→预留→付款→确认/释放→查询，批量缺货回滚、同键并发创建、重复付款、库存竞争、pay/cancel、购物车编辑保护、金额注入/他人访问拒绝、禁用用户、FAILED/PROCESSING 持久计划、Payment 已成功但 Order 超时的 UNKNOWN/RESERVED、对账到 PAID、服务停机与重启、预留后 Order 保存失败补偿。HTTP 次数受轮询影响，与历史轮数不作为性能对比。

六个受控场景有真实实验 ID、目标、UTC 起止和恢复时间，见 JSON。仅绑定 loopback、启动配置 opt-in、延迟有界，按 fault-experiment 记录；不运行检测模型、不生成评价分数。日志有 460 条本轮关联记录，这是 traceparent/请求日志，不是 OTel span。故障期间测试代理向已断开的客户端回送 502 时出现 Windows 10053 栈，原始控制台保留；全部业务断言与最终退出均成功，没有把代理线程输出解释成业务服务失败或隐藏失败用例。

## 契约、数据库及残余边界

无服务边界、表结构、Flyway 迁移、数据所有权或业务状态机变化。UTC 修复落实已有时间含义；HTTP 协议错误的纠正状态在 API_CONTRACT 明确记录。没有修改历史业务行和持久幂等回执。若旧 Inventory 曾在非 UTC JVM 下运行，旧预留 expires_at 可能已偏移，需按 Order 原值另行只读核对；本次没有无依据批量平移或宣称已修复历史数据。

未运行：Compose/Docker/Testcontainers、干净库 V1→V2/checksum 破坏试验、MySQL 进程重启、IDEA GUI、全部 B-RACE 切点、15 分钟真实截止与支付 SUCCESS 竞争、持续负载/大积压压测、Prometheus/OTel 采集、检测 pytest、Vue lint/build。部分目录只有占位，没有相应实现；Compose 文件和独立 OpenAPI 尚不存在。本轮无法证明生产部署就绪或绝无 bug。

当前 Order 单实例；长期依赖故障仍会占库存并等待对账/补偿。恢复查询公平性改善不等于高吞吐调度。本轮保留全部原有未提交改动，未提交、推送、合并、改历史或重置数据库。

下一小任务：补充“真实支付截止到期与 Payment SUCCESS 竞争”的 HTTP 回归，覆盖 EXPIRED+CLOSED+EXPIRED 与 PAID+SUCCESS+CONFIRMED 两种合法终态。
