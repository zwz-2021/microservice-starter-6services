# 六服务本机运行

2026-11-06 可按[本地 Compose 说明](../infrastructure/README.md)启动隔离的六服务、Prometheus 和 Jaeger。沿用本页原生启动方式时，六服务也会输出 JSON 并在各自端口提供 `/actuator/prometheus`。若要记录真实 Trace，先启动带[本项目配置](../infrastructure/jaeger/config.yml)的本机 Jaeger，再为每个服务指定已校验的 Agent。例如 `.\scripts\run-local-service.ps1 cart -JavaAgent .local/observability-tools/opentelemetry-javaagent-2.33.1.jar`。该启动方式使用服务自己的 OTel 名称和回环 OTLP HTTP 接收端。

2026-11-02 重新复核与修复见 [后端复核报告](validation/backend-review-2026-11-02.md)。smoke 新增 `--jvm-timezone Asia/Shanghai` 可复现非 UTC JVM 场景；默认 UTC，报告记录实际值，首次启动/重启/单独启动均沿用。当前代码的 UTC 读写不再依赖 JVM 默认时区，日常 runner 仍显式使用 UTC。完整真实 MySQL 测试须映射六服务的 `*_IT_DB_*`，不能把默认跳过视作通过。

本次在同一 Maven 工程新增 Order/Payment，目录和既有四服务一致：独立 pom、Spring Boot main、JDBC、Flyway V1/V2、单元/数据库测试和独立启动配置。只使用本机 MySQL8.0.44/3306，无真实资金、MQ 或 Kubernetes。

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp clean verify
```

分别在六个终端启动：

```powershell
.\scripts\run-local-service.ps1 user
.\scripts\run-local-service.ps1 product
.\scripts\run-local-service.ps1 inventory
.\scripts\run-local-service.ps1 cart
.\scripts\run-local-service.ps1 order
.\scripts\run-local-service.ps1 payment
```

IDEA Reload 根 pom 后也可选择六个 `*-service Local` 配置；新增两个配置在 ignored `.idea/runConfigurations/OrderService_Local.xml` 和 `PaymentService_Local.xml`，沿用已有配置模式。根 `.env` 不由 Spring 自动读取，runner 只给各子进程注入需要的变量；修改 `.env` 后需同步 IDEA 对应变量。

| 服务 | 本机端口 | Schema | 运行 / 迁移账号 |
|---|---|---|---|
| User | 8081 | ms_user | user_app / user_migrate |
| Product | 8082 | ms_product | product_app / product_migrate |
| Inventory | 8083 | ms_inventory | inventory_app / inventory_migrate |
| Cart | 8084 | ms_cart | cart_app / cart_migrate |
| Order | 8085 | ms_order | order_app / order_migrate |
| Payment | 8086 | ms_payment | payment_app / payment_migrate |

健康检查路径均为 `/actuator/health`。每服务独立 JVM、数据库和权限；JWT 私钥只分配 User。新增四个数据库密码各自随机，保存在 ignored `.env` 与 IDEA 本机配置。运行账号只有自库 SELECT/INSERT/UPDATE/DELETE，迁移账号另有自库 DDL 权限。

Order 配置 `USER_BASE_URL/PRODUCT_BASE_URL/INVENTORY_BASE_URL/CART_BASE_URL/PAYMENT_BASE_URL`。支付与预留以认证内部 HTTP 调用协调，金额只从固化订单快照取得。Payment 默认固定 SUCCESS；`PAYMENT_SIMULATION_OUTCOME=FAILED` 或 `PAYMENT_SIMULATION_DELAY_SECONDS=1..30` 只允许在 `SPRING_PROFILES_ACTIVE=local/test` 使用，计划结果和完成时间持久化，重启和修改默认配置不能重新抽样。`ORDER_FAIL_AFTER_RESERVE_ONCE=true` 是 local/test 且 loopback 的一次性受控保存回滚注入，日常运行保持 false。

本机已增量完成 ms_order/ms_payment 和四个限定账号的创建，不要重复 bootstrap。原四库、账号密码和 root 密码未变；不自动 DROP/重置任何库。若未来从已有四服务环境新增两个服务，进程环境先提供 `MYSQL_PWD`，再执行：

```powershell
python scripts/configure-phase1c-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
```

bootstrap 不保存 root 密码，已有新库、账号或新服务凭据时拒绝覆盖；MySQL DDL 不具备整批回滚，随机凭据会先保存在 ignored `.env`，异常后必须检查保留现场。

真实六进程验收命令：

```powershell
python -u scripts/smoke-six-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21
```

smoke 使用随机端口、随机业务 ID 和真实 MySQL，保留测试记录，不重置数据，只停止自己启动的 JVM。Windows 子进程隐藏窗口。最后分别只启动 Order 和 Payment，验证其他五个业务进程离线时仍可各自健康启动，然后停止。它覆盖真实 HTTP 业务链、权限、并发创建/支付/库存竞争、取消、金额篡改、订单快照与购物车并发编辑、固定失败支付、PROCESSING 持久化、服务停机和重启恢复，以及库存预留成功后的订单本地保存回滚补偿。

超时用例由仅绑定 loopback 的透明代理将请求转发到真实 Payment，收到真实结果后将完整响应延迟5秒；测试进程仅在内存中开启有截止时间的延迟开关，没有公开故障控制接口。它验证 Payment 已 SUCCESS 但 Order 读超时后仍 UNKNOWN、库存 RESERVED，恢复后真实查询对账到 PAID。日志与 evidence 位于 ignored `.local/phase1c-*`，包含实际 PID、HTTP 状态、脱敏 requestId、traceparent 对应 traceId 与故障 UTC 起止/恢复记录；这些是请求关联日志，不声称已导出 OpenTelemetry/Jaeger spans。最终验收结果以实际运行的 validation 记录为准。
