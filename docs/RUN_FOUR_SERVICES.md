# 四服务本机运行（Phase 1-B）

本阶段新增 Inventory/Cart，沿用 User/Product 的 Maven 子模块、独立 Boot Application、JDBC、Flyway V1/V2 和 app/migrate 分离账号。Order/Payment 尚未实现。MySQL 使用本机 127.0.0.1:3306 / 8.0.44；无需 Docker、Redis、Kafka。

## 构建和启动

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp clean verify
```

IDEA Reload 根 pom 后，使用四个已生成的 **user-service Local / product-service Local / inventory-service Local / cart-service Local** 配置。新配置位于 ignored `.idea/runConfigurations/InventoryService_Local.xml` 与 `CartService_Local.xml`，各自仅含本服务数据库凭据、JWT 公钥、Order 内部身份及 Product 调用身份。使用 JDK21。修改 `.env` 后需要同步 IDEA 配置中的对应值。

也可在四个独立 PowerShell 终端分别运行：

```powershell
.\scripts\run-local-service.ps1 user
.\scripts\run-local-service.ps1 product
.\scripts\run-local-service.ps1 inventory
.\scripts\run-local-service.ps1 cart
```

脚本只为当前进程装配本服务需要的 `.env` 变量并在前台执行 JAR；Ctrl+C 停止该服务。Spring 自身不会自动读取根 `.env`。Java 安装位置不同可传 `-JavaHome`。IDEA 临时空环境 Application 配置也不会自动读取 `.env`，应选择 Local 配置。

| 服务 | 健康检查 | 自有 Schema / 运行账号 / 迁移账号 |
|---|---|---|
| User | http://127.0.0.1:8081/actuator/health | ms_user / user_app / user_migrate |
| Product | http://127.0.0.1:8082/actuator/health | ms_product / product_app / product_migrate |
| Inventory | http://127.0.0.1:8083/actuator/health | ms_inventory / inventory_app / inventory_migrate |
| Cart | http://127.0.0.1:8084/actuator/health | ms_cart / cart_app / cart_migrate |

Inventory/Cart 只在初始化库存、新增/增加购物车商品时依赖 Product HTTP；Product 离线仍可独立启动与检查自身数据库健康。`PRODUCT_BASE_URL` 默认 `http://127.0.0.1:8082`。请求日志含 requestId、方法、路径、状态和耗时，不记录密码、请求正文或 token。Actuator 仅开放 health。

## 数据库与配置

新服务对应 `.env` 的 `INVENTORY_DB_* / INVENTORY_MIGRATION_* / CART_DB_* / CART_MIGRATION_*`；每服务密码独立随机，迁移账号与运行账号权限分离。仅新增 ms_inventory/ms_cart，不重建旧库、不重置密码。数据库持久保留；重复启动只校验已应用迁移。

本机已配置完成，不要重复运行 bootstrap。全新 Phase 1-A 环境需要增量创建两库时，可设置进程环境 MYSQL_PWD 后执行以下命令；已有新库、账号或配置时脚本拒绝覆盖。bootstrap 密码不保存。

```powershell
python scripts/configure-phase1b-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
```

## 重复验收

```powershell
python -u scripts/smoke-four-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21
```

smoke 选择随机端口、启动四个真实 JVM、连接各自 MySQL Schema；通过真实 Product HTTP 校验商品。它只停止自己启动的 JVM，不停止 MySQL，也不删除/重置数据。每轮创建随机业务测试记录并保留，日志与脱敏 evidence 位于 ignored `.local/phase1b-*`。报告结果以实际执行为准，当前本次证据见 [Phase 1-B 验证记录](validation/phase1b-2026-10-23.md)。

Inventory 超期仍保持 RESERVED，以防未来支付未知时错误释放；只有经过认证的 Order 身份可以确认或释放。此阶段使用 HTTP 测试客户端验证这些协议，没有实现 Order/Payment 业务。
