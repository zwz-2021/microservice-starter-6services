# 本次 User / Product 运行与验证

**本机开发环境已完成准备**：使用已有127.0.0.1:3306/MySQL8.0.44，直接选IDEA的 `user-service Local` / `product-service Local` 启动；配置、账号及密钥位置见 [LOCAL_DEVELOPMENT](LOCAL_DEVELOPMENT.md)。不要在本机重复执行下方仅适用于空环境的bootstrap/密钥生成操作。

IDEA逐步导入、两个Application配置、HTTP Client正反用例与数据库可视化复核见 [IDEA_VALIDATION](IDEA_VALIDATION.md)。

总目标保持六个独立业务服务；当前代码只包含 User、Product 两个业务服务。`service-support` 是普通依赖 JAR，没有主类、端口、数据库或业务持久层。没有实现另外四服务、检测模型和监控前端，没有 Compose 配置。

## 构建

Windows PowerShell，JDK 21，Maven Wrapper 固定 3.9.9，Spring Boot 3.5.16。首次构建需要 Maven Central 网络。

```powershell
$env:JAVA_HOME='D:/JDK/JDK21' # 按本机实际位置调整
.\mvnw.cmd -B -ntp verify
# 也可分别构建；-am 包含普通依赖模块
.\mvnw.cmd -B -ntp -pl user-service -am verify
.\mvnw.cmd -B -ntp -pl product-service -am verify
```

Surefire 执行 Maven 单元测试；`verify` 不会自动启动本机 MySQL 或执行下方跨进程 smoke，必须分别报告两类结果。没有使用 H2 替代 MySQL。

## 一条命令执行隔离真实验收

历史验收使用MySQL8.4.6。其旧ZIP/解压工具与datadir已按用户要求清理；未来要重跑隔离smoke需另行准备MySQL二进制路径，不使用正在开发的3306数据目录。需要Python3.11+与cryptography；脚本创建随机本地端口/账号/新datadir，不访问开发数据库。测试进程在finally中停止，数据与日志默认保留，不自行删除或repair；启动前应已完成Maven打包。

```powershell
python scripts/smoke-two-services.py --mysql-home 'C:/path/to/separate/mysql-8.4.6' --java-home D:/JDK/JDK21
```

每次输出 `.local/smoke-<UTC>-<随机值>/evidence.json`；其中只有脱敏检查结果、PID、端口。私钥/原始日志/数据库留在 ignored `.local`，不得提交。Windows 使用 `--no-monitor` 直接追踪真实 mysqld，使用 mysqladmin shutdown 停库，并检查监听端口关闭和前后 PID 不同，防止只停止监护进程却误报重启。脚本最后故意篡改该次隔离 Product 测试库的 Flyway checksum，验证启动拒绝；保留拒绝现场，不可把它当开发库复用。下次运行使用全新目录。

覆盖：V1→V2/重复启动、两个不同 PID、四数据库账号权限、注册/登录/密码哈希、JWT 与角色拒绝、状态管理、商品上下架/查询/版本冲突、批量整批拒绝、幂等并发和重放、独立启动、JVM 和 MySQL 重启持久化、CHECK 和 checksum 拒绝。不是六服务端到端验收。

## 手工启动开发实例

使用已有批准的本地 MySQL 8.4，默认仅绑定本机。复制 `.env.example` 为 ignored `.env`，替换全部占位符；四个数据库密码应分别随机生成，至少 32 位 hex/base64url。该文件不是自动加载文件，不要在终端打印它。下面仅导入简单 `NAME=value`，不支持引号/变量展开：

```powershell
Get-Content .env | ForEach-Object {
  if ($_ -match '^([A-Z][A-Z0-9_]*)=(.*)$') {
    [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
  }
}
# MYSQL_PWD 已在当前环境设为本机 bootstrap 账号的密码，脚本不会打印。
pwsh -File scripts/bootstrap-two-schemas.ps1 -MysqlExe 'C:/path/to/mysql/bin/mysql.exe'
Remove-Item Env:MYSQL_PWD
```

bootstrap 仅用于**全新** ms_user/ms_product，创建 app/migrate 四账号，host 固定 127.0.0.1；已存在库/账号就报错，不覆盖或重置。MySQL DDL 不原子，失败后检查局部状态，不盲目重跑。运行账号仅自库 SELECT/INSERT/UPDATE/DELETE；迁移账号另有自库 CREATE/ALTER/DROP/INDEX/REFERENCES。应用绝不使用 root。

用 OpenSSL 或可信本地密钥工具生成 RSA≥2048 位 PKCS#8 私钥和 X.509 公钥，放 ignored 目录；例如已有 OpenSSL 时：

```powershell
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out .local/private.pem
openssl pkey -in .local/private.pem -pubout -out .local/public.pem
```

User 启动环境提供 `.env.example` 中 USER_*、JWT_PUBLIC_KEY_PATH、JWT_PRIVATE_KEY_PATH、JWT_KID，另可提供一次性 ADMIN_USERNAME / ADMIN_PASSWORD；管理员创建只允许全新用户名，已存在 ADMIN 不修改密码，普通 USER 不会被提升。启动后从后续终端环境移除管理员密码。凭据不能写进 JAR 或命令参数。

在两个独立终端分别启动：

```powershell
# User 终端，默认 127.0.0.1:8081
& "$env:JAVA_HOME/bin/java.exe" -Duser.timezone=UTC -jar user-service/target/user-service-0.1.0-SNAPSHOT.jar
# Product 终端，默认 127.0.0.1:8082
& "$env:JAVA_HOME/bin/java.exe" -Duser.timezone=UTC -jar product-service/target/product-service-0.1.0-SNAPSHOT.jar
```

Product 环境仅提供 PRODUCT_*、JWT_PUBLIC_KEY_PATH、JWT_KID 及可选独立内部凭据，**不给 JWT 私钥、User 数据库或 ADMIN 密码**。两服务无需对方在线即可启动，Flyway 用独立迁移凭据应用 V1/V2。`GET /actuator/health` 只返回健康状态，不显示数据库详情。可通过 PORT/BIND_ADDRESS 覆盖，但本地测试保持 127.0.0.1。

`POST /api/users/register` 和 `POST /api/auth/login` 接收 username/password；用登录返回 Bearer token 请求 `/api/users/me`。商品公开查询 `/api/products`、`/api/products/{id}`，管理写入需 ADMIN token 与 Idempotency-Key，完整字段见 API_CONTRACT。内部接口未配置凭据即拒绝；仅此两个服务的 smoke 客户端会使用内部凭据，不生成其他业务服务。

限制：仅受控本机 HTTP；离开本机需 TLS 和部署安全配置。登录限流为单进程固定窗口，不是分布式防爆破方案。JWT 无刷新/即时统一撤销，其他服务现有 token 有最多 15 分钟加 30 秒时钟宽限的残留；User me/登录主动拒绝禁用用户。首版仅一个 kid，轮换待独立任务。不宣称公共生产部署就绪。
