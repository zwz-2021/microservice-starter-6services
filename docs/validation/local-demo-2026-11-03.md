# 2026-11-03 本地账号、商品与库存重建验收

用户明确要求替换管理员、删除普通用户并生成50个手机号账号，全部用户 id=username，清空商品并创建50个完整商品及库存；随后明确同意一并清空购物车、订单、支付和库存预留等本地测试交易记录。具体手机号和密码只在 ignored `.env`/`.local` 中保存，不复制进本报告。

## 实现与文件

- `service-support/.../Checks.java`、`SecurityConfiguration.java`：用户身份兼容规范 UUID 与 `[a-z0-9_]{3,32}` 账号 ID，JWT 仍校验签名、issuer/audience/角色等；商品/订单等资源继续要求 UUID。
- `user-service/.../Users.java`、`application.yml`、`cart-service/.../Carts.java` 与对应 Security/Users/Carts 测试：User 管理/内部状态与 Cart snapshot/cleanup 支持账号型 userId。公开注册仍生成 UUID、密码10–72字节；只有显式本地开关和 local/test profile 同时启用时，登录和管理员初始化支持6–72字节。
- `frontend/src/validation/identity.ts`、`identity.test.ts`、两种登录页面与 `admin/UsersView.vue`：分离登录和注册密码校验，支持管理员操作手机号 ID。
- `scripts/reset-local-demo.py`、`test_reset_local_demo.py`：默认只读计数；显式两参数后先备份六库，逐库事务清理旧业务和幂等记录，再写1个管理员+50个用户；检查路径、账号/商品清单、schema/表集合、监听端口和备份期间计数变化，保留 Flyway。故障记录已提交与结果未知的 schema，不自动重试/恢复。
- `scripts/populate-local-demo.py`、`test_populate_local_demo.py`：通过真实 Product/Inventory 管理 API 创建和初始化；发送前持久化原 body/key，断点恢复仍用原请求；逐项核验商品/库存及51次真实登录，日志不输出凭据或手机号。
- `scripts/smoke-four-services.py`、`test-frontend.py`、`frontend/tests/e2e/local-demo.spec.ts`：User 子进程传入本地策略，增加可选本地清单浏览器场景并脱敏日志。默认浏览器场景保持原入口，新场景须显式指定清单。
- 更新 API_CONTRACT/ARCHITECTURE/DATA_MODEL、FRONTEND、README、`.env.example` 和 TASK_LOG；新增 [本地演示数据维护](../LOCAL_DEMO_DATA.md)。无新增 SQL/Flyway 迁移，没有提交、推送或更改服务/数据库归属。

## 实际验证

```powershell
# JDK21；将ignored .env的六服务 DB_* 仅在内存映射到 *_IT_DB_*，另提供Order迁移凭据。
.\mvnw.cmd -B -ntp verify
# frontend/，使用已安装Node24。
npm.cmd run lint
npm.cmd test
npm.cmd run build
# 根目录；pytest安装在ignored隔离环境，不改系统Python。
& .local/pytest-env/Scripts/python.exe -m pytest scripts/test_reset_local_demo.py scripts/test_populate_local_demo.py -q
python -m py_compile scripts/reset-local-demo.py scripts/populate-local-demo.py scripts/test-frontend.py scripts/smoke-four-services.py
python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe --demo-manifest .local/demo-seed/manifest.json
git -c core.autocrlf=false diff --check
```

- 全仓 Maven **exit0，107项通过，含30项真实MySQL，0失败/错误/跳过**，日志 `.local/demo-seed/maven-verify-mysql.log`。最初未注入IT环境的构建有30项跳过，仅视为77项通过；随后按以上配置实跑全部107项，不把跳过算通过。
- Vue lint、TypeScript/Vite build **exit0**；Vitest **7文件/43项通过**，日志 `.local/demo-seed/frontend-{lint,test,build}.log`。仍有 Element Plus 约923kB分块提示，未声称做过性能优化或基准测试。
- pytest **exit0，23项通过、24个子用例通过**；脚本编译和 diff check 通过。系统 Python 起初无pytest，使用 `.local/pytest-env` 隔离环境完成验证。
- 真实六 JVM/MySQL/Edge 本地账号专项 **exit0，1组通过、无跳过，8.8秒**。证据 `.local/phase1c-20261103T115705Z-b4f010/{frontend-evidence.json,frontend-playwright.log,local-demo-browser-evidence.json}`。包括管理员与指定手机号短密码登录、`/me id=username`、公开注册短密码拒绝、商品→购物车→下单付款、第二单取消、库存version/预留/已售变化、USER权限拒绝，以及管理员以手机号ID停用/恢复用户；无未捕获pageerror。

## 重建执行与最终数据

先确认业务服务已停止，保留MySQL；只读dry run核对旧库。通过 `reset-local-demo.py --manifest .local/demo-seed/manifest.json --apply --reset-transactions` 备份并清理，再启动最新六JAR，通过 populate 完成API初始化和51个账号登录验证。真实浏览器验收后再次在服务停止状态重建，保留最初备份，清除验收产生的订单与库存变化；最终再次API创建与逐账号验证。

| 项目 | 最终观察 |
| --- | --- |
| 用户 | 1名ADMIN、50名USER，总计51；全部ACTIVE，全部id=username |
| 普通账号 | 50个唯一11位中国大陆手机号格式账号，包含用户指定的账号；所有密码均实际登录验证通过 |
| 商品 | 50条，名称/描述/正数两位价格/CNY/ON_SALE及版本/UTC时间完整；前端代理实际返回50条 |
| 库存 | 与50个商品ID一一对应，各100–190件，合计7250件；全部reserved=0、sold=0、version=0 |
| 正常台账 | 50条INITIAL库存台账；Product与Inventory各50条幂等回执，这是初始化的正常业务记录 |
| 交易 | Cart/Order/Payment所有业务表与原幂等记录均0；库存预留/明细均0 |
| 迁移 | 六库各自2条成功Flyway历史保留，表结构与库账号权限未改 |
| 运行 | 六个独立服务8081–8086均UP；Node24前端5173可用 |

最初原库备份：`.local/backups/demo-reset-20261103T115236Z-1f5226f5/`，包含六个SQL文件及校验/阶段报告。最终清理前验收数据备份：`.local/backups/demo-reset-20261103T115830Z-5665c309/`。`.local/demo-seed/before.env` 保留修改前本机环境配置；没有执行恢复演练。

最终API验证：`.local/demo-seed/populate-final-evidence.json`（51次登录、50商品/50库存全部PASS，16.908秒）。最终独立逐库只读核验与六服务/前端代理结果：`.local/demo-seed/final-state-evidence.json`。便于本机查看的清单：`.local/demo-seed/users.csv`（无密码/哈希）和 `products.csv`；均忽略提交。

最终本地运行由 `.local/demo-seed/serve.py` 管理六个JAR，进程/日志位置见 `runtime.json`。如需切回IDEA运行，先在该目录创建 `stop` 文件，让它仅停止自身六进程，再启动IDEA Local配置；前端同一时间只运行一个5173实例。本机 `.env` 已配置本轮身份参数；关闭页面或重新登录不会重建/清空数据。

## 边界与下一任务

这是经明确授权的本机测试数据重建，具体随机手机号不宣称现实中未被使用；不发送短信，不对真实资金操作。默认密码强度不变，本地短密码策略不用于生产。六库清理分别事务提交，不能宣称跨库原子；备份已生成并检查非空/哈希，未做恢复演练。

没有执行Compose/Docker、生产部署、负载/多浏览器矩阵或新的故障注入实验；独立异常检测平台和此前管理查询缺口没有顺带补齐。下一小任务建议：新增管理员用户分页/详情查询（含version），让这50个用户能在管理页直接检索。
