# 本地环境清单（Windows）

## 2026-11-06 本地观测栈

六业务容器、MySQL、Prometheus 与 Jaeger 已在隔离 Compose 项目实测。开发库与测试卷分别保存；版本、凭据准备、宿主端口与停机恢复命令见[基础设施说明](../infrastructure/README.md)，本轮运行结果见[验收报告](validation/observability-2026-11-06.md)。以下为此前阶段的环境记录。

## 2026-10-23 六服务入口

同一本机 MySQL3306 已按增量方式配置六 Schema/十二个受限 app/migrate 账号与六份 ignored IDEA Local 配置。使用 JDK21、根 Maven Wrapper，依 [RUN_SIX_SERVICES](RUN_SIX_SERVICES.md) 构建并启动。根 `.env` 由 PowerShell 启动脚本或 IDEA 环境装配，不是 Spring 自动加载；非默认模拟与故障仅显式 local/test 配置。下面两服务记录是历史，不应重复 bootstrap 既有库。

## 2026-10-15 当前可执行入口

本机已按用户指定配置127.0.0.1:3306/MySQL8.0.44，ms_user/ms_product、四账号、JWT密钥、根.env、IDEA两个启动配置和HTTP Client私有环境均已生成；按 [LOCAL_DEVELOPMENT](LOCAL_DEVELOPMENT.md) 直接使用。JDK21.0.10、Wrapper3.9.9；真实两JAR迁移/HTTP/权限/重启检查已通过。旧smoke数据/密钥/日志及MySQL8.4.6下载工具已依授权删除，历史脱敏证据已归档，不再复用旧随机端口或.local/tools路径。Docker/Compose仍未验证；其他四服务未创建。以下候选段保留为Phase0历史规划。

## 推荐选其一，避免混用
**方案 A：Windows 原生 Codex + IDEA/PowerShell + Docker Desktop。** 适合 Java 熟悉的本地开发环境。仓库放 Windows 路径；使用原生 JDK、Maven、Node、Python，Docker Desktop WSL2 后端。

**方案 B：WSL2 Ubuntu + Linux Codex CLI + VS Code/IDEA Remote + Docker Desktop 集成。** 多容器、Python、Shell 一致性更好；仓库放 `/home/<user>/code`，不要放 `/mnt/c` 以避免 I/O 开销。Codex WSL 的用户配置通常与 Windows 原生配置分开。

只在一种方案中使用仓库运行 Codex、构建、测试与安装依赖，避免双环境版本不一致。

## 验证命令
```text
git --version
codex --version
java -version
mvn -version
python --version
node --version
npm --version
docker version
docker compose version
```

在 WSL 方案可按官方指引安装 CLI；在已经有 Codex 的 Windows 环境，不必重新安装。网络、镜像源和环境冲突时先单独解决，不让 Codex在项目代码中硬编码网络代理地址。

## CLI 使用
- 在仓库根目录启动 `codex`；已经有 `AGENTS.md`，无需再运行 `/init` 覆盖它。
- 检查权限模式，日常使用 `approval_policy = "on-request"`、`sandbox_mode = "workspace-write"`。
- 不使用 `danger-full-access` 作为日常默认设置。安装依赖、启动 Docker、访问网络可能需要授权。
- 不要把真实 `.env`、私钥、JWT 密钥提交到 Git；只保留 `.env.example`。

## 版本固定
最终技术栈版本应在 Phase 0 与 Codex 核对后写入 `docs/DECISIONS.md`；使用 Maven wrapper、`requirements.txt`/锁文件、npm lockfile。模板不捏造已验证的依赖版本。

## Phase 0 环境与端口方案（待审核）
- 六业务端口依次为 User 8081、Product 8082、Inventory 8083、Cart 8084、Order 8085、Payment 8086；调试只绑定 127.0.0.1。Payment 默认只在 Docker 网络可见。
- Flask 5000、Prometheus 9090、Vue 开发 5173/发布预览 8080；可选 Jaeger UI 16686、OTLP 4317/4318。MySQL 默认仅容器内部 3306，需要调试时显式绑定 127.0.0.1:3306。
- 端口是设计，未实测占用或启动；正式执行 `up` 前检查 Windows TCP 监听，冲突时调整宿主映射并记录，不临时更改服务内合同。
- 业务基础 Compose 为 MySQL+六业务容器，monitoring/tracing 是额外 profile；服务只依赖 MySQL 健康并能独立启动。`depends_on` 不代替业务请求的超时处理。
- Java 候选为 JDK21、Spring Boot3.5.16、Maven Wrapper3.9.9；MySQL8.4候选与Flyway BOM版本及官方证据见 DECISIONS ADR-008。当前只是计划，实际版本/镜像digest/依赖树在Phase1冻结。

## 六服务配置与密钥计划

旧共享账号示例已替换为分服务模板，本机User/Product的.env及独立账号现已生成。不要把已配置的两服务环境误认为六Schema全部完成；下表其余项仍是全项目后续规划：

| 配置类别 | 待创建项 | 约束 |
|---|---|---|
| 数据库 | 每服务独立 JDBC URL、运行用户名/密码、迁移用户名/密码 | Schema固定ms_user/ms_product/ms_inventory/ms_cart/ms_order/ms_payment，运行账号不跨库/DDL |
| 服务地址 | USER/PRODUCT/INVENTORY/CART/PAYMENT_BASE_URL | 容器地址用服务名及8081–8086，不使用容器里的localhost调用别人 |
| JWT | User私钥secret路径、kid；五服务公钥只读配置 | 私钥仅User，RS256/issuer/audience固定，无已知默认密钥 |
| 内部身份 | 每caller随机服务凭据、receiver路径白名单 | 不共享万能token，不保存到任务payload或日志 |
| 管理账号 | 专用本地初始化输入 | 无固定公开密码，不允许用户注册ADMIN |
| 协调 | 创建60s、支付15min、扫描5s、超时/退避/人工关注阈值 | 配置可覆盖但必须有界，修改前核对契约测试 |
| 本地模拟/注入 | 固定模拟结果/延迟；FAULT_INJECTION_ENABLED=false | 模拟不接真实资金，故障控制仅local/test、鉴权/网络受限及最大持续时间 |

使用 ignored `.env`、`.env.test` 或secret文件，示例只留占位符；镜像不包含秘密，Git不提交用户数据/原始token。持久MySQL/SQLite/模型卷保留，不自动reset或`down -v`。测试独立Compose项目/端口/数据卷，不能把开发数据库挂载给重建测试。

## 真实验收凭证
- 每项集成测试记录实际运行命令、日期、exit code、必要日志和独立服务访问结果。
- 不要使用静态 JSON 文件冒充实时 Prometheus 查询数据。
