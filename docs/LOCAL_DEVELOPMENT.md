# 本机开发环境（已配置）

## 2026-10-23 Phase 1-C 增量配置

同一本机 MySQL8.0.44/3306 已新增 ms_order/ms_payment 及 order_app/order_migrate/payment_app/payment_migrate，均仅自库权限。根 ignored `.env`、Order/Payment 两份 ignored IDEA Local 配置已补齐，默认 8085/8086；运行脚本只装配本服务环境，User 私钥和管理员口令不分发到新服务。root 密码未保存，原四库/凭据/数据未重置。六服务最新入口见 [RUN_SIX_SERVICES](RUN_SIX_SERVICES.md)，实际验证见 TASK_LOG；下方记录保留历史范围。

## 2026-10-23 Phase 1-B 增量配置

已在同一本机 MySQL8.0.44/3306 新增 ms_inventory/ms_cart，分别 inventory_app/inventory_migrate、cart_app/cart_migrate，均限定 127.0.0.1 和自库权限。`.env` 增加两服务的 JDBC、四个随机密码及 PRODUCT_BASE_URL；原 User/Product 凭据、JWT 密钥、管理员和内部 caller token 继续使用。没有修改 root 密码或重置旧库。

新增 ignored IDEA `inventory-service Local` / `cart-service Local`，默认端口 8083/8084，结构与前两个服务相同。具体构建/启动/四进程验收入口见 [RUN_FOUR_SERVICES](RUN_FOUR_SERVICES.md)。数据库中会保留本次使用随机业务ID创建的验收记录，未自动清理。以下 10-15 内容为 Phase 1-A 历史配置记录；当前业务服务是四个，Order/Payment 待后续任务。

2026-10-15：按用户指定，使用已有的 **127.0.0.1:3306 / MySQL 8.0.44**。没有安装或重启数据库服务，没有更改root密码，也没有动其他业务库（包括服务器原有的test库）。当前只创建User/Product；六服务总目标不变。

## 已创建资源

| Schema | 运行账号（仅自库DML） | 迁移账号（仅自库DDL/DML） |
|---|---|---|
| ms_user | user_app@127.0.0.1 | user_migrate@127.0.0.1 |
| ms_product | product_app@127.0.0.1 | product_migrate@127.0.0.1 |

运行权限为SELECT/INSERT/UPDATE/DELETE；迁移账号另外具备CREATE/ALTER/DROP/INDEX/REFERENCES。四个密码独立随机生成，保存在根`.env`，应用不使用root。两库已各自运行Flyway V1/V2，已有users或products、api_dedup和flyway_schema_history。连接时使用127.0.0.1、3306，各自账号和Schema。

JWT采用同一RSA-3072密钥对，PKCS#8私钥与X.509公钥：

```text
D:/SchoolWork/microservice-starter-6services/.local/development/jwt/private.pem
D:/SchoolWork/microservice-starter-6services/.local/development/jwt/public.pem
```

User使用私钥签发，Product只分配公钥；kid与绝对路径已写入`.env`。三个内部caller凭据均分别随机生成。root密码仅用于本次bootstrap进程的MYSQL_PWD，没有写入`.env`、脚本、IDEA或HTTP Client文件。

本地管理员用户名为 **local_admin**，密码见`.env`的ADMIN_PASSWORD。该账号已通过User启动初始化落库，角色ADMIN。普通注册不能提权。修改`.env`的ADMIN_PASSWORD不会自动修改已有管理员密码，不能用重新初始化当密码重置方法。

## 在IDEA启动

已生成两个**被Git忽略的本机配置**：

```text
.idea/runConfigurations/UserService_Local.xml
.idea/runConfigurations/ProductService_Local.xml
```

1. 用根pom.xml导入/Reload Maven，Project SDK、Maven Importer/Runner选择JDK21。
2. 在Run下拉框选择 **user-service Local**，点击Run；再选择 **product-service Local**。
3. 配置已写明JDK21绝对路径、main类、模块、工作目录、UTC和各自环境；User端口8081，Product端口8082。Product配置不含User数据库凭据、私钥或管理员密码。
4. 若IDEA没有自动出现配置，打开Run → Edit Configurations检查，或重新加载工程。若模块名被IDEA加了父工程前缀，选择包含对应main类的实际模块。

根`.env`不会被Spring自动加载；本次生成的IDEA配置已复制所需变量，因此可以直接使用。日后修改`.env`时，也应同步修改两个Run配置中对应变量，不能假设自动同步。配置包含本机凭据，不要取消Git忽略或勾选共享到仓库。

启动后检查：

- User：`http://127.0.0.1:8081/actuator/health`。
- Product：`http://127.0.0.1:8082/actuator/health`。
- 商品：`http://127.0.0.1:8082/api/products`。

本次验证结束后两个Java进程已停止，端口8081/8082已释放；本机MySQL3306保持运行，供你在IDEA启动应用。

## HTTP Client / Navicat

`scripts/http-client.private.env.json` 已填好local环境管理员信息并被Git忽略。打开 `scripts/idea-two-services.http`，选择 **local** 环境，从01顺序运行；会注册普通用户、创建商品、改价下架并检查失败用例，因而产生你自己的手工验证数据。本次配置验证没有自动运行这些会留下样例数据的19请求。

在Navicat或IDEA Database中增加两个连接：127.0.0.1:3306，各用user_app/product_app和`.env`对应密码。运行账号访问另一Schema、或执行DDL应被拒绝；查看自身表即可。当前users仅有真实本地管理员一行，products/api_dedup均为空。

完整IDEA操作与排错见 [IDEA_VALIDATION](IDEA_VALIDATION.md)；接口字段见 [API_CONTRACT](API_CONTRACT.md)。

## 本次实际验证

通过两份独立JAR和JDK21真实启动（没有声称在IDEA界面点击运行）：

- 两个JVM健康检查，MySQL8.0.44上的Flyway V1/V2与重复启动校验。
- 四账号跨库读拒绝、运行账号跨库写/DDL拒绝；MySQL实际拒绝零价格CHECK。
- 本地管理员登录、JWT、me、内部状态读；Product离线公钥验签并执行授权/输入拒绝；公开商品查询。
- JVM重启后管理员ID保持不变；最后只有一个管理员，无样例用户/商品/幂等记录。
- 验证进程清理，3306原有数据库服务继续运行。

10组检查PASS，脱敏记录见 [本机开发验证证据](validation/local-development-2026-10-15.evidence.json)。这次没有重跑原11个Java单测，没有执行IDEA HTTP Client界面、Compose、其他四服务或六服务E2E；先前MySQL8.4.6完整双进程验收仍是历史证据，不等同本次全部重测。

## 清理与后续维护

用户授权后已删除四套旧smoke datadir/旧测试密钥、旧临时检查文件/日志、MySQL8.4.6测试ZIP和解压工具。本机3306上没有项目smoke库；没有因为名称相似删除已有test或其他库。保留旧验收的脱敏归档 [phase1a证据](validation/phase1a-2026-10-15.evidence.json) 及文字报告。当前`.local/development`是**正在使用的开发密钥与配置记录**，不能当smoke残留再次清理。

新增 `scripts/configure-local-development.py` 可在未来全新机器上生成同类配置；需要MYSQL_PWD提供bootstrap凭据，并指定mysql客户端、JDK路径。它会拒绝覆盖既有.env、密钥、项目账号或Schema；本机已完成，不要再次执行。

```powershell
# 仅全新环境；本机不需要重跑。bootstrap密码通过进程环境提供，不写入命令参数。
python scripts/configure-local-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
```

新库/账号DDL失败可能部分提交，脚本提前保存生成凭据方便检查；不自动DROP/重置/旋转密码。配置、密钥、IDEA本地配置与HTTP私有环境均在Git忽略范围，文档与公开示例不包含真实密码。
