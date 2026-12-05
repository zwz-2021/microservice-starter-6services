# Phase 0 架构决策与审核清单

## 2026-10-15 实施状态

用户以已确认 ARCHITECTURE/API_CONTRACT/DATA_MODEL/ROADMAP 明确授权仅实现 User/Product，本次无需重复设计批准。采用 JDK21、Boot3.5.16、Wrapper3.9.9、MySQL8.4.6 与 BOM 管理 Flyway11.7.2，Spring JDBC 显式 SQL（替代候选 JPA 持久层；不改 API 或所有权）。本次不添加 Compose；原生隔离 MySQL+双 JVM smoke 验证同样真实的 HTTP/权限/持久化。其余四服务及模型/前端不创建，ADR-003 的课程技术栈口径仍为后续事项。单 key JWT 的轮换未实现，不把历史五项清单视为需要再次阻止本次授权的门槛。具体证据和限制见 TASK_LOG。

日期：2026-10-11。用户已经确定六个真实业务服务及名称；以下工程选择是完整设计候选，尚未获得 Phase 0 审核，不代表已构建或兼容性实测。审核前不进入业务编码。

## ADR-000 六个真实业务服务

- 状态：用户约束已确定。
- 采用 user/product/inventory/cart/order/payment 六个独立 Spring Boot 进程、六个数据所有者。Gateway 和独立 Flask 检测平台不计数。
- 来源：最新版任务书 §4(5) 建议 6–10 模拟服务；六个真实业务服务及名称来自用户和 AGENTS.md。旧四服务方案废弃；两版任务书真实差异见 reference/phase0-source-comparison.md。

## ADR-001 单仓库六 Schema 和独立运行边界

- 状态：待审核；推荐采用。
- 本地共享一台 MySQL，六 Schema/六运行账号/六迁移账号，权限隔离；各服务独立 JAR/镜像/Flyway/测试。检测用独立 SQLite，不能访问业务库。
- 相比六个 MySQL 实例节省本地资源，但单 MySQL 故障会影响全部服务，实验应区分公共数据库故障与单服务注入；不能把共享实例说成隔离故障域。
- 不引入 Gateway、MQ、Redis、注册中心或跨库事务。本地通过 Compose DNS；未来扩展须另行评审。

## ADR-002 HTTP 与持久协调

- 状态：待审核；推荐采用。
- Order 先存意图/快照/固定请求与本地任务，再 HTTP 预留/支付。任务的租约、CAS、扫描、退避和幂等使重启可恢复；不依赖用户请求线程或内存队列。
- 选同步 HTTP+本地持久任务，而非引入 MQ/分布式事务框架；代价是明显的中间态、轮询和补偿逻辑。8 秒外部预算后返回 202，状态查询是必要客户端行为。
- 价格以创建时 Product 一次批量读为准，金额在首个快照提交后固定；不追溯涨价/下架。不提供创建订单时客户端价格和金额。

## ADR-003 任务书技术范围

- 状态：需用户/课程评分口径确认；不能宣称原文省略这些技术。
- 两版 §3 都列出 ELK/EFK、Prometheus、SQLite、Compose、PyTorch/TensorFlow；§4 检测功能明确 Rules/Statistics/Isolation Forest，没有深度模型功能门槛。
- 首版提案用结构化日志增量采集、Prometheus、SQLite、Flask、Pandas/scikit-learn，暂不引入 ELK/EFK 或深度框架。理由是单机资源和课程核心闭环；这不是任务书给予的豁免。
- 若技术栈项均须展示，应在独立小任务补充日志检索和深度框架演示，先更新资源计划/评价协议；不得擅自替换现有三检测器或增加基础设施。

## ADR-004 库存原子性及安全过期

- 状态：待审核；推荐采用。
- InnoDB 本地事务，预留头锁后按 productId 排序库存行锁，整批成功或回滚；confirm/release 本地原子且终态幂等。每 orderId 一个预留，release 可先建终态栅栏，防迟到 reserve。
- 不选择“Inventory TTL 到期即释放”：支付丢响应可能已成功，该做法导致已付款商品被再售。到期由 Order 先查询/关闭 Payment，再确认或释放。
- 代价：Order/Payment 宕机时库存滞留，恢复对账；超过 5 分钟标记人工关注，任务持续重试。初始创建预算 60 秒、支付期限 15 分钟、扫描 5 秒，均为可配置工程值，不是任务书指标。

## ADR-005 持久确定性模拟支付

- 状态：待审核；推荐采用。
- 每 orderId 唯一支付；默认 SUCCESS。local/test 启动配置固定 SUCCESS/FAILED、0–30 秒完成延迟，首建保存计划和版本，重启不抽样。外部用户不能指定结果/金额。
- PROCESSING→SUCCESS/FAILED/CLOSED，UNKNOWN 只是 Order 未知观察。关闭不存在支付时保存 CLOSED 栅栏；与 create/settle 同行锁串行，先处理到期结果，已 SUCCESS 不能关闭。
- 支付 SUCCESS 优先于已接受但尚未完成的取消；付款后确认库存失败继续 STOCK_CONFIRMING。单订单失败后不重新付款；无退款/支付后取消，用户需新建订单。此限制避免首版同时建设退款状态机，需审核是否符合演示需求。

## ADR-006 认证和授权

- 状态：待审核；推荐本地方案。
- User 签 RS256 JWT（15 分钟），其他服务配置公钥本地验签；USER/ADMIN 分角色，资源取已验签 sub。新建/新支付检查用户 ACTIVE，恢复任务使用服务身份。
- 内部 `X-Service-Token` 每调用服务独立凭据+路径白名单+网络限制；不把用户 JWT 当服务身份。跨主机再引入 TLS/mTLS。私钥/服务密钥/admin 初始密码不写入仓库。
- 无 refresh token/即时统一撤销。用户禁用后其他资源接口可能仍受 15 分钟旧 token 访问，User me 拒绝禁用状态，Order 主动拒绝新创建/新支付；此残留窗口需审核。公钥轮换保留新旧 kid 至最长 token 寿命结束，各服务更新配置。

## ADR-007 购物车版本和结算清理

- 状态：待审核；推荐采用。
- 创建订单需 cartVersion，同键固定快照；购物车只存商品 ID/数量。付款后，仅 quantity+itemRevision 仍等于购买快照的项被删除，修改过的整项保留；清理失败不回滚支付。
- 比全车清空安全，代价是购买期间加量/编辑后旧商品可能仍在车内，用户可手工处理；首版不实现跨服务锁车或减量推测。

## ADR-008 技术版本与兼容证据

- 状态：候选已查官方文档，待构建/镜像实测，不把文档支持称为环境验收。
- 查询日期：2026-10-11。网页是滚动版本；Phase 1 前复核安全更新并记录最终锁文件/镜像 digest。

| 组件 | Phase 0 候选 | 官方证据/验证门槛 |
|---|---|---|
| Java | JDK 21 LTS，六服务编译 release=21 | Boot 3.5.16 官方要求 Java≥17、兼容至 25，故 21 在支持区间；本机检测到路径为 JDK25，不证明安装了 21 |
| Spring Boot | 3.5.16；Spring MVC、Security、Actuator、Data JPA/事务、RestClient | [系统要求](https://docs.spring.io/spring-boot/3.5/system-requirements.html)；保持原定 3.x 路线，不因为官网有 4.x 就升级主版本 |
| Maven | Wrapper 固定 3.9.9，分服务模块构建 | Boot 要求≥3.6.3；[Maven 3.9.9 发布说明](https://maven.apache.org/docs/3.9.9/release-notes.html)；Phase 1 提交 Wrapper 并实测 JDK21 |
| Spring Framework/Security/驱动 | 全部服从 Boot 3.5.16 BOM | 官方 [依赖坐标](https://docs.spring.io/spring-boot/3.5/appendix/dependency-versions/coordinates.html) 列 Framework/Security/Connector，禁止手工混配主版本；resolved dependency tree 记录为最终证据 |
| HTTP 客户端 | Spring RestClient，显式请求总截止时间 | [Spring 官方 REST 客户端](https://docs.spring.io/spring-framework/reference/integration/rest-clients.html)；连超时/读超时不等于总预算，需测试 |
| MySQL | 8.4 LTS 系列，落地前锁具体补丁和 digest | [8.4 发布说明](https://dev.mysql.com/doc/relnotes/mysql/8.4/en/)；[CHECK 约束](https://dev.mysql.com/doc/refman/8.4/en/create-table-check-constraints.html)支持 ENFORCED；集成测真实约束/锁/权限 |
| Flyway | BOM 管理 core + org.flywaydb:flyway-mysql（所查 BOM 11.7.2） | [Flyway MySQL 文档](https://documentation.red-gate.com/flyway/reference/database-driver-reference/mysql)明确独立模块；页面“Verified Versions”非本项目实测，必须以候选 MySQL 做 V1/V2 测试 |
| Docker Compose | v2；健康检查+profile，镜像明确版本+digest | [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)：启动不保证就绪，依赖 mysql service_healthy；实际 config 和冷启动烟测留待实现 |
| Python/Flask/检测依赖 | Python 3.11 候选；Flask/Pandas/scikit-learn/SQLite | Phase 3.2 已用 CPython 3.13.13 验证采集与可用性规则，运行依赖为标准库；pytest 9.2.0 及传递依赖按 wheel 哈希锁定。后续 API 和模型另行锁定所需依赖。[环境与复跑命令](../detection-platform/README.md) |
| Vue/监控/追踪 | Vue 3；Prometheus；可选 OTel Java Agent/Jaeger | Phase 2/4 冻结补丁版本/digest/Node 版本及构建证据；不声称这些组合已验证 |

JWT 校验依据 [Spring Security JWT 文档](https://docs.spring.io/spring-security/reference/servlet/oauth2/resource-server/jwt.html)，本项目显式校验 issuer/audience/算法/exp，不依赖 User 在线拉公钥。此处只锁定本阶段涉及的业务技术候选，后续检测/前端版本不虚构兼容结果。

## ADR-009 API 与数据库兼容

- 状态：待审核；推荐采用。
- 草案当前无运行调用者/持久数据库，六服务 v1 按 API_CONTRACT 冻结；后续破坏性变更走 v2，先提供者新增再消费者迁移。状态扩展先升级消费者，未知状态保留处理中并告警。
- Flyway 每 Schema 独立历史，已应用脚本不改；expand/backfill/contract，应用只 validate；不自动 clean/baseline/reset，DDL 失败先演练恢复。DB 迁移目录及独立测试见 DATA_MODEL。

## Phase 0 审核需要确认的取舍

审核建议按以下五项记录“接受”或具体修改，不能把已确定的六服务数量再次当成待选择项。此清单是审核输入，没有阻止本阶段文档工作。

1. **课程技术栈口径**：是否接受首版结构化日志+三检测器，ELK/EFK 和 PyTorch/TensorFlow 以后按评分要求补充？若强制，需扩展已批准范围。
2. **一致性与过期**：是否接受库存到期由 Order 关闭/对账支付后释放、宕机暂占库存及 202 轮询流程？建议接受以防支付后库存再售。
3. **支付业务范围**：是否接受每订单一次模拟支付、SUCCESS 优先、无退款和支付后取消、失败需新订单？
4. **本地部署和安全**：是否接受一台 MySQL 六 Schema、JDK21/Boot3.5.16/Flyway 候选、localhost 端口 8081–8086、JWT 15 分钟及内部服务凭据方案？镜像补丁/digest需 Phase 1 实测后冻结。
5. **购物车行为**：是否接受服务器下单价格、cartVersion 冲突重试、付款后仅清理未编辑条目？

Gate 0 只有用户审核通过才放行。下一小任务是审核这些取舍并按意见修改文档；通过后再单独执行 `prompts/01-business-first-slice.md` 的 User 最小持久化纵切片，不自动开始。
