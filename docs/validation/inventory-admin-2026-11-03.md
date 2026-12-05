# 2026-11-03 管理员库存详情与版本查询验收

本轮由后端契约、前端实现、完整性审计三个智能体并行工作，主智能体负责集成、真实浏览器验证与证据记录。范围是补齐管理库存读取与自动版本链路，并审计前后端缺口；没有扩展业务服务数量或顺带实现其他缺失功能。

## 实现与契约

- 新增 `GET /api/admin/inventory/{productId}`，仅 ADMIN 可读。返回 `productId`、`availableQty`、`reservedQty`、`soldQty`、`version`、`updatedAt` 六字段。沿用现有 JWT 和错误信封，匿名 401、普通用户 403、非法 UUID 400、没有库存行 404。
- 查询只访问 Inventory 自库的现有库存行，不调用 Product、不加写锁、不写入幂等记录、不更新库存版本/时间/台账。公开 `GET /api/inventory/{productId}` 继续只返回商品 ID、可售数量和更新时间。
- 管理页打开或刷新时获取完整库存，自动填入只读版本；不再依赖之前的写入响应或手工输入版本。商品名称是可选辅助信息，读取失败不会阻止已有库存调整。
- `409 VERSION_CONFLICT` 后重新读取最新库存，保留数量与原因，等待管理员再次确认；不自动带新版本重发。结果未知时锁定原请求/原幂等键，禁止查询覆盖；迟到查询不能覆盖新商品，旧页面迟到写入响应不能清除其他操作的恢复记录。
- 库存成功响应先验证六字段、商品 ID 与数值/时间，再清理原操作。畸形成功响应按 `INVALID_RESPONSE` 保留重试凭据。
- 表单锁定状态切换时重建数量输入组件，修复当前 Element Plus 在初始加载时留下的 `aria-disabled` 标记；表单数据、版本、原请求与幂等键仍由独立编辑模型保存。

这是新增只读公共管理接口；已有写入接口、业务状态机、跨服务边界、数据库所有权与 SQL/Flyway 结构均不变。测试仅追加随机合成业务记录，不重置数据库。

## 修改文件

| 文件 | 变化 |
| --- | --- |
| `inventory-service/src/main/java/local/ms/inventory/Inventory.java` | ADMIN 完整库存 GET |
| `inventory-service/src/test/java/local/ms/inventory/InventoryAdminHttpTest.java` | 真实安全过滤器/RS256/MVC 权限、响应、错误与无远程调用测试 |
| `inventory-service/src/test/java/local/ms/inventory/InventoryMysqlTest.java` | 真实预留/确认后的非零库存、重复读取无副作用 |
| `frontend/src/api/index.ts`、`frontend/src/api/inventory.test.ts` | 管理 GET、完整库存响应验证、公开/管理鉴权隔离 |
| `frontend/src/views/admin/InventoryView.vue`、`inventoryEditor.ts`、`inventoryEditor.test.ts` | 查询/版本展示、冲突与未知操作恢复、异步竞态处理及回归 |
| `frontend/tests/e2e/commerce.spec.ts` | 新打开页面读取、版本冲突、权限、支付/取消后数量版本与公开 DTO 验证 |
| `docs/API_CONTRACT.md`、`ARCHITECTURE.md`、`DATA_MODEL.md` | 新只读接口、快照/权限/数据归属说明 |
| `docs/FRONTEND.md`、`TEST_PLAN.md`、`REQUIREMENTS.md`、`ROADMAP.md`、`TASK_LOG.md`、`README.md` | 操作说明、今后完整性检查清单、实际状态和验收记录 |
| `docs/validation/completeness-2026-11-03.md` | 六业务/前端与异常检测课题完整性矩阵、缺口及证据边界 |

## 实际命令与结果

仓库根目录执行，Java 使用本机 JDK21。将 ignored `.env` 中的 `INVENTORY_DB_URL/USER/PASSWORD` 仅在内存映射到同名 `INVENTORY_IT_DB_*` 测试环境，不打印或提交凭据：

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp -pl inventory-service -am verify
```

最终 **exit 0，37 项通过，失败/错误/跳过均 0**。support 15 项，Inventory 22 项（HTTP 安全/MVC 6、Commands 2、真实 MySQL 8、Inventory 6）。日志：`.local/inventory-admin-verify-2026-11-03.log`。本轮打包后的 Inventory JAR 用于浏览器联调，其他五服务使用此前已验证且本轮未修改源码的 JAR。没有把此范围构建称为全仓库 Maven 回归。

前端目录执行：

```powershell
$env:PATH='D:/Tools/Runtimes/Node/nvm/v24.9.0;' + $env:PATH
npm.cmd run lint
npm.cmd test
npm.cmd run build
```

初次及 ARIA 修复后最终 lint/build 均 **exit 0**，最终 Vitest **6 文件/38 项通过、0 跳过**。最终日志 `.local/inventory-admin-final-{lint,test,build}.log`，初次日志为 `.local/inventory-admin-frontend-{lint,test,build}.log`。Element Plus 公共分块仍约 923 kB（gzip 297 kB），有构建体积提示；未隐藏提示或声称做过性能基准。

真实浏览器在仓库根目录执行：

```powershell
python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe
```

第一轮 **exit 1，1 组通过/1 组失败**，证据 `.local/phase1c-20261103T105918Z-b03705/frontend-evidence.json`。新商品库存查询 404 后，数量组件初始化时的 `aria-disabled=true` 没有随表单结束加载而更新，浏览器无法按可操作控件填写。该失败属于页面动态禁用标记，不是后端 GET 失败，也不忽略失败直接宣称验收通过。

修复后最终 **exit 0，2 组通过、0 跳过，20.3 秒**。使用已有 MySQL、六个独立真实 JVM、生产 `dist`、Microsoft Edge，未 mock 业务 HTTP。证据：

- `.local/phase1c-20261103T110425Z-2e934a/frontend-evidence.json`：六进程/端口、Node 24.9.0、测试 exit code、进程清理。
- 同目录 `browser-business-evidence.json`、`frontend-playwright.log`：脱敏业务结果与实际 Playwright 输出。
- [真实管理页截图](frontend-ui/admin-inventory-version.png)：最终可售 10、预留 0、已售 2、版本 7；管理员身份信息已遮挡，已检查布局与版本展示。

本轮真实浏览器观察：

| 操作 | 可售 | 预留 | 已售 | version |
| --- | ---: | ---: | ---: | ---: |
| 初始化 10 后重新加载页面，通过 ADMIN GET 读取 | 10 | 0 | 0 | 0 |
| 页面补货 +2 | 12 | 0 | 0 | 1 |
| 另一管理员请求 +1 | 13 | 0 | 0 | 2 |
| 旧页面携带版本 1 尝试 -1，收到 409 后刷新；未自动写入 | 13 | 0 | 0 | 2 |
| 管理员再次确认 -1 | 12 | 0 | 0 | 3 |
| 用户下单 2 件并付款完成 | 10 | 0 | 2 | 5 |
| 用户第二单预留 1 件 | 9 | 1 | 2 | 6 |
| 用户取消第二单并刷新管理页 | 10 | 0 | 2 | 7 |

同时通过匿名 401、普通用户 403、非法 ID 400、未建库存 404、完整六字段/公开三字段隔离、重复 GET 全响应不变、版本输入只读、初始及刷新后输入可用的断言。保留既有双入口、手机布局、商品上下架、注册、购物车/付款/取消、普通用户管理访问拒绝与用户停用/恢复测试，未观察到浏览器未捕获 `pageerror`。

结束后检查本轮 Java/前端进程均已停止，MySQL 3306 原进程仍运行；合成数据保留。`git -c core.autocrlf=false diff --check` **exit 0**。用于定位 ARIA 问题的开发服务也已停止，没有提交、推送或清理持久数据。

## 验证边界与完整性结论

后端测试证明新只读 API 不访问 Product；前端受控测试证明商品元数据失败时仍可调整已读取库存。这不是实际停止 Product 服务的故障实验。未知写入、畸形成功响应、跨页面迟到响应等由客户端单测验证，不能冒充所有对应故障都在真实浏览器中发生并恢复。

本轮不执行全仓库 Maven、Compose/Docker、实际停服务/注入故障、15 分钟截止竞争、多浏览器、负载或生产部署。独立采集/异常检测/监控 UI 仍未实现；用户列表/详情及版本、商品全状态管理列表、全局订单管理等仍缺，详见 [完整性审计](completeness-2026-11-03.md)。现有业务闭环可以运行，不等于完整课题或生产交付已经完成。

下一项小任务：补齐 ADMIN 商品全状态分页查询并接入管理列表，让草稿/下架商品不再只能通过已知 ID 定位。
