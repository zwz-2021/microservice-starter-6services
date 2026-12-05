# Codex 任务交接记录

## 2026-10-11：需求数量调整（文档准备阶段）
- 用户明确要求 6 个真实业务微服务，数量符合新版 `(2).docx` 的 6–10 个模拟服务建议，但真实业务与名称是用户/项目约束（旧 `(1).docx` 曾推荐 3 个），上一版4业务服务方案失效。
- 当前设计服务：user/product/inventory/cart/order/payment。
- 已更新 AGENTS、REQUIREMENTS、ARCHITECTURE、API_CONTRACT、DATA_MODEL、ROADMAP、DECISIONS、TEST_PLAN、OBSERVABILITY 和各阶段提示词。
- **尚未运行任何服务、测试或实验**；这些文件是 Codex 启动模板，不等于代码已完成。
- **下一步**：在 `docs/project-foundation` 分支运行 `prompts/00-foundation.md`；最新版 `(2).docx` 已纳入 docs/reference，Phase 0 逐条核对。

## 2026-10-11 Phase 0 六服务架构与契约文档

任务：完成 `prompts/00-foundation.md` 七项设计要求。状态：设计候选已交付，用户审核待完成；本条取代上一条历史“下一步”。工作区起始 `git status --short` 为空；在既有 main 上仅修改文档，没有创建/切换分支、提交、推送、改历史或执行数据库动作。

### 变更文件与功能

| 修改/新增文件 | 内容 |
|---|---|
| docs/REQUIREMENTS.md | 移除“未获得新版全文”旧声明；R/U/D来源、段落定位、技术项、证据矩阵 |
| docs/reference/phase0-source-comparison.md（新增） | 两版19段直接比较、仅P014/P016不同、SHA256、可重复只读命令 |
| docs/reference/requirement-update-six-services.md | 区分原文6–10模拟与用户六真实服务/名称，链接核对结果 |
| docs/ARCHITECTURE.md | 六边界/Schema/HTTP依赖、正常与未知支付时序、持久协调、补偿矩阵、部署 |
| docs/API_CONTRACT.md | 六组v1请求/DTO/null/枚举/响应码、JWT/内部身份、超时、键作用域、关闭/释放栅栏 |
| docs/DATA_MODEL.md | 六Schema具体表/约束/唯一键/锁序、台账/协调任务/栅栏、独立Flyway V1/V2及兼容迁移 |
| docs/DECISIONS.md | ADR-000–009、官方兼容候选证据、五项用户审核取舍 |
| docs/ROADMAP.md | 六服务逐项小任务和独立持久化/测试Gate，文档完成与用户放行分开 |
| docs/TEST_PLAN.md | B-U/B-P/B-I/B-C/B-O/B-PAY/B-RACE/B-E2E、真实并发/崩溃/恢复断言、未来命令 |
| docs/ENV_SETUP.md | 修正旧8081–8084为六端口、profile、分库账号/密钥与持久卷计划 |
| docs/TASK_LOG.md | 本次实际命令/结果/未运行原因、风险、下一任务 |
| README.md | Phase0审核入口及核心合同说明 |

原始DOCX、提取副本、AGENTS.md、prompts、技能、`.env.example`保持原内容；没有业务Controller/前端/迁移SQL/运行测试代码生成。设计范围遵守prompt，不自动进入Phase1。

### 实际验证命令与结果

以下是本次实际执行的文档验证，均从仓库根目录PowerShell运行；不是业务测试。

1. `git status --short`：开始为空；最终12个Markdown文件变更/新增，均为docs或README。`git branch --show-current` 输出 main，仅只读查看，不改.git。
2. 直接抽取两个 `word/document.xml`，确认19段；再次执行核对记录中的自编只读命令，exit 0：仅P014/P016不同，两源SHA256与记录一致。复核执行方式如下（代码是本任务自己写入的只读命令，不执行外部不可信脚本）：

```powershell
$ErrorActionPreference = 'Stop'
$comparisonText = Get-Content -LiteralPath docs/reference/phase0-source-comparison.md -Raw
$comparisonCode = [regex]::Match($comparisonText, '(?s)```powershell\r?\n(.*?)\r?\n```').Groups[1].Value
& ([scriptblock]::Create($comparisonCode))
```

3. 变更范围、文件链接和代码围栏检查（exit 0，12个变更文件均在允许范围，文件链接存在、围栏配对）：

```powershell
$ErrorActionPreference = 'Stop'
$changedPaths = @(git -c core.autocrlf=false diff --name-only) + @(git ls-files --others --exclude-standard)
$issues = [System.Collections.Generic.List[string]]::new()
$linkCount = 0
$fenceCount = 0
foreach ($changedPath in $changedPaths) {
    if ($changedPath -ne 'README.md' -and -not $changedPath.StartsWith('docs/')) { $issues.Add("范围越界: $changedPath") }
    if (-not $changedPath.EndsWith('.md')) { $issues.Add("非Markdown变更: $changedPath"); continue }
    $body = Get-Content -LiteralPath $changedPath -Raw
    $fences = @([regex]::Matches($body, '(?m)^```'))
    $fenceCount += $fences.Count
    if ($fences.Count % 2 -ne 0) { $issues.Add("未配对代码围栏: $changedPath") }
    foreach ($match in [regex]::Matches($body, '\[[^\]]+\]\((<[^>]+>|[^)]+)\)')) {
        $target = $match.Groups[1].Value.Trim('<','>')
        if ($target -match '^(https?://|#)') { continue }
        $relativeTarget = ($target -split '#',2)[0]
        $fullTarget = Join-Path (Split-Path (Join-Path (Get-Location) $changedPath) -Parent) $relativeTarget
        $linkCount++
        if (-not (Test-Path -LiteralPath $fullTarget)) { $issues.Add("不存在的文件链接: $changedPath -> $target") }
    }
}
if ($issues.Count) { $issues | Write-Output; exit 1 }
Write-Output "PASS: $($changedPaths.Count) 个文件；$linkCount 个本地文件链接；$fenceCount 个围栏。"
```

4. 六组API、六Schema与关键状态覆盖，以及运行入口/工具定位（exit 0）：

```powershell
$ErrorActionPreference = 'Stop'
$api = Get-Content docs/API_CONTRACT.md -Raw
$model = Get-Content docs/DATA_MODEL.md -Raw
$architecture = Get-Content docs/ARCHITECTURE.md -Raw
foreach ($service in @('User','Product','Inventory','Cart','Order','Payment')) {
    if ($api -notmatch ('(?m)^## ' + $service + '\r?$')) { throw "缺少API组: $service" }
}
foreach ($schema in @('ms_user','ms_product','ms_inventory','ms_cart','ms_order','ms_payment')) {
    if ($model -notmatch $schema -or $architecture -notmatch $schema) { throw "缺少Schema: $schema" }
}
foreach ($signal in @('PAYMENT_RECONCILING','STOCK_CONFIRMING','COMPENSATING','CLOSED','CONFIRMED','EXPIRED')) {
    if ($api -notmatch $signal -or $architecture -notmatch $signal) { throw "缺少状态: $signal" }
}
Write-Output 'PASS: 六API组、六Schema、关键状态覆盖。'
$runtimeFiles = @(rg --files -g pom.xml -g mvnw.cmd -g compose.yaml -g docker-compose.yml -g '*Test.java' -g 'test_*.py')
Write-Output "运行工程/测试入口文件数: $($runtimeFiles.Count)"
foreach ($commandName in @('java','mvn','docker')) {
    $located = Get-Command $commandName -ErrorAction SilentlyContinue
    if ($located) { Write-Output "$commandName 可定位: $($located.Source)" }
    else { Write-Output "$commandName 未在PATH中定位" }
}
```

结果：覆盖检查PASS，运行工程/测试入口0个；java路径为 `D:\JDK\JDK25\bin\java.exe`，mvn/docker未在当前PATH定位。这仅表示本次命令查找结果，不声称整台电脑没有安装，也未执行Java版本/编译。候选JDK21需Phase1另行准备。

5. `git -c core.autocrlf=false diff --check`：exit 0，无空白错误；`git -c core.autocrlf=false diff --stat`、`git status --short`用于最终范围检查；新文件也在步骤3检查范围。
6. 按contract-review技能逐一追踪Order→User/Cart/Product/Inventory/Payment，检查字段、错误、超时、未知状态/补偿、兼容及对应B-RACE用例。发现API未显式列出全部Order枚举，已补齐；补偿目标固定、下游固定幂等键、库存台账唯一索引与方法/资源作用域已校正。初版链接检查对带括号DOCX路径误判，已用尖括号链接和支持该写法的检查器重跑通过。Mermaid仅人工语法/链路检查，未使用渲染器验证。
7. 官方兼容文档已查，链接与查询日期记录于DECISIONS；只确认候选支持范围，不声称依赖下载、镜像拉取或迁移组合实测通过。

未执行：Maven单测/集成、pytest、Vue lint/build、Compose config/冷启动、真实六服务E2E、故障实验。原因：Phase0明确只改文档，工程/脚本/Compose尚不存在；当前PATH也缺mvn/docker。verify-change技能只适用于代码变更验证，本次按其适用范围没有套用代码测试工作流；fault-experiment未触发，无注入。

### API/数据库效果与风险

- 仅设计合同改变，无运行API/表/持久数据效果。相对原草案新增by-order查询、Payment close与Inventory release栅栏、购物车version/条件cleanup；库存管理从内部“覆盖stock”草案改为ADMIN初始化+增减台账，不能覆盖预留。
- 六Schema所有权不变，拟增加幂等/任务/栅栏表；V1/V2、CHECK、唯一键、行锁与权限必须在真实MySQL验证。兼容策略仅文档候选。
- 库存可能在Order/Payment宕机时临时滞留；15分钟JWT残留、单订单一次支付/无退款、购物车编辑项保留均为待审取舍。超5分钟人工关注且持续对账，不以失败掩盖未知。
- §3 ELK/EFK与PyTorch/TensorFlow是否评分强制仍需用户确认；版本补丁/digest/前端和检测依赖锁定、真实构建/测试尚未落实。
- 字段/时序覆盖检查不证明状态机实现正确；所有业务Gate未通过。本阶段没有fabricated metrics或实验分数。

### 一个小下一任务

审核DECISIONS末尾五项取舍，按用户意见修订并明确Gate0是否通过。通过后再由用户单独启动User最小持久化纵切片（Phase1A-0）；本次停止于Phase0审核，不自动编码。

## 2026-10-15 — Phase 1-A：User / Product 两个独立真实服务

### 授权与范围

用户明确将 ARCHITECTURE/API_CONTRACT/DATA_MODEL/ROADMAP 作为已确认设计，授权仅实现前两个服务；不再重复请求 Gate0 批准。总目标仍为六个，另外四个业务服务、检测模型和监控前端本次未创建。原工作区已有 README/设计文档修改、报告文件变动及删除，全部保留；本次没有提交、推送、合并、切分支或修改Git历史，没有重置/删除任何已有持久数据库。

### 修改文件与功能

- 新增根 `pom.xml`、`mvnw`/`mvnw.cmd`、`.mvn/wrapper/maven-wrapper.properties`：JDK21、Boot3.5.16、Maven3.9.9。恰好两个业务可执行JAR；普通 `service-support/pom.xml` 不含启动入口。
- `service-support/src/main/java/local/ms/support/{ApiException,Checks,Errors,Fingerprint,RequestGuard,SecurityConfiguration}.java`：严格字段/字节长度/金额/UUID校验、RS256公钥离线验签及issuer/audience/kid/expiry、ADMIN授权、内部caller凭据白名单、统一安全错误/请求ID、16KiB上限、登录限流、规范幂等指纹。没有业务实体/Repository或跨库访问。
- `user-service/pom.xml`、`src/main/java/local/ms/user/{UserApplication,Users,UserCommands}.java`、`src/main/resources/application.yml`、`db/migration/V1__core.sql`/`V2__idempotency.sql`：规范小写用户名、BCrypt12、注册/登录、15分钟JWT、本人查询、管理禁用/版本/持久幂等、Order内部状态读、可选本地管理员初始化（不能提升已有USER）。
- `product-service/pom.xml`、`src/main/java/local/ms/product/{ProductApplication,Products,ProductCommands}.java`、`src/main/resources/application.yml`、独立 `db/migration/V1__core.sql`/`V2__idempotency.sql`：商品创建/PATCH/CAS、精确CNY价格、上下架、分页/搜索/详情、单事务批量验证、写入与幂等记录原子提交/重放。
- 三模块 `src/test/java` 中 SecurityTest/UsersTest/ProductsTest：共11个Maven单元测试。
- `scripts/smoke-two-services.py`、`scripts/bootstrap-two-schemas.ps1`：新建隔离MySQL datadir和随机凭据/端口，真实JVM/HTTP/迁移/权限/重启/负例测试；不删除数据或修复checksum。`.env.example`改为分服务/分迁移凭据占位；`.gitignore`忽略`.local/`运行数据/密钥/下载物。
- 更新 README、ARCHITECTURE、API_CONTRACT、DATA_MODEL、ROADMAP、DECISIONS、ENV_SETUP、TEST_PLAN 和本日志；新增 `docs/RUN_TWO_SERVICES.md` 与 `docs/validation/phase1a-2026-10-15.md`。历史设计段保留，顶部标明最新实际范围。

### 实际环境和命令结果

本机PATH最初只有JDK25，mvn/docker未定位；进一步找到并实际使用 `D:/JDK/JDK21`（21.0.10）和IDEA bundled Maven3.9.9。从官方CDN取得MySQL8.4.6 ZIP，仅解压到ignored `.local/tools`，未安装系统服务、未连接既有MySQL8.0数据目录。Python3.13.13，现有cryptography45.0.7；运行过程没有安装检测平台依赖。

```powershell
# Wrapper生成：先使用本机IDEA Maven；后续均使用仓库Wrapper
$env:JAVA_HOME='D:/JDK/JDK21'
& 'D:/IntelliJ IDEA 2025.2.4/plugins/maven/lib/maven3/bin/mvn.cmd' -B -N org.apache.maven.plugins:maven-wrapper-plugin:3.3.4:wrapper '-Dtype=only-script' '-Dmaven=3.9.9'
.\mvnw.cmd -B -ntp verify
.\mvnw.cmd -B -ntp dependency:tree '-DoutputFile=target/dependency-tree.txt'
python -u scripts/smoke-two-services.py --mysql-home .local/tools/mysql-8.4.6-winx64 --java-home D:/JDK/JDK21
python -m py_compile scripts/smoke-two-services.py
git -c core.autocrlf=false diff --check
```

- Wrapper生成最终exit0。首次未给PowerShell的`-Dmaven=3.9.9`加引号，被拆成无效生命周期`.9.9`、exit1；已按上方精确命令修正，不计为通过。
- Maven verify最终exit0（16:40:10 CST）；SecurityTest 4、UsersTest 3、ProductsTest 4，全部通过、0失败/错误/跳过。两个独立Boot JAR实际打包；日志`.local/maven-verify.log`及三模块`target/surefire-reports`。早期一轮SecurityTest错误地把字符串issuer `ms-user`转URL断言失败；下一轮跨包测试调用decoder不可见而编译失败；均修正后完整verify通过。
- dependency:tree exit0；实际解析 Framework6.2.19、Security6.5.11、Jackson2.21.4、Flyway11.7.2、Connector/J9.7.0，BOM统一管理；各模块`target/dependency-tree.txt`。没有据官网兼容说明冒充运行通过。
- 真MySQL/双JVM smoke的最终有效run详见下方最终证据补充。新测试库先V1再V2，运行账号跨Schema SELECT/UPDATE与DDL实际拒绝，迁移账号他库读拒绝；商品/用户CHECK实际拒绝非法值。
- 注册四并发实际HTTP为201/409/409/409；商品同键四并发返回同一个ID，异请求409、版本过旧409、下架批次409、缺项404、USER管理403、无JWT401、错误issuer/audience/过期/伪签名401、角色注入400、超大请求413等均真实观察。成功注册/登录/查询与商品保存/查询通过；哈希而非明文落库。
- 两个服务均在对方离线时重新启动并查询/写入；Product没有User私钥和数据库凭据，User离线仍验公钥JWT。JVM重启后用户、商品、幂等记录保留；MySQL真正关闭监听并改变server PID后重启同datadir，数据仍可查，Flyway重复校验成功。
- checksum拒绝仅修改**本轮全新隔离测试库**的history，Product真实启动非0且日志含checksum mismatch；不repair、不删除数据。测试finally关闭进程，保留私钥/数据/日志于ignored `.local`，不提交原始JWT/密码。
- Python语法检查、PowerShell bootstrap语法解析、POM XML/11个JUnit结果汇总/文档围栏及本地链接检查、`git diff --check`均exit0。Windows bootstrap脚本还在最终smoke中真实执行成功。Maven verify不自动执行此跨进程smoke，二者分开记录。

### 测试误判的发现与纠正

早期 `.local/smoke-20261015T084057Z-1cacc7` 和 `smoke-20261015T084354Z-43d470` 虽打印PASS，清理检查发现Windows MySQL监护进程退出后实际server子进程仍监听，故其“数据库重启通过”无效；两份evidence已标记INVALID，不能作验收结论。只在核对完整datadir命令行后停止本次遗留测试PID19732/27208，未操作用户已有服务。修正为 `--no-monitor`、mysqladmin shutdown、端口关闭断言、从@@pid_file读取真实server PID并确认重启前后不同，同时检查重启进程仍存活。修正后的run `smoke-20261015T084636Z-e25590` 已exit0并观察真实Normal shutdown/新进程ready/数据一致；最后再把报告写入时机移到finally清理后，最终版运行见下方。以最后有效报告为准，不沿用误报。

### 契约、数据库效果与风险

新建的只有ms_user.users/ms_product.products与各自api_dedup、各Schema的Flyway history；每服务一个运行账号和一个迁移账号，仅自库权限。V1/V2已实测，不改其余四Schema、不跨库JOIN/变更。JSON/错误/权限/幂等合同和测试同步；本次补充413/429、登录单进程限流、显式null拒绝、首次结果重放语义和单kid限制，无运行旧调用者需迁移。

按contract-review追踪 User签发→客户端→Product本地验签、各内部caller与DTO/错误以及幂等唯一索引；没有新增支付/库存/订单状态机或同步依赖。按verify-change执行最小Maven测试后做真实MySQL/两进程验证。完整核对细节见 validation/phase1a-2026-10-15.md。

未验证：Docker/Compose/Testcontainers（Docker不在PATH，本次无Compose/Dockerfile）；其余四服务与六服务E2E、检测pytest、Vue lint/build均不属于本次范围且没有执行。Linux分支、跨主机TLS、多实例登录限流、密钥轮换、负载/性能未验证。JWT禁用存在15分钟+30秒宽限的旧token窗口，User登录/me主动拒绝；单kid轮换需要后续专门变更。没有伪造监控/Trace/实验分数或宣称六服务整体完成。

### 一个小下一任务

在不扩展业务服务数量的前提下，补充User/Product的标准容器镜像及仅MySQL+这两个服务的Compose配置，并在有Docker的环境重跑同等HTTP/权限/持久化验收；不自动开展该任务。

### 最终有效证据补充

最终版本命令 `python -u scripts/smoke-two-services.py --mysql-home .local/tools/mysql-8.4.6-winx64 --java-home D:/JDK/JDK21` **exit0，15组检查PASS**；报告在 `.local/smoke-20261015T084840Z-0a4ccc/evidence.json`，控制台日志 `.local/smoke-console-final.log`。完成于2026-10-15 16:49:40 CST（08:49:40 UTC，随后finally正常清理并写报告）。

- MySQL8.4.6初始真实PID21900，localhost端口56822；正常shutdown且端口关闭后，同datadir重启真实PID19904。两次日志均有真实ready/normal shutdown，不再依赖监护进程退出判断。
- 同时运行的User PID21000，端口56823；Product PID7560，端口56824（均127.0.0.1），各有独立Tomcat/Boot启动日志和自库连接。
- 最终15组覆盖前述功能/失败用例与bootstrap，另把“测试进程停止且MySQL监听关闭”纳入PASS；报告写在finally之后。额外CIM进程检查未发现本仓库遗留java/mysqld，数据目录保留。
- 最终`git -c core.autocrlf=false diff --check`、文档链接/围栏/四个POM XML/三模块JUnit汇总检查exit0。源代码自Maven最终通过后未再改动；最后的变更仅完善smoke停库/证据写入与文档，最终脚本已实际全量重跑。

## 2026-10-15 — IDEA手工复核说明与验收结果展示

用户询问本次交付内容、如何在IDEA启动以及可视化验证。读取当前配置发现IDEA仍只登记普通根模块且SDK名22；未修改用户IDE配置，新增 `docs/IDEA_VALIDATION.md` 说明根pom导入/JDK21/两个独立Application环境、开发库准备、密钥、HTTP Client与Database/Navicat复核。新增 `scripts/idea-two-services.http`（19个有正反断言的请求），不内置管理员密码，`.gitignore`增加忽略HTTP私有环境文件；RUN_TWO_SERVICES链接到新指南。基于既有最终有效evidence显示验收快照，明确非实时监控、没有业务前端。

不改Java/API/DDL，不重跑已通过的11个Maven测试与smoke；19个HTTP Client断言仅是可供用户运行的复核入口，尚未在IDEA界面实际执行。静态检查包括19个请求/19个响应处理器/handler JavaScript语法、JSON模板解析、Markdown围栏/本地链接和git diff --check；结果见本次回复。IDEA中的点击运行、手工开发库创建及其HTTP复核均未代用户执行，不宣称通过。不提交/推送/合并。下一小任务仍为两个服务的容器/Compose验收，未自动开展。

静态验证最终exit0：19请求/19响应handler、含1个pre-request共20段HTTP脚本的`node --check`、可视化脚本语法/HTML面板ID/证据数一致性、JSON模板、三文档链接/围栏、`git diff --check`。初次语法检查发现本机Node12.22.12不支持可视化中的optional chaining，已改成兼容语法重跑；这不涉及业务源码。HTTP私有环境文件已确认被git忽略。

## 2026-10-15 — 清理旧测试残留并配置本机3306开发库

### 用户授权与数据边界

用户明确授权删除smoke库/测试残留，并提供已有本机3306的root连接以创建项目库/账号、JWT密钥、.env和开发说明。先只读检查：实例实际为MySQL8.0.44，尚无ms_user/ms_product及user_app/user_migrate/product_app/product_migrate；其他既有业务库和test库并非本项目smoke，没有删除或改动。未更改root密码、数据库服务配置、全局MySQL变量或其余四业务服务。

原始最终有效smoke JSON经脱敏归档到`docs/validation/phase1a-2026-10-15.evidence.json`（15组历史PASS，不是本次重跑），再删除四个明确命名的`.local/smoke-*`目录（含原始测试datadir/密钥）、旧idea-static-checks、旧日志、MySQL8.4.6测试ZIP/解压工具。首次合并动态递归清理命令被自动审批拦截；改为先单独列出绝对路径、确认所有目标位于本工作区.local、没有reparse point或本项目mysqld，再对已核对的显式LiteralPath执行PowerShell Remove-Item（无Force），成功；未用其他shell绕过。当前有效开发密钥目录.local/development不属于可删除测试残留。

### 配置与修改文件

- 新增`scripts/configure-local-development.py`：root密码只通过MYSQL_PWD读取，不保存/输出。只接受全新项目Schema/账号与配置目标；拒绝覆盖既有.env/密钥/账号/Schema，不DROP或旋转密码。预先保存生成凭据以便DDL部分失败时恢复检查。
- 本机新建ms_user/ms_product（utf8mb4_0900_as_cs），四账号host均127.0.0.1；app仅自库SELECT/INSERT/UPDATE/DELETE，migrate另有自库CREATE/ALTER/DROP/INDEX/REFERENCES，均无跨库权限或GRANT OPTION。
- 从.env.example生成ignored根`.env`：本机3306 JDBC、四个独立随机48位hex密码、三个独立内部caller凭据、JWT kid及真实绝对路径；初始化local_admin及随机密码。不保存用户提供的root密码。
- ignored`.local/development/jwt/private.pem` / `public.pem`：RSA3072、PKCS#8/X.509匹配密钥对。
- ignored`.idea/runConfigurations/UserService_Local.xml` / `ProductService_Local.xml`：JDK21、独立Application/端口8081/8082、按服务过滤的变量；Product不含User私钥/数据库凭据/管理员密码。ignored`scripts/http-client.private.env.json`为19条手工HTTP请求准备local环境。
- 新增`docs/LOCAL_DEVELOPMENT.md`和两份脱敏JSON证据；更新README、.env.example注释、ARCHITECTURE、DATA_MODEL、ENV_SETUP、IDEA_VALIDATION、RUN_TWO_SERVICES、ROADMAP及历史验收说明。Java源码/API/Flyway V1/V2均未修改。

### 实际验证命令与结果

所有命令在仓库根目录执行，bootstrap凭据仅临时进程环境，日志不含密码/token：

```powershell
python -m py_compile scripts/configure-local-development.py
# MYSQL_PWD在调用进程环境中临时提供，具体值不记录。
python scripts/configure-local-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
python -u .local/development/validate-run.py
git check-ignore .env .local/development/jwt/private.pem .local/development/jwt/public.pem .idea/runConfigurations/UserService_Local.xml .idea/runConfigurations/ProductService_Local.xml scripts/http-client.private.env.json
git -c core.autocrlf=false diff --check
```

configure命令exit0；使用已有本机8.0.44，无需/没有执行升级到8.4。验证脚本exit0，10组实际检查通过，原始记录在`.local/development/validation/report.json`，脱敏可审阅证据`docs/validation/local-development-2026-10-15.evidence.json`：

1. RSA3072配对及两个IDEA配置环境与.env一致，Product凭据过滤正确。
2. 两个真实JDK21 JVM分别8081/8082健康；不是IDEA界面点击运行的声明。
3. 两库各自Flyway V1/V2成功，重复启动validate通过，实际MySQL8.0.44。
4. 四账号跨库SELECT实际错误1142，两个app跨库UPDATE/CREATE TABLE实际错误1142。
5. local_admin通过既有User初始化流程真实落库，登录、JWT、me、带服务凭据的内部状态查询通过。
6. Product公开查询、User签JWT的本地公钥验签/授权、无幂等键400、未认证401、角色注入400、错误密码401；没有创建样例数据。
7. 实际尝试零价商品INSERT被MySQL CHECK拒绝（3819），未保存行。
8. 两服务重启后管理员ID保持不变，Flyway再次通过。
9. users恰好一行本地管理员，products及两库api_dedup均0行，没有样例用户/商品残留。
10. 验证Java进程已停止、8081/8082关闭，本机3306仍运行。

另外验证重复configure会在既有配置检查处拒绝且不修改.env、生成XML/私有JSON有效、凭据均被Git忽略、Markdown链接/围栏和git diff --check通过。root凭据没有出现在任何项目配置中，公开文档不包含随机密码。

### 风险与未验证项

本次是本机开发配置，采用用户指定MySQL8.0.44；先前8.4.6验收仍是历史记录，不能称为本次全部重测。Java/接口/迁移不变，未重复11个Maven单测；没有IDEA GUI点击、19条HTTP Client实际执行、数据库服务重启、Docker/Compose、六服务E2E、检测或前端测试。配置检查中只重启本次启动的两个JVM，没有重启本机MySQL。修改.env后需同步IDEA Run环境；已存在管理员密码不能靠改.env重置。DDL非整体原子，未来全新环境失败时先检查局部状态，勿自动重建。

下一小任务：用户在IDEA选择user-service Local/product-service Local并运行19条HTTP请求，复核本机IDE工程模块/JDK与实际响应；本次未代用户点击IDEA。未提交/合并/推送，原有用户改动全部保留。


## 2026-10-16 — 按用户要求回退上一次启动修复

仅撤销上一任务的本地.env自动加载组件、spring.factories注册、5个回归测试、启动修复证据，以及对应README/开发指南/测试说明/配置生成器改动。两个ignored IDEA Local配置恢复各自所需环境变量，保留用户已有JDK路径和其他选项。不用git reset/checkout，不回退此前两个业务服务实现、数据库/账号/迁移、JWT密钥、.env或更早用户修改；不执行数据库SQL。上次新增的临时启动回归目录也清除，重新clean verify以清除编译产物中的启动组件并恢复11个单测。回退后仍需使用带环境变量的Local配置，直接运行空环境的临时配置不自动读取.env。实际验证结果见本次回复；没有提交/合并/推送。下一小任务由用户决定，不自动重新实施启动修复。

回退验证：`./mvnw.cmd -B -ntp clean verify` exit0，11个测试全部通过；确认两个重新打包JAR均无自动.env加载类/注册，.env、JWT公私钥和HTTP私有环境文件SHA256与回退前一致，IDEA环境变量已恢复。未执行数据库SQL或GUI启动。`git diff --check`最终通过。

## 2026-10-23 — Phase 1-B Inventory / Cart，业务服务达到 4/6

### 任务范围与先决确认

先读取 AGENTS、已确认 ARCHITECTURE/API_CONTRACT/DATA_MODEL/ROADMAP、Phase1-A归档与现有User/Product代码。Gate1A已有真实MySQL/双JVM通过记录，本次也重新运行其业务和安全测试。按用户授权只在同一工程新增Inventory/Cart，保持现有Product结构与公共契约。没有创建Order/Payment模块，没有Redis/Kafka、Docker/Compose或检测平台改动。保留仓库已有未提交修改；没有提交、推送、合并或改Git历史。

### 修改文件与功能

- `inventory-service/`：独立POM/Application、JDBC控制器与本服务命令幂等、锁忙错误、application.yml、Flyway V1/V2、8默认与6真实MySQL测试。库存初始化真实调用Product；管理调整与台账同事务；按order头→排序stock行锁批量原子预留；orderId请求指纹、confirm/release终态幂等、release先到栅栏、超期不自动释放。默认8083，自己的health与requestId日志。
- `cart-service/`：与Product一致的独立POM/Application/JDBC/Flyway结构，16默认测试。购物车CRUD/版本/条目revision、数量/项数限制、持久化幂等、真实Product存在/可售HTTP校验；减量/删除不依赖Product；Order内部snapshot与按orderId去重的条件cleanup，防ABA与后续新内容误删。默认8084，自己的health与日志。
- 根 `pom.xml` 仅新增这两个业务模块；`service-support` 新增 `ProductClient.java`、`RequestLog.java` 和 `ProductClientTest.java`，扩展 `SecurityConfiguration.java` 的新服务路径白名单。客户端500ms连接/2s完整响应总截止、一次有界只读重试、透传合法traceparent、明确依赖失败码；共享模块没有业务实体/Repository。User/Product源码及旧迁移不变。
- 新增 `scripts/configure-phase1b-development.py`、`run-local-service.ps1`、`smoke-four-services.py`。增量bootstrap拒绝覆盖已有新服务库/账号/真实凭据；DDL失败保留现场。前台运行脚本从根ignored.env仅装配本服务所需变量，不恢复已按用户要求撤销的Spring自动.env加载。
- 更新 `.env.example`、ignored `.env` 和两份新IDEA Local配置；更新 README、ARCHITECTURE、API_CONTRACT、DATA_MODEL、ROADMAP、TEST_PLAN、LOCAL_DEVELOPMENT，新增RUN_FOUR_SERVICES及验证MD/JSON。

### 数据库与契约效果

用户提供bootstrap连接后，在原有MySQL8.0.44/127.0.0.1:3306仅新建ms_inventory/ms_cart及inventory_app/inventory_migrate/cart_app/cart_migrate（host均127.0.0.1，app仅自库DML、migrate仅自库DDL/DML）。密码独立随机，先保存ignored.env再执行非原子DDL；root密码不保存、不更改。原User/Product凭据、JWT密钥、内部caller token、管理员及既有数据保留。

新增库存5表与购物车4表及各自Flyway history；无跨库SQL或外键。新服务V1/V2已实际迁移，首次单独V1启动后再升V2，后续重启及重复smoke校验通过。验收和MySQL单测只新增随机测试业务记录，保留数据，不DROP/reset。

不变更User/Product公开方法、字段或失败语义。落实已确认Inventory/Cart契约，补充说明：曾成功reserve的同请求重放返回当前终态、不重新扣量；无原始指纹的release栅栏拒绝迟到reserve；Cart PATCH相同数量无变化不升版；checkout_cleanups事务内marker可空但提交前必存完整结果。过期仅协调提示，未来Order须先核对/关闭支付，Inventory不会按TTL擅自释放。

### 实际验证命令与结果

```powershell
# bootstrap口令只通过临时MYSQL_PWD环境传入，不记录/保存其值。
python scripts/configure-phase1b-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp verify
# ignored.env中的INVENTORY_DB_URL/USER/PASSWORD临时映射到INVENTORY_IT_DB_URL/USER/PASSWORD。
.\mvnw.cmd -B -ntp -pl inventory-service -am test
python -u scripts/smoke-four-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21
python -m py_compile scripts/configure-phase1b-development.py scripts/smoke-four-services.py
git check-ignore .env .idea/runConfigurations/InventoryService_Local.xml .idea/runConfigurations/CartService_Local.xml .local/development/phase1b-setup.json
git -c core.autocrlf=false diff --check
```

- bootstrap exit0，创建范围如上，配置记录`.local/development/phase1b-setup.json`。初次默认受限连接2003发生在DDL之前；正常本机权限连接成功。一次存在性检查拒绝后只读复核无新服务对象，再正常bootstrap成功，无覆盖/重置动作。
- 最终verify exit0：42默认测试（support11/User3/Product4/Inventory8/Cart16），失败/错误0；未启用的6项Inventory MySQL测试明确跳过。日志`.local/phase1b-verify-final.log`，四个可执行JAR生成。
- 显式启用IT后的test exit0：support11、Inventory14全部通过且无跳过，其中6项真实MySQL证明整批回滚、12线程争7库存、同order四并发只扣一次、confirm/release终态竞争、幂等/守恒/栅栏与过期保护。日志`.local/phase1b-mysql-tests.log`。合计48个不同Java测试实际通过。
- 首轮四服务真实HTTP **17组PASS**，原始证据`.local/phase1b-20261023T050339Z-e1ae52/evidence.json`：首次V1→V2；四PID25748/19396/30732/32108、端口61011–61014；真实Product校验、缺货全回滚、权限隔离、4并发同键库存初始化、16请求争8单位无超卖、确认/释放/到期、4并发同键Cart PATCH、CRUD/snapshot/ABA/cleanup、Product离线独立启动与恢复、四服务重启持久化。
- 为验证已有数据/已迁移分支可重复执行且不清库，再次同命令运行 **exit0、17组PASS**，原始证据`.local/phase1b-20261023T050519Z-010739/evidence.json`，控制台`.local/phase1b-smoke-repeat-console.log`；四PID30600/28996/31740/29624，端口61487–61490。两轮最终均停止自己启动的JVM、确认监听关闭，现有MySQL3306仍运行。
- 可审阅脱敏归档：`docs/validation/phase1b-2026-10-23.md` 与 `.evidence.json`，含两轮实际PID/端口/时间、48项最新Surefire汇总、命令和边界；原始运行日志留ignored.local。未把token/密码或大运行数据提交为证据。

### 审查中修复与早期失败

按contract-review交叉核对caller/callee、指纹/状态机/库所有权，按verify-change先Maven再真实多服务验证。修复JDK HTTP响应头到达后正文挂起不能覆盖总截止的问题，补慢body/总重试预算/畸形响应等7项loopback测试；真实集成仍使用Product进程。修复Inventory首建及Cart预读/依赖校验在同键并发首请求提交后的preflight拒绝窗口，新增5项确定性交错测试，另以4并发真实HTTP证明各只执行一次。

早期受限Maven卡Mockito动态attach管道，已停止本次测试进程，正常本机权限重跑；不计为通过。首次完整测试的Cart嵌套Mockito stubbing报错，修正后最终verify通过。Inventory测试采用subclass mock-maker避免动态attach依赖。最后代码修复后已重新打包并实际执行两轮smoke，无以旧JAR替代新代码证据。

### 未运行项、风险与停止点

没有执行Docker/Compose/Testcontainers、IDEA GUI点击、MySQL服务重启、新服务checksum破坏试验、Order/Payment或六服务E2E、检测pytest、Vue、负载/性能；不宣称这些通过。HTTP客户端夹具只用于细测截止时间，不替代两轮真实服务通信证据。

expiresAt不自动释放是设计要求；未来Order/Payment未实现前，仅受认证测试客户端能明确确认/释放，遗留预留可能占库存。随机验收/单测数据持久保留，没有擅自清理。.env修改后IDEA配置需同步；直接空环境Application不会自动读取.env。Gate1B已按证据勾选，Phase1C仍未开展。

下一小任务仅建议：在IDEA重新加载根pom并人工复核四份Local配置的模块/JDK/健康检查。本次工作到此停止，不自动实施Order/Payment或其他功能。

最终静态复核exit0：四业务模块清单、两份新IDEA环境与.env逐项一致/不含User私钥和管理员凭据、新代码无他库SQL、当前运行/验证文档链接与围栏、公开证据无真实口令/token、两Python脚本py_compile、PowerShell启动脚本Parser及git diff --check均通过。仅文档/证据在最终业务构建后补充，未再修改Java实现。

## 2026-10-23 — Phase 1-C Order / Payment，六业务进程闭环

### 范围与先决确认

已读取AGENTS及已确认ARCHITECTURE/API_CONTRACT/DATA_MODEL，核实Gate1A双JVM与Gate1B四JVM历史证据。按用户明确授权新增Order/Payment，保持原四服务公开契约/迁移和已有未提交工作。使用contract-review核对caller/callee、状态机、幂等/栅栏/库所有权；使用verify-change执行构建与实际HTTP；受控故障按fault-experiment记录目标、时间和恢复。未接入真实资金、MQ、Kubernetes或检测平台；无提交、推送、合并、改历史或重置数据库。

### 修改文件与行为

- 新增 `order-service/pom.xml`；`src/main/java/local/ms/order/{OrderApplication,Orders,OrderCoordinator,OrderHttp}.java`；`src/main/resources/application.yml`、`db/migration/V1__core.sql`、`V2__coordination.sql`；`src/test/java/local/ms/order/{OrdersTest,OrderMysqlTest,OrderHttpTest}.java` 与mock-maker配置。结构与原Product/Cart一致，默认8085。包含本人订单创建/列表/查询/支付/取消、Cart版本快照、Product批量权威价格/状态、Inventory原子预留、固定明细金额；创建意图先持久化，8类任务/租约/版本CAS与补偿，HTTP在本地事务之外；UNKNOWN持久查询、先close再release、SUCCESS优先confirm；PAID后条件Cart清理独立重试。local/test+loopback一次性保存回滚注入默认false。
- 新增 `payment-service/pom.xml`；`src/main/java/local/ms/payment/{PaymentApplication,Payments,PaymentCommands,PaymentSimulation}.java`；`src/main/resources/application.yml`、`db/migration/V1__core.sql`、`V2__idempotency.sql`；`src/test/java/local/ms/payment/{PaymentsTest,PaymentsMysqlTest,PaymentSimulationTest}.java`。独立8086，接口仅Order服务凭据。持久固定模拟计划/金额/结果、PROCESSING结算、唯一订单和键、防篡改/重复支付、按订单/支付ID查询、CLOSED栅栏；默认SUCCESS/0秒，非默认只允许local/test，0–30秒有界，不暴露客户端选择结果。
- 根 `pom.xml` 加两个业务模块；`service-support/src/main/java/local/ms/support/{SecurityConfiguration,RequestLog,Errors}.java` 与 `src/test/java/local/ms/support/SecurityTest.java`：新增Order/Payment路径授权，并落实原有traceparent字段的有效非零traceId日志/错误关联。共享库没有业务实体或他库Repository，前四服务业务源码和旧SQL迁移未修改。
- 新增 `scripts/configure-phase1c-development.py`、`smoke-six-services.py`，扩展 `run-local-service.ps1`、`.env.example`；增量生成ignored `.env` 及 `.idea/runConfigurations/{OrderService_Local,PaymentService_Local}.xml`。新增 `docs/RUN_SIX_SERVICES.md`、本次validation MD/JSON；更新README、ARCHITECTURE、API_CONTRACT、DATA_MODEL、OBSERVABILITY（仅日志关联边界）、ENV_SETUP、LOCAL_DEVELOPMENT、ROADMAP、TEST_PLAN和本TASK_LOG。

### 数据库与接口效果

在用户已有127.0.0.1:3306/MySQL8.0.44只新建ms_order/ms_payment，及order_app/order_migrate/payment_app/payment_migrate（host=127.0.0.1）。四个随机口令仅存ignored env/IDEA，root口令只经临时MYSQL_PWD用于bootstrap，不保存/不更改。原四Schema/账号/密钥/数据保留。

Order新增orders/order_items/order_operations/coordination_tasks，Payment新增payments/api_dedup，各自Flyway V1/V2与history。运行账号仅自库DML，迁移账号仅自库DDL/DML；六库所有运行/迁移账号跨库读取拒绝已实测。无跨库SQL事务/FK或直接更新其他服务数据。

落实已确认新两服务API与状态机：客户端只传cartVersion，不传金额/身份/状态；冻结金额只由认证Order发送Payment。固定pay/reserve/confirm/release/close/cleanup键按orderId派生。支付UNKNOWN/PROCESSING保留库存；GET404不能证明迟到POST不会成功；关闭栅栏或明确FAILED后才release。首次补偿目标固定，SUCCESS转确认优先。新接口补充文档化边界：接受意图后本库暂不可读时返回202接收回执（details.accepted/orderId）与Location/Retry-After，而非误导为未接受；正常202仍完整Order。前四服务公开方法、字段及业务错误语义不变。

### 实际命令与结果

```powershell
# 临时MYSQL_PWD已提供给bootstrap，不在日志输出值。
python scripts/configure-phase1c-development.py --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --port 3306
$env:JAVA_HOME='D:/JDK/JDK21'
# 由ignored.env装配INVENTORY/ORDER/PAYMENT_IT_DB_URL/USER/PASSWORD与ORDER_MIGRATION_USER/PASSWORD；完整装配命令见validation MD。
.\mvnw.cmd -B -ntp verify
python -u scripts/smoke-six-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21
python -m py_compile scripts/configure-phase1c-development.py scripts/smoke-six-services.py
git check-ignore .env .idea/runConfigurations/OrderService_Local.xml .idea/runConfigurations/PaymentService_Local.xml .local/development/phase1c-setup.json
git -c core.autocrlf=false diff --check
```

- bootstrap exit0，仅上述2库/4账号；`.local/development/phase1c-setup.json`记录MySQL8.0.44及未替换旧凭据。未停止/升级MySQL，未DROP/reset或清测试数据。
- 最终全reactor `verify` exit0，**82项，failures/errors/skipped均0**：support12/User3/Product4/Inventory14/Cart16/Order19/Payment14。24项真实MySQL（Inventory6/Order11/Payment7），5项Order loopback HTTP；六可执行Boot JAR均生成。日志`.local/phase1c-verify-final.log`，Surefire XML与六JAR SHA256汇总于公开validation JSON。未将可控单测依赖冒充跨服务运行。
- 首轮HTTP exit0，19组/441请求，`.local/phase1c-20261023T053250Z-486e27/evidence.json`；该轮后Order有超时映射/202/任务等完善，**最终证据以重新构建后的下一轮为准**。
- 最终增强HTTP **exit0，20组/475请求/6受控故障场景/468实际关联日志**，`.local/phase1c-20261023T053744Z-e094d4/evidence.json`，完成05:40:10.168Z（13:40:10北京时间）。六初始PID/端口为User15868/54178、Product11716/54179、Inventory21332/54180、Cart22284/54181、Order22432/54182、Payment23764/54183。最后Order31060和Payment10548各自在其余五业务进程离线时健康启动。全部本轮JVM最终停止、端口关闭，MySQL3306仍可连接。
- 实际覆盖注册登录/商品/Cart→Order→预留→Payment→确认/查询；同键并发创建、同/异pay键一支付、并发库存不超卖、多行不足原子回滚、Cart版本/权威改价/下架、快照后改价/下架/购物车编辑不改订单、条件cleanup保留新内容、金额注入拒绝、他人404、服务凭据、禁用用户403与后台对账、pay/cancel竞态、固定FAILED释放、PROCESSING重启、真实响应超时、Payment停机/Order重启、reserve成功Order保存失败补偿。所有Order202的Location/Retry-After实际断言通过。
- 可审阅证据 `docs/validation/phase1c-2026-10-23.md` 和 `.evidence.json`，只摘取真实日志与脱敏摘要。超时订单d7551541-be34-4449-8052-fb579960bcc3：05:39:22.862Z真实Payment201/SUCCESS后响应被本机代理延迟；05:39:25.810Z Order记录DEPENDENCY_TIMEOUT，观察UNKNOWN+RESERVED；05:39:27.514Z对账后PAID。保存回滚订单444b5b7b-2dc4-48b7-9ba3-cab2b53c61f4保留真实2件预留明细，经CLOSED/RELEASED到CREATE_FAILED，可售恢复。日志有实际requestId/traceId，不是OTel/Jaeger span。
- Python编译、PowerShell Parser、六业务模块清单、IDEA与env对应/凭据隔离、Git ignore与diff check通过。最终归档仅修正正常参照窗口为首个显式故障前的共同窗口，保留原元数据审计；同步修正smoke脚本标签计算并py_compile，不变更实际请求、测试结论或JAR。此后只有文档/证据与标签元数据修改，无Java变化。

### 修复记录、风险和停止点

初始sandbox拒loopback/MySQL的执行不计通过，获得本机网络权限后重跑成功。Payment首轮真实MySQL的JSON数值node类型比较断言失败已修。发现并修复新两服务JDBC DATETIME对JVM默认时区的依赖；Order旧action任务在取消后不清退可能占用恢复扫描名额，现随状态转换同事务完成过期任务。还修正固定pay键、分页totalElements、202头和已接受回执、完整正文截止、HttpTimeoutException映射、只读100ms有界重试/写不盲重发；全部包含于最终82项与最终JAR验收。

未运行Docker/Compose/Testcontainers、IDEA GUI点击、MySQL服务重启、新服务checksum破坏试验、15分钟支付到期实时时钟测试、全部B-RACE切点、OTel/Prometheus采集、检测pytest、Vue或负载/性能测试；独立OpenAPI文件仍待补充。没有虚构Trace span、指标或检测评分。本次只证明本机原生六进程与上述故障路径，不代表生产部署或完整检测平台。

Order首版单实例，未知期间库存保留至对账/关闭，持续故障会占库存；恢复任务/幂等栅栏长期保留。随机验收数据留在开发Schema，不擅自清理。直接空环境main不会自动读根.env；IDEA修改env后需同步。原仓库既有未提交修改全部保留；未提交/推送/合并。

下一小任务仅建议：补一个“支付截止到期与Payment SUCCESS竞争”的真实HTTP验收场景。本次完成TASK_LOG与证据后停止，不继续开展新功能。
## 2026-11-02 — 六服务后端进度审计与三类缺陷修复

用户要求核查当前进度、六服务完整性，并实际验证/修复 bug。本次保留所有已有未提交工作，未提交、推送、合并、删除分支、改历史或重置数据库。使用 verify-change、contract-review；本机有界故障回归按 fault-experiment 记录。完整可复核命令、源码/测试清单、真实覆盖及未测边界见 [后端复核](validation/backend-review-2026-11-02.md) 和 [脱敏机器证据](validation/backend-review-2026-11-02.evidence.json)。

### 修改与功能

- User/Products/Inventory/Carts 的 UTC DATETIME 读写修复：改用 LocalDateTime，防止连接时区与 JVM 默认时区双重转换；Inventory expires_at 保存原 UTC 微秒。新增 UserMysqlTest/ProductMysqlTest/CartMysqlTest，扩展 InventoryMysqlTest，共4项真实 JDBC/MySQL 回归。
- OrderCoordinator 提取 dueOrders 并按四类来源的最早到期时间稳定取批，避免 LIMIT 50 热批次阻塞后续恢复；OrderMysqlTest 新增51单本地MySQL取批回归，自身夹具最终取消，不干扰既有订单。
- service-support Errors 明确处理405/415/406，保留Allow与JSON信封，使用现有VALIDATION_ERROR；新增ErrorsTest的3项实际MVC分派回归。Payment业务实现未修改。
- smoke-four/six支持 --jvm-timezone；六服务新增时间/截止一致性、协议错误HTTP验证。同步README、三份核心契约/架构/模型文档、ROADMAP、REQUIREMENTS、RUN_SIX_SERVICES、TEST_PLAN与本次validation。

### 实际命令/结果

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
# 从 ignored .env 映射六服务 *_IT_DB_URL/USER/PASSWORD 和 ORDER_MIGRATION_USER/PASSWORD；
# 不输出值，逐行完整映射命令见本次 validation MD。
.\mvnw.cmd -B -ntp -pl service-support '-Dtest=ErrorsTest' test
.\mvnw.cmd -B -ntp verify
python -u scripts/smoke-six-services.py --env-file .env --mysql-client 'C:/Program Files/MySQL/MySQL Server 8.0/bin/mysql.exe' --java-home D:/JDK/JDK21 --jvm-timezone Asia/Shanghai
python -m py_compile scripts/smoke-four-services.py scripts/smoke-six-services.py
git -c core.autocrlf=false diff --check
```

真实基线verify exit0：原82项全部通过，表明原有覆盖未捕获本轮缺陷。真实只读Connector/J探针确认上海时区旧读偏晚8h/旧写参偏早8h；旧JAR加新断言的六进程HTTP exit1，明确失败于User.createdAt的UTC窗口。ErrorsTest修复前exit1（3项失败），修复后exit0（3项通过），未把这些早期失败记作成功。

最终全reactor verify **exit0，90项，失败/错误/跳过均0**；support15/User4/Product5/Inventory15/Cart17/Order20/Payment14，其中29项真实MySQL。原始日志`.local/review-2026-11-02/verify-final.log`，Surefire根属性与六JAR SHA256归档在JSON。新时区映射3项使用真实SELECT CAST，库存时区项包括真实保存和换默认时区重读，不冒充跨进程重启。

新JAR六进程HTTP **exit0，22组PASS/470次实际请求/6受控场景/460条本轮关联日志**，`.local/phase1c-20261102T134008Z-b9a790/evidence.json`，完成北京时间21:42:55。六自有Schema迁移校验/跨库读取拒绝、交易正反/并发/幂等、非UTC时间、实际支付超时UNKNOWN+RESERVED→对账PAID、Payment停机/Order重启及预留后保存失败补偿通过。最后Order/Payment各自在其他5进程离线时健康启动；仅本轮JVM最终停止，MySQL3306保持运行。故障代理回包遇客户端断开产生的Win10053线程输出保留于console，不影响已观察到的业务断言或最终exit0。Python编译与最终diff check均exit0。

### 契约/数据库效果、风险和下一任务

六服务核心业务已实现并通过本机验证；完整项目的监控/检测/前端与部署交付仍未完成。无Schema/迁移/数据所有权/业务状态机变更；UTC语义修复与HTTP协议错误状态纠正在API_CONTRACT明确记录，无静默新增业务字段。保留随机测试记录、原有业务行和持久回执；历史非UTC写入的预留可能需与Order原值只读核对，本次未自动平移。

未运行Compose/Docker/Testcontainers、干净库迁移/checksum破坏、MySQL服务重启、IDEA GUI、全部B-RACE、15分钟真实截止竞争、持续负载/大积压HTTP、Prometheus/OTel、检测pytest、Vue lint/build；独立OpenAPI待补。不宣称无bug、生产就绪或检测系统完成。Order首版单实例，长期依赖不可用仍占库存等待对账；本地公平性回归不替代负载验收。

下一小任务仅建议：新增“真实支付截止到期与Payment SUCCESS竞争”的HTTP回归，断言合法终态及库存守恒。

## 2026-11-03 — Vue 3 + Element Plus 双入口业务前端

用户授权主智能体按项目经理方式组织多个智能体完成架构、原型、开发与测试。本次分工为 API/认证架构、用户端、管理员端三个并行智能体；主智能体负责工程、路由/布局、真实浏览器验收和交付整合。保留已有未提交修改，未提交/推送/合并、改 Git 历史或重置数据库。采用 Sites 本地开发/预览流程和 verify-change 验证要求，没有创建托管站点或发布服务。

### 修改与功能

- 新增 `frontend/` Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router 工程及锁文件、ESLint/Vitest/Playwright 配置。用户端和管理员端采用独立登录页面与布局，后台同时检查真实 `/users/me` 的 ADMIN 角色。
- 用户端实现注册登录、商品搜索分页/详情、真实库存、购物车增改删、全购物车下单、订单列表/详情、模拟付款、取消与个人资料；管理员实现工作台、商品创建编辑和上下架、库存初始化/调整、指定用户状态管理。
- 加入同源五服务代理（Payment 由 Order 内部协调）、过期会话处理、错误 requestId、精确金额、用户隔离的持久原请求/幂等键、202 回执与有界状态查询。修复联调发现的查询参数代理匹配、迟到401、新旧订单GET竞态、身份/导航变化后的迟到响应及无障碍标签。
- 新增 `scripts/test-frontend.py` 真六服务浏览器验收/本地预览执行器；新增 `docs/FRONTEND.md`、`docs/validation/frontend-2026-11-03.md`、四张真实 UI 截图；更新 README 和本日志。详细页面原型、文件分组、接口缺口和启动方法见上述文档。

### 实际命令与结果

```powershell
# frontend/，使用本机已安装的 Node 24，不修改全局 Node 配置
$env:PATH='D:/Tools/Runtimes/Node/nvm/v24.9.0;' + $env:PATH
npm.cmd run lint
npm.cmd test
npm.cmd run build
npm.cmd audit --omit=dev --audit-level=high --registry=https://registry.npmjs.org
# 仓库根目录
python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe
python -m py_compile scripts/test-frontend.py
git -c core.autocrlf=false diff --check
```

最终 lint **exit0**；Vitest **exit0，4文件/26项通过，无跳过**；vue-tsc+Vite build **exit0**；官方 npm 生产依赖审计 **exit0，0漏洞**（仅该依赖审计范围）。最终日志为 ignored `.local/frontend-final-lint.log`、`frontend-final-tests.log`、`frontend-final-build.log`。构建保留 Element Plus 约923kB/gzip297kB分块提示，没有把提示隐藏或宣称做过性能基准。

最终真实六JVM/已有MySQL/Edge/生产dist验收 **exit0，2组通过、无跳过，18.8秒**。证据 `.local/phase1c-20261103T083108Z-b094a3/{frontend-evidence.json,browser-business-evidence.json,frontend-playwright.log}`。覆盖双入口、手机无横向溢出、未登录/普通用户管理访问拒绝；管理员建草稿/库存10+2/上架；用户UI注册、搜索、购物车改为2件、79.80下单付款→PAID/库存确认/购物车清理；第二单取消→CANCELLED/可售恢复10；管理员停用新测试用户、后端拒登录、按响应版本重新启用。实际没有浏览器未捕获pageerror。合成用户、商品、订单均保留，不清理持久数据；全部本轮Java/Vite进程最终停止，MySQL3306保持运行。

早期验收因测试选择器歧义、异步等待和Element Plus装饰节点的点击命中失败，执行器也修复了Windows Unicode输出；完整重跑后通过，失败过程在验证报告中保留。最初镜像npm审计404，改为显式官方registry后通过，不改全局配置。Python编译、ignore隔离和diff check均通过。

### 契约/数据库效果、风险与下一任务

没有修改六服务公共/内部API、SQL/Flyway迁移、数据所有权、订单支付状态机或Java源码。本次真实浏览器测试产生普通业务记录，未重置数据库。前端不携带服务间凭据，不直连内部Payment，不提供未授权角色提升；独立异常检测系统及监控UI仍未实施。

后端尚缺全状态商品列表、管理员用户读取、库存完整版本读取和全局订单/统计；页面明确限制，已有库存首次调整需核实版本。sessionStorage在关闭标签页后丢失，未知写入应在当前页查询/原键确认；JWT无刷新/撤销保持后端现状。未运行本轮Maven全套、Compose/Docker、真实故障注入/支付超时、15分钟实时时钟等待、多浏览器矩阵、负载或生产发布；客户端未知结果由单测覆盖，不冒充本轮故障集成证据。

下一小任务：评审并新增管理员只读库存详情API（完整数量与version），消除首次调整已有库存时人工核实版本的限制。

## 2026-11-03 管理员库存详情与版本读取、前后端完整性审计

### 修改与功能

- 后端契约智能体新增 `Inventory.java` 的 ADMIN `GET /api/admin/inventory/{productId}`，复用自库完整 Stock，补 `InventoryAdminHttpTest.java` 六项权限/错误/公开字段隔离测试与 `InventoryMysqlTest.java` 的非零数量、版本及重复读取无副作用测试。
- 前端智能体修改 `api/index.ts`、`InventoryView.vue`，新增 `api/inventory.test.ts`、`inventoryEditor.ts/test.ts`：自动读取只读版本，409 重新读取后要求人工确认，保留未知写入原请求与原键，防迟到响应，Product 名称读取与库存操作隔离，异常成功响应先校验后清理恢复记录。
- 主智能体扩展 `frontend/tests/e2e/commerce.spec.ts` 的真实 ADMIN 读取/权限/并发/数量版本验证；浏览器发现并修复 Element Plus 初始加载后的 `aria-disabled` 残留。只按锁定状态重建表单组件，编辑模型/幂等状态不重建。
- 更新 `API_CONTRACT`、`ARCHITECTURE`、`DATA_MODEL`、`FRONTEND`；审计智能体新增 `validation/completeness-2026-11-03.md` 并修正 REQUIREMENTS/ROADMAP 当前摘要；主智能体新增 `validation/inventory-admin-2026-11-03.md`、真实截图 `validation/frontend-ui/admin-inventory-version.png`，更新 README/TEST_PLAN/本日志。后续完整性检查使用页面→API→鉴权/持久化→实际证据矩阵，区分业务完成与检测/部署缺口。

### 实际命令与结果

```powershell
# 根目录：本机 JDK21；ignored .env 中 INVENTORY_DB_* 仅在内存映射至 INVENTORY_IT_DB_*。
$env:JAVA_HOME='D:/JDK/JDK21'
.\mvnw.cmd -B -ntp -pl inventory-service -am verify
# frontend/：Node24，保留系统默认配置。
$env:PATH='D:/Tools/Runtimes/Node/nvm/v24.9.0;' + $env:PATH
npm.cmd run lint
npm.cmd test
npm.cmd run build
# 根目录，前端使用最新 production dist。
python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe
git -c core.autocrlf=false diff --check
```

Java范围验证 **exit0，37项通过、0失败/错误/跳过**，support15 + Inventory22，含 **8项真实MySQL**；日志 `.local/inventory-admin-verify-2026-11-03.log`。新增HTTP用例初次运行因Spring初始化Mock记录被计入HTTP断言出现失败，清理初始化调用记录后最终6项及完整范围验证通过；未修改业务以迁就测试。

最终前端 lint、vue-tsc/Vite build **exit0**；Vitest **6文件/38项通过、0跳过**，包括12项新增库存专项测试。日志 `.local/inventory-admin-final-{lint,test,build}.log`。保留Element Plus约923kB/gzip297kB构建体积提示。

真实六JVM/已有MySQL/Edge/production dist 最终 **exit0，2组通过、0跳过，20.3秒**，证据 `.local/phase1c-20261103T110425Z-2e934a/{frontend-evidence.json,browser-business-evidence.json,frontend-playwright.log}`。覆盖重新打开库存页自动版本、readonly、401/403/400/404、公开三字段/管理六字段、重复GET全响应不变、真实并发409后只读刷新/人工重发，付款后已售2、取消后可售10/预留0/版本7；保留原有购物车、订单、双角色与账户控制回归，无未捕获pageerror。

首轮浏览器 **exit1，1组通过/1组失败**（`.local/phase1c-20261103T105918Z-b03705`）：数量框 native disabled 已解除而 aria-disabled 遗留true。局部修复并加显式可操作/ARIA断言，重新构建后完整重跑通过；保留失败证据。诊断与验收启动的Java/Vite进程均已停止，MySQL3306原进程仍运行；`diff --check` exit0。

### 契约/数据库效果、风险与下一任务

兼容新增一条 ADMIN 只读公共接口。公开库存DTO、库存写入CAS/幂等语义、六业务边界、数据库结构/SQL迁移、订单支付状态机均不变；不调用Product或跨库查询，不提交凭据，不重置持久化数据。测试合成记录保留，无提交/推送。

Product不可用隔离、未知写入/畸形成功回执/迟到响应由代码审查与单测覆盖，不声称实际停Product或真实故障注入验证。本轮未运行全仓Maven、Compose/Docker、15分钟真实截止竞争、故障/多浏览器/负载或生产部署。完整性审计结论：核心业务闭环可运行；用户列表/详情版本、全状态商品列表、全局订单管理，以及独立采集/检测/监控UI与最终部署仍未完成，不能宣称项目全部完成。

下一小任务：新增 ADMIN 商品全状态分页查询并接入管理列表，支持直接检索草稿/在售/下架商品。

## 2026-11-03 本地账号、商品与库存数据重建

用户要求替换管理员、重建50名手机号用户且id=username、50个完整商品及库存，随后明确同意同时清理关联购物车、订单、支付与预留等旧测试记录。由后端身份、前端、数据脚本智能体分工，主智能体负责合同、真实执行/备份/联调与交付。

### 修改

共享Checks/JWT、User管理与内部查询、Cart snapshot/cleanup兼容账号型用户ID，其他资源UUID不变；User新增显式local/test短密码登录与管理员初始化开关，公开注册仍10–72字节且生成UUID。前端登录与注册校验分离，管理用户操作支持手机号ID。补对应Java/前端测试。

新增两阶段reset/populate脚本及Python测试：reset默认只读，获得明确清理授权后先备份六库再逐库清理、导入51用户；populate使用现有管理员API建50商品/库存，并保存幂等原请求/核对51次登录。增加专用真实浏览器场景，更新运行脚本的本地User环境传递与日志脱敏。三份合同、FRONTEND、README、.env.example已更新；操作说明与完整修改列表/证据见 [LOCAL_DEMO_DATA](LOCAL_DEMO_DATA.md) 和 [本轮验收](validation/local-demo-2026-11-03.md)。具体手机号、密码/哈希、清单和备份只在ignored本机文件。

### 实际验证及执行

- JDK21，内存注入六服务 `*_IT_DB_*` 与Order迁移凭据：`mvnw.cmd -B -ntp verify` **exit0，107项通过（30项真实MySQL），0失败/错误/跳过**。最初无IT环境的构建有30项跳过，未算通过；后续全量实跑日志 `.local/demo-seed/maven-verify-mysql.log`。
- Node24，frontend目录 `npm.cmd run lint`、`npm.cmd test`、`npm.cmd run build` **全部exit0**，Vitest **7文件/43项通过**；保留Element Plus体积提示。
- `& .local/pytest-env/Scripts/python.exe -m pytest scripts/test_reset_local_demo.py scripts/test_populate_local_demo.py -q` **exit0，23项+24子用例通过**；使用隔离pytest环境，系统Python未改。四个修改/新增运行脚本 `python -m py_compile ...` 与 `git -c core.autocrlf=false diff --check` 通过。
- `python scripts/test-frontend.py --node D:/Tools/Runtimes/Node/nvm/v24.9.0/node.exe --demo-manifest .local/demo-seed/manifest.json` **exit0，真实六JVM/MySQL/Edge专项1组通过、0跳过、8.8秒**；覆盖账号型身份、两种登录、注册限制、付款/取消库存守恒及手机号ID状态管理，证据 `.local/phase1c-20261103T115705Z-b4f010/`。
- 原库先备份到 `.local/backups/demo-reset-20261103T115236Z-1f5226f5/`；经授权reset后API初始化、51次登录验证PASS。浏览器测试后再次备份并重建，避免保留验收交易；第二备份 `.local/backups/demo-reset-20261103T115830Z-5665c309/`。最终populate **PASS**（51登录+50商品+50库存），最终SQL及HTTP独立核验 **PASS**，分别记录在 `.local/demo-seed/populate-final-evidence.json` 和 `final-state-evidence.json`。

最终51用户全部ACTIVE且id=username，50商品全上架，50库存各100–190件/合计7250件，预留/已售/version均0；旧交易和新验收交易均清除，保留50条正常INITIAL库存台账。六库Flyway各2条历史保留，六服务8081–8086健康UP、前端5173已启动。用户/商品CSV保存在 `.local/demo-seed/`，不提交。

### 契约/数据库效果与风险

用户身份契约兼容扩展，商品/订单等ID和状态机不变；没有DDL/Flyway变更、跨库SQL或新增业务服务。此次实际删除已获用户明确授权，包括所有关联交易表及幂等记录；分别使用各自schema凭据，不修改库权限，MySQL持续运行。本机环境已切换新管理员与本地密码策略，旧配置已备份。没有提交/推送。

六库重建不是一个分布式事务；失败记录已提交和结果未知schema，不自动回滚。备份已检查非空/哈希，未演练恢复。未运行Compose/生产部署、多浏览器/负载或故障注入，未实现新的监控检测功能。下一小任务：补管理员用户分页与详情读取（含version），支持直接管理这批演示用户。

## 2026-11-06 六服务可观测性与业务回归

### 实现与文件

- 六份 `*-service/src/main/resources/application.yml` 导入共享观测配置。沿用各服务自己的 Actuator。`service-support/pom.xml`、`src/main/resources/observability.properties`、`BusinessMetrics.java` 配置 Prometheus 注册表、低基数服务名、业务 HTTP histogram 与管理探针过滤。`SecurityConfiguration.java` 放行受限网络内的 GET 指标读取。
- `ServiceLogFormatter.java`、`RequestLog.java`、`Errors.java` 统一 UTC 单行 JSON、错误分类、请求状态和路由模板。`TraceCorrelation.java`、`ProductClient.java`、`order-service/.../OrderHttp.java` 让 Java Agent 传播当前客户端 Span，无 Agent 时仍可使用合法入站头关联日志。`ObservabilityTest.java` 覆盖真实活动上下文优先、脱敏及探针过滤。
- `compose.yaml` 和 `infrastructure/` 下的 Dockerfile、构建上下文白名单、MySQL 初始化、Prometheus 抓取/规则/规则测试、Jaeger 脱敏配置、凭据/Agent 准备、Compose 验收脚本及 README 构成独立本地观测栈。六业务 JAR 分容器运行，MySQL、Prometheus、Jaeger 为基础设施。镜像 digest 固定，Java Agent 固定 2.33.1 并校验 SHA-256。
- `detection-platform/metrics_snapshot.py` 和 `test_metrics_snapshot.py` 按六个 `service.name` 读取同一时刻的业务特征、可用性与缺失标记。`scripts/smoke-observability.py` 验证真实请求、Span、规则、检测端读取、停机和恢复。`smoke-four-services.py` / `smoke-six-services.py` 支持独立 JAR 目录与新版 JSON 核验；常规业务烟测继续接受历史日志。`run-local-service.ps1` 加可选 Agent 启动方式并传递 User 的本地登录配置。
- 更新 README、OBSERVABILITY、ROADMAP、ARCHITECTURE、API_CONTRACT、RUN_SIX_SERVICES、TEST_PLAN、ENV_SETUP、REQUIREMENTS 以及本日志。`.gitattributes` 为 Linux MySQL 初始化脚本固定 LF，便于 Windows 检出后构建。逐服务采样值、真实 Trace 和复跑命令见[验收记录](validation/observability-2026-11-06.md)，机器可读证据见[验收数据](validation/observability-2026-11-06.evidence.json)。

### 实际命令与结果

使用新的原生 MySQL 8.0.44 数据目录（本轮回环端口 58273）及独立 Compose 项目 `phase2-obs-smoke`，未连接开发库做写入。根目录 JDK 21 构建的 IT 环境从私有测试配置映射，未打印凭据：

```powershell
$env:JAVA_HOME='D:/JDK/JDK21'
foreach ($line in Get-Content .local/phase2-lab/.env) {
    if ($line -match '^((?:USER|PRODUCT|INVENTORY|CART|ORDER|PAYMENT))_DB_(URL|USER|PASSWORD)=(.+)$') {
        [Environment]::SetEnvironmentVariable(($Matches[1]+'_IT_DB_'+$Matches[2]),$Matches[3],'Process')
    } elseif ($line -match '^(ORDER_MIGRATION_(?:USER|PASSWORD))=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process')
    }
}
.\mvnw.cmd -B -ntp verify
# 新的测试构建目录含与工作区相同的模块 POM 和 src，避开正在运行的 JAR。
.\mvnw.cmd -B -ntp -f .local/phase2-build/pom.xml -DskipTests package
python -u scripts/smoke-six-services.py --env-file .local/phase2-lab/.env --jar-root .local/phase2-build --jvm-timezone Asia/Shanghai
python -u scripts/smoke-observability.py --env-file .local/phase2-lab/.env --jar-root .local/phase2-build --agent .local/observability-tools/opentelemetry-javaagent-2.33.1.jar --prometheus .local/observability-tools/prometheus-3.13.3.windows-amd64/prometheus.exe --check-outage
& .local/pytest-env/Scripts/python.exe -m pytest -q detection-platform/test_metrics_snapshot.py
& .local/observability-tools/prometheus-3.13.3.windows-amd64/promtool.exe check config infrastructure/prometheus/prometheus.yml
& .local/observability-tools/prometheus-3.13.3.windows-amd64/promtool.exe test rules infrastructure/prometheus/rules.test.yml
& .local/phase2-tools/jaeger-2.23.0-windows-amd64/jaeger.exe validate --config infrastructure/jaeger/config.yml
$env:OBS_JAR_ROOT='.local/phase2-build'
$env:PROMETHEUS_HOST_PORT='19090'
$env:JAEGER_UI_HOST_PORT='26686'
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env config --quiet
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env up --build -d
python infrastructure/check-compose.py --pause-test-db-only
docker compose -p phase2-obs-smoke --env-file .local/observability-compose/config.env stop
git -c core.autocrlf=false diff --check
```

- 上列最终命令均退出 0。Maven **109 项全部通过（含 30 项真 MySQL），零跳过**。完整业务烟测 **22 组、401 次实际 HTTP**，记录在 `.local/phase1c-20261106T070714Z-dad094/evidence.json`。构建日志在 `.local/phase2-lab/verify.log`。初轮使用原目标目录打包遇到 Order JAR 被占用，旧套件重启 Order 失败（退出 1，`.local/phase1c-20261106T070123Z-14e4a7/`）；已切换隔离构建并完整重跑，根目录产物也已成功重新打包。
- Prometheus 查询得到六套 QPS、5xx、平均耗时、P95、CPU、堆比例；检测读取与真停机时的 null、is_missing 均通过。Jaeger 实测 **4 条独立 Trace，7 条已核对的跨服务父子 Span 边**。Product 停机时其余五个目标仍可用，Cart 返回 503；重启后恢复。最终原生验收 `.local/phase2-20261106T071009Z-79c832/evidence.json`。另用 `run-local-service.ps1 product -JavaAgent ...` 在隔离配置下读 `/api/products`，生成并检索到 Trace `6cee0380198bc8a4bb796d3d272b24c8`。
- Compose 真正启动九个容器并完成建库、六目标采集。专用 MySQL 暂停 27 秒后恢复；两轮六服务全返回 503，实际六条 5xx 速率为正。另完整停止 Cart，单目标 `up=0`、特征缺失、告警触发/清除均验证。原始结果 `.local/observability-tools/{compose-5xx,compose-availability}.json`。容器已停止，卷保留；原生验收 JVM、Prometheus、Jaeger、隔离 MySQL 已停止，开发 MySQL 3306 仍在运行。
- Python 快照解析 **2 项通过**；promtool 配置（9 条规则）、合成规则用例、Jaeger 配置、Compose 静态校验均通过。合成用例仅验证规则逻辑，表中数值来自真实抓取。没有安装故障控制端点。

### 契约、限制与下一步

新增受限网络内只读 `GET /actuator/prometheus`；错误体的既有 traceId 字段现在可来自真实活动 Span。业务服务保持六个；没有业务 API 字段、数据库迁移、数据所有权、支付/库存/订单状态机变更。Jaeger 使用有界内存并在停止后释放，脱敏摘要可长期复核。此次样本不用于性能对比；未运行检测模型、长期负载、前端 UI 或生产部署验收。未提交或推送。

下一小任务：为六服务 JSON 日志增加断点续读，实测轮转与读取端重启后不重计、不丢失已完整写入的事件。

## 2026-11-23 统计检测器滑动窗口设计与选型

用户要求制作统计检测器按滑动窗口计算基线的详细设计与选型对比方案。本轮只做文档设计，保留工作区已有改动；没有实现或启动检测器。

### 修改文件与内容

- 新增 [STATISTICAL_BASELINE_DESIGN](STATISTICAL_BASELINE_DESIGN.md)：区分已有两分钟 HTTP 特征窗口与历史基线窗口，对比点数/时间/不重叠/衰减/双窗口/季节窗口以及 Z-Score、MAD、IQR、分位数、EWMA、CUSUM。推荐 30 分钟时间窗口 Median/MAD，以同窗口 Z-Score 对照，参数待回放校准。
- 更新 [DETECTION_DESIGN](DETECTION_DESIGN.md)：加入详细方案入口，并保留方案尚未实现及融合示例未经验证的边界。
- 更新本日志：记录文档检查、公式核算、影响与下一任务。方案覆盖来源时间、异常延迟准入、低流量、零尺度、冻结/过期/恢复、严格大于 0.7 的映射、缺项降级和公平实验；引用 Prometheus、NIST、SciPy、Python 与 Pandas 官方资料。

### 实际验证命令与结果

在仓库根目录执行：

```powershell
git -c core.autocrlf=false diff --check -- docs/DETECTION_DESIGN.md docs/STATISTICAL_BASELINE_DESIGN.md docs/TASK_LOG.md
python -c "from pathlib import Path; import re; p=Path('docs/STATISTICAL_BASELINE_DESIGN.md'); s=p.read_text(encoding='utf-8'); targets=re.findall(r'\]\(([^)]+)\)',s); links=[x for x in targets if not x.startswith('https://')]; missing=[x for x in links if not (p.parent/x).exists()]; print({'local_links':len(links),'missing':missing,'fences':s.count(chr(96)*3),'replacement_characters':s.count(chr(65533))}); raise SystemExit(bool(missing) or s.count(chr(96)*3)%2 or chr(65533) in s)"
python -c "from pathlib import Path; p=Path('docs/STATISTICAL_BASELINE_DESIGN.md'); bad=[i for i,s in enumerate(p.read_text(encoding='utf-8').splitlines(),1) if s.rstrip()!=s]; print({'new_document_trailing_whitespace':bad}); raise SystemExit(bool(bad))"
python -c "from statistics import median; s=1.4826*0.010; f=lambda r: 0.7*r/3.5 if r<=3.5 else min(1,0.7+0.3*(r-3.5)/(6-3.5)); print({'scale':s,'r180':0.060/s,'score180':f(0.060/s),'r140':0.020/s,'score140':f(0.020/s),'threshold_score':f(3.5),'strict_boundary':f(3.5)>0.7,'points30m':1800//15,'effective_coverage':96/120,'payload_KiB':6*7*120*8/1024})"
```

以上最终命令均 exit 0。详细方案 6 个本地链接均存在，12 个代码围栏成对、无替换字符、无行尾空白。Git 检查覆盖已跟踪文件；新文档的空白由 Python 单独检查，未暂存。公式核算得到 r≈4.0469、score≈0.7656，以及 r≈1.3490、score≈0.2698；阈值分数等于 0.7 时严格比较为 false。120 点、80% 覆盖率及 39.375 KiB 数值本体容量均为设计算术，不是实测性能。独立只读审查修正了恢复期候选保留上限、事件双向一对一匹配和 F1 零分母定义。

未运行 Maven、pytest、Vue、Compose、服务集成或真实故障注入：本轮仅编辑文档，无运行代码变更。没有检测准确率、延迟、内存开销或端到端通过结果。

### 影响、风险与下一任务

无业务 API、数据库结构/所有权、六服务边界或业务状态机变更；未创建监控 API、SQLite 表、基础设施或运行数据。未修改任务书，未提交、推送或重置数据库。

主要待验证项是 15 秒重叠特征的误报率、正常负载切换、MAD 零尺度、低流量统计可用性和长异常后的恢复；现有快照丢弃来源样本时间，持续采集需先补齐。参数与融合运行模式属于候选设计，不能作为算法效果结论。

下一小任务：实现无网络、无数据库的时间滑动窗口与 MAD/Z-Score 评分纯函数，使用 pytest 验证因果边界、缺失、零尺度及严格 >0.7 的行为。

## 2026-11-23 规则检测器设计与选型方案

### 交付内容

用户要求制作规则检测器设计和技术选型的详细对比方案。本轮新增 [RULE_DETECTOR_DESIGN_COMPARISON](RULE_DETECTOR_DESIGN_COMPARISON.md)，提出 Prometheus 窗口特征加 Python 声明式规则、SQLite 持久状态的方案；比较直接条件代码、Python 配置规则、Prometheus 原生告警、组合方案、Grafana、Drools、Flink，以及 Python 通用规则库。

文档覆盖当前实现缺口、五类核心观测规则与平台数据质量规则、候选阈值、样本门槛、时间对齐、缺失处理、状态转移、规则配置、评分与三算法模式、持久化、事件关联、24 次候选故障实验和分步实施。查阅最新任务书正文与官方工具资料；所有初始阈值和成本判断均标明为设计选择，没有填入实验成绩。

两路只读审查修正了规则幂等键缺少 rule_id、查询时间与记录规则实际窗口边界不一致、时点指标误写为窗口指标，以及布尔规则不能套用数值阈值校验的问题。已有业务代码、运行配置和基础设计合同保持原样，本轮新增方案不代表其内容已实施。

### 实际验证

在仓库根目录执行：

```powershell
python .local/rule-detector-design-20261123-check.py
git -c core.autocrlf=false diff --no-index --check -- NUL docs/RULE_DETECTOR_DESIGN_COMPARISON.md
git -c core.autocrlf=false diff --check -- docs/TASK_LOG.md
```

文档校验脚本保存在 ignored `.local`，退出 0：UTF-8、代码围栏配对、17 个本地链接、1 个 JSON 配置示例、评分 0.7 严格边界、容量算式及行尾空白检查通过。新文档的 no-index 检查退出 1、无错误输出；该退出码表示与 NUL 存在内容差异，不是检测器测试失败。TASK_LOG 的 diff 空白检查退出 0。

本轮未运行 Maven、pytest、Vue lint/build、Compose、真实故障注入或检测效果测试；只交付文档，没有可据此宣称通过的检测器实现。

### 契约影响 风险与下一任务

本轮无 API、数据库、六服务边界、业务状态机或遥测实现变更，无提交/推送。后续新增采集字段、SQLite 表和监控接口时需同步对应合同并使用 contract-review；规则代码完成后使用 verify-change，实际注入时使用 fault-experiment。

待验证风险是服务流量下的阈值与最小样本量、源样本新鲜度及窗口覆盖、SQLite 重启恢复、融合模式校准。建议下一小任务：实现 availability 规则纯函数和状态转移，覆盖重复/乱序、持续触发、缺失不恢复与布尔评分；暂不扩展业务 API 或数据库。

## 2026-11-23 告警关联与定位选型方案

### 交付内容

新增 [ALERT_CORRELATION_DESIGN](ALERT_CORRELATION_DESIGN.md)，建议采用 Python 时间窗口候选检索、真实调用依赖、日志和 Trace 证据及可解释候选排序，复用既有 Prometheus、OTel/Jaeger 和规划中的 SQLite、Flask、Vue。比较纯时间分组、Alertmanager、规则与依赖图、仅 Trace 定位和研究算法，明确通知分组与事件定位的职责。

方案覆盖观测与告警持续段、时间精度、同服务去重、跨服务关联门槛、防传递性误合并、长期事件、迟到和恢复、证据脱敏与留存、候选表和 API、检查项模板及回放评价。核对实际拓扑包含 Order→User，且 Payment 不直接调用 Inventory。Order 下游超时可能对外返回 202；支付业务结算延迟不等于 HTTP 延迟，实验必须区分。接口定位不能由服务级 P95 直接推断。

独立只读审查补齐三处：日志规则产生 Order 依赖超时告警的输入链路；迟到证据对两个单告警事件的有审计事务归并；安静期内复发沿用原事件、确认恢复后复发新建事件的边界。

### 实际验证

在仓库根目录执行以下文档检查：

```powershell
@'
from pathlib import Path
import re
p = Path('docs/ALERT_CORRELATION_DESIGN.md')
s = p.read_text(encoding='utf-8')
local = [x.strip('<>') for x in re.findall(r'\]\(([^)]+)\)', s) if not x.startswith(('https://', 'http://', '#'))]
missing = [x for x in local if not (p.parent / x.split('#')[0]).resolve().exists()]
fences = sum(line.startswith('```') for line in s.splitlines())
trailing = [i for i, line in enumerate(s.splitlines(), 1) if line.rstrip() != line]
print({'lines': len(s.splitlines()), 'local_links': len(local), 'missing_links': missing, 'fences': fences, 'replacement_character': '\ufffd' in s, 'trailing_whitespace': trailing})
assert not missing and fences % 2 == 0 and '\ufffd' not in s and not trailing
'@ | python -
git -c core.autocrlf=false diff --no-index --check -- NUL docs/ALERT_CORRELATION_DESIGN.md
git -c core.autocrlf=false diff --check -- docs/TASK_LOG.md
```

Python 检查退出 0：13 个本地链接存在，4 个 Mermaid 代码围栏配对，无替换字符或行尾空白。新文件 no-index 检查退出 1、无错误输出，表示与 NUL 存在内容差异。TASK_LOG 空白检查退出 0。Mermaid 仅检查源文本与围栏，未做图形渲染验证。

未运行 Maven、pytest、Vue lint/build、Compose、服务集成、故障注入或性能实验；本轮仅设计文档，没有运行实现或检测效果成绩。

### 影响 风险与下一任务

本轮只新增方案并追加任务日志；未修改正式 API、数据库结构、遥测实现、六服务边界或业务状态机，未引入运行基础设施、提交或推送。候选字段、状态、接口和表结构在实际实现前同步正式合同并使用 contract-review。

风险集中在日志增量消费尚未实现、下游字段缺少结构化、Jaeger 内存证据淘汰、相邻或共享上游多故障误合并，以及时间窗口对定位精度的限制。窗口和排序效果需按故障批次回放验证，不能将算法证据等级当作概率。

下一小任务：实现无网络、无数据库的告警关联纯函数，用 pytest 验证时间边界、持续段去重、支付慢与订单下游超时、无 Trace、独立双故障和模糊桥接反例。

## 2026-11-23 孤立森林检测器设计方案

### 交付内容

新增 [ISOLATION_FOREST_DESIGN](ISOLATION_FOREST_DESIGN.md)，并在 DETECTION_DESIGN 增加方案入口。以六个服务独立建模、请求率/P95 延迟/5xx 错误率/进程 CPU 四维特征为首版候选，明确 15 秒评分、120 秒 HTTP 特征支持区间、CPU gauge 口径、缺失与低流量门控、正常样本筛选、时间切分、固定校准映射、每日更新和模型回滚。

方案给出 scikit-learn 候选参数、分数方向、严格 >0.7 的分段映射、IF 独立与规则降级及融合模式、训练/评分组件职责、真实故障评价和分步实施。特别说明恒零错误率的检测盲区、相邻窗口泄漏、正常新负载误报、校准退化及模型分数不等于故障概率。所有数值示例均为设计算术，无实验成绩。

直接读取最新任务书 word/document.xml 的 P010、P014 核对需求；首次终端输出存在编码显示问题，以 Python UTF-8 模式重读后确认。查阅原论文、scikit-learn、Prometheus 官方资料。独立只读审查确认映射与阈值一致，24 小时 70%/15%/15% 划分在扣除隔离前约有 504/108/108 个 120 秒块；满足 256/100/100 门槛是可能的，但校准与发布验证段余量有限，不足时不发布。

### 实际验证

在仓库根目录执行：

```powershell
python -X utf8 .local/isolation-forest-design-20261123-check.py
git -c core.autocrlf=false diff --check -- docs/DETECTION_DESIGN.md docs/TASK_LOG.md
```

校验脚本位于 ignored `.local`，退出 0：UTF-8、无替换字符及行尾空白、8 个本地链接、10 个代码围栏、1 个 Python 配置块语法、总设计入口检查通过。四个映射示例为 0.35、0.70、0.775、1.00；在 1,001 个 Decimal 网格点上验证映射范围、单调性及严格阈值等价，边界 0.7 不触发。每天 5,760 条/服务、六服务 34,560 条、120 秒抽样最多 720 点/服务和 87.5% 窗口重叠为算术检查。Git diff 空白检查退出 0；新文件空白由脚本单独覆盖，未暂存。

未运行 Maven、pytest、Vue lint/build、Compose、模型训练、多服务集成或真实注入：本轮仅交付设计，无运行代码变更。脚本检查不构成检测器测试或效果验证。

### 契约影响 风险与下一任务

仅新增设计文档、总设计入口和本条日志，未改变业务 API、数据库结构/所有权、服务边界、业务状态机或实际遥测口径；未创建监控接口、模型、运行数据或基础设施，未提交、推送或重置数据库。

主要风险为四维模型在低流量时的覆盖不足、恒零错误率无法有效分割、近期正常数据不足、源时间与窗口覆盖尚未采集，以及融合后异常分数被稀释。下一小任务：实现四维特征构建、质量门控和分数映射纯函数，以 pytest 验证字段顺序、缺失、低流量、校准退化及严格 >0.7 边界，再推进采集和训练。

## 2026-11-29 Phase 2 检测端日志增量读取

- 新增 `detection-platform/log_collector.py`、`log_record.py` 和 `test_log_collector.py`。六服务按文件身份、完整行字节偏移和已消费前缀摘要续读。经字段筛选的事件与游标按服务在一个 SQLite 事务内提交，可单次扫描或持续轮询。缺失文件、坏行、压缩交接及读取失败有逐服务反馈。
- 新增 `compose.log-files.yaml`，为六个服务分别绑定可被宿主采集器读取的日志目录。新增 `scripts/smoke-log-collector.py` 和[验收记录](validation/log-collector-2026-11-29.md)。更新仓库及 infrastructure 的 README、OBSERVABILITY、ARCHITECTURE、DATA_MODEL、REQUIREMENTS、ROADMAP 和本日志。
- 新增的是检测端私有 SQLite 数据结构。六服务的 HTTP 接口、MySQL/Flyway、业务状态机和既有事件格式没有变更。未提交或推送。

在仓库根目录实际执行：

| 命令 | 结果 |
| --- | --- |
| `& .local/pytest-env/Scripts/python.exe -m pytest -q detection-platform` | exit 0，18 项通过，含 16 项日志用例和 2 项原指标测试。覆盖半行、跨重启、实际文件读取量、轮转、写入失败回滚、缺失及脱敏。 |
| `python scripts/smoke-log-collector.py --source .local/phase2-20261106T071009Z-79c832` | exit 0，六 JVM 的真实请求归档逐条匹配。已提交行从 12 增至 18，强制终止后补读至 48，gzip 轮转后 219，空重扫仍为 219。 |
| `docker compose --env-file .local/observability-compose/config.env -f compose.yaml -f compose.log-files.yaml config --quiet` | exit 0。独立 Compose 项目还完成九容器启动、六服务实采及停止后补读。SQLite 与源文件的 192 条事件（其中 18 条请求）一致，第三次扫描新增 0。完整命令及保留卷见验收记录。 |
| `python -m py_compile detection-platform/log_record.py detection-platform/log_collector.py detection-platform/test_log_collector.py scripts/smoke-log-collector.py` | exit 0。范围内已跟踪文件的 `git -c core.autocrlf=false diff --check`、新增文件 UTF-8 和行尾空白检查通过。 |

另在该专用项目单独启动 MySQL 和 Product，将测试容器的 Logback 轮转阈值设为 8 KB。持续采集期间 JVM 自动生成两个 gzip 归档。停止后将全部源文件与 SQLite 对照，59 条事件全部相符（34 条请求、25 条后台事件），再启动读取端两次均新增 0。配置、复跑步骤和产物位置见同一验收记录。

开发中回归测试复现了原文件与 gzip 副本同时可见时重复计数的问题。修复后，首次启动与已有游标两种交接场景均通过。保证范围为源文件追加写入、轮转归档保留至检测端补读；已经删除的历史无法还原。压缩前缀有多个候选时报告歧义，实验期间应保留足够的文件及 SQLite 空间。本轮未重跑 Maven、Vue 或模型评估；验证集中于检测采集器、真实服务文件和 Compose 接入。

下一小任务：从 `log_events` 按服务和 UTC 窗口计算错误及超时次数，覆盖没有错误、日志源缺失和迟到事件三种情况。

## 2026-11-29 Phase 3 路线图细化

更新[路线图](ROADMAP.md)和本日志。依据 11 月 23 日周总结、数据集与检测器选型、11 月 29 日采集验收，把 Phase 3 拆成 4 个建议实施周、8 项任务和 Gate 3。排期从日志分窗与首条可用性规则开始。真实特征可回放后同步积累多负载正常样本，再做分服务统计、IF 训练、融合和 SQLite 重启验证。

在仓库根目录运行以下检查。现有采集端 pytest 通过 18 项，路线图内 15 个相对链接均找到目标，8 项任务与 Gate 3 均为待办，所列需求编号齐全。三条检查命令均退出 0。

```powershell
& .local/pytest-env/Scripts/python.exe -m pytest -q detection-platform
@'
import re
from pathlib import Path
p = Path("docs/ROADMAP.md")
s = p.read_text(encoding="utf-8").split("\n## Phase 3 ", 1)[1].split("\n## Phase 4 ", 1)[0]
links = re.findall(r"\]\(([^)\n]+)\)", s)
assert all((p.parent / link).is_file() for link in links)
assert re.findall(r"^- \[ \] \*\*3\.(\d+) ", s, re.M) == list("12345678")
assert {"R-01","R-02","R-03","R-04","R-05","R-06","R-09","R-10","R-13"} <= set(re.findall(r"R-\d\d", s))
assert "- [ ] **Gate 3" in s
print(len(links), "local links checked")
'@ | python -X utf8 -
git -c core.autocrlf=false diff --check -- docs/ROADMAP.md docs/TASK_LOG.md
```

本次仅改规划文档。业务 API、数据库和运行代码无变更，未运行 Maven、Vue、Compose、训练或故障注入。模型发布的主要依赖是最近一天内各服务合格的正常窗口，尤其要单列低流量服务的覆盖缺口。

下一小任务为 3.1，从 `log_events` 读取单服务窗口，用 pytest 验证真实零值、来源缺失、迟到和重放。

## 2026-11-29 Phase 3.1 日志分窗

- 新增 `detection-platform/log_window.py`。查询使用 `(start, end]` 和九位 UTC 事件时间，按服务返回 `log_error_count`、`timeout_count`、缺失原因及各轮来源质量。排除 Actuator 请求，保留订单后台 WARN 的显式超时。直接查询已提交事件，迟到行可修订原窗口。
- 更新 `detection-platform/log_collector.py`、`log_record.py`。采集器在原日志 SQLite 中增加轮次和逐服务质量两张表，将 v1 原位升级为 v2。逐服务提交事件、游标和质量，读源失败保留具体错误，数据库写失败保留未完成轮次。未知 Actuator 子路由在入库前归一化。
- 新增 `detection-platform/test_log_window.py`、`test_log_quality.py`，扩展 `scripts/smoke-log-collector.py` 的真实请求回放。同步 [观测契约](OBSERVABILITY.md#按服务查询日志窗口)、[检测设计](DETECTION_DESIGN.md)、[数据模型](DATA_MODEL.md#sqlite-检测数据边界)、[架构](ARCHITECTURE.md)和[路线图](ROADMAP.md)。

在仓库根目录使用 Python 3.13.13、SQLite 3.51.2 实际执行以下命令。

| 命令 | 结果 |
|---|---|
| `& .local/pytest-env/Scripts/python.exe -m pytest -q detection-platform/test_log_window.py detection-platform/test_log_quality.py` | exit 0，26 项通过。覆盖纳秒边界和时区、六服务隔离、错误分类、探针、完整零值、缺源和坏轮原因、迟到修订、重扫、v1 兼容和事务回滚。 |
| `& .local/pytest-env/Scripts/python.exe -m pytest -q detection-platform` | exit 0，44 项通过，含原有采集和指标快照回归。 |
| `& .local/pytest-env/Scripts/python.exe scripts/smoke-log-collector.py --source .local/phase2-20261106T071009Z-79c832` | exit 0。重启、轮转后入库 219 条，空重扫仍为 219 条。独立分窗回放的六次 CLI 查询均与原始行逐服务核对一致。 |
| `& .local/pytest-env/Scripts/python.exe -m py_compile detection-platform/log_collector.py detection-platform/log_record.py detection-platform/log_window.py detection-platform/test_log_quality.py detection-platform/test_log_window.py scripts/smoke-log-collector.py` | exit 0。 |
| `git -c core.autocrlf=false diff --check -- docs/ARCHITECTURE.md docs/DATA_MODEL.md docs/DETECTION_DESIGN.md docs/OBSERVABILITY.md docs/ROADMAP.md docs/TASK_LOG.md` | exit 0。 |

归档回放覆盖 UTC 2026-11-06 `(07:10:20, 07:12:05]`。219 条真实请求中有 136 条探针；Cart 有 6 条业务错误，其余五服务均为 0，六服务超时数均为 0。回放在临时目录以 15 秒模拟轮次读取原始请求，所得逐轮质量仅描述本次回放，原现场缺少同期质量记录。

质量判定默认允许相邻轮次最多间隔 30 秒，调用方可调。空活动文件且覆盖完整时可得 0；已缺源、缺轮次或无法核实完整性的窗返回 null。旧库无法补证历史质量，未写完的事件只能在补齐并采集后参与计数。契约影响限于检测端日志 SQLite 和本地查询。业务 HTTP、六套 MySQL、服务边界和交易状态机均无变更。本轮未运行 Maven、Vue、Compose 或新一轮在线六服务实验。

下一小任务为 3.2 的首条可用性规则，先验证新鲜 `up=0` 连续样本的触发与恢复，以及重复或过期样本不推进计时。

## 2026-11-29 Phase 3.2 首条可用性规则

- 新增 `detection-platform/availability_source.py`、`availability_rule.py`、`availability_monitor.py` 和对应的三个 `test_availability_*.py` 文件。每轮查询按目标配对原始 `up` 与抓取时间，六服务独立判定。只有连续有效失败达到触发时长才开告警，只有连续有效成功达到恢复时长才关闭。入队比较使用未舍入的 `> 0.7`。整轮 Prometheus 查询失败输出一条平台故障。
- 新增检测端 `.python-version`、`requirements-test.txt` 和 [README](../detection-platform/README.md)，同步[观测契约](OBSERVABILITY.md#运行抓取可用性规则)、[检测设计](DETECTION_DESIGN.md#第一条可用性规则)、[规则选型说明](RULE_DETECTOR_DESIGN_COMPARISON.md)、[版本决策](DECISIONS.md)和[路线图](ROADMAP.md)。现有指标快照和 Prometheus recording rules 继续服务原调用方。业务 HTTP、数据库、交易状态机和基础设施配置均无变更。

### 干净环境验证

在仓库根目录用 CPython 3.13.13 新建 Windows venv，初始仅有 pip 26.0.1。以下命令均退出 0。全新目录的通用复跑步骤见[检测端测试环境](../detection-platform/README.md)。

```powershell
python -m venv .local/phase32-env-1795948911932/venv
$testPython = '.local/phase32-env-1795948911932/venv/Scripts/python.exe'
& $testPython -m pip --isolated install --require-hashes --only-binary=:all: -r detection-platform/requirements-test.txt
& $testPython -m pip check
& $testPython -m pytest -q detection-platform/test_availability_rule.py detection-platform/test_availability_source.py detection-platform/test_availability_monitor.py
& $testPython -m pytest -q detection-platform
& $testPython -m py_compile detection-platform/availability_rule.py detection-platform/availability_source.py detection-platform/availability_monitor.py detection-platform/test_availability_rule.py detection-platform/test_availability_source.py detection-platform/test_availability_monitor.py
```

`pip check` 报告依赖完整。pytest 9.2.0 专项 **54 项通过**，检测端全套 **98 项通过**。测试涵盖连续触发及恢复、零时长与毫秒边界、重复/乱序/陈旧/缺失、抓取或求值间隔过大、平台故障中断两个方向的计时，以及 `0.700000` 和 `0.700001` 的入队区别。

### Prometheus 归档与故障输出

用 Prometheus 3.13.3 读取 `.local/phase2-20261106T071009Z-79c832/prom-data` 的临时副本，仅绑定宿主回环地址，以空 `scrape_configs` 回放已保留的样本。以下命令中 `$url` 是该进程的临时回环地址，两次均退出 0，各查询 16 轮，每轮成功读取六服务。

```powershell
& $testPython detection-platform/availability_monitor.py --prometheus $url --replay-start 2026-11-06T07:11:18Z --rounds 16 --interval-seconds 3 --trigger-seconds 30 --recovery-seconds 30
& $testPython detection-platform/availability_monitor.py --prometheus $url --replay-start 2026-11-06T07:11:18Z --rounds 16 --interval-seconds 3 --trigger-seconds 6 --recovery-seconds 6
```

Product 首末两条 `up=0` 的源时间分别为 UTC 07:11:38.311、07:11:53.311。默认 30 秒阈值下没有事件。6 秒回放阈值下于 07:11:44.311 开启一次，其他五个服务没有事件。最初预期归档末尾足以确认恢复；核对发现最后三轮读到的都是 07:11:56.311 的同一个成功样本。因此这一段实际只进入 `RECOVERING`，完整恢复由受控时间 pytest 验证。

另将 `--rounds 1` 指向已绑定且未监听的临时回环端口。CLI 退出 1，输出一条 `COLLECTOR_QUERY_FAILED / TRANSPORT_ERROR`，服务行和服务事件均为 0。外层断言检查退出 0。

时长默认值为触发与恢复各 30 秒、样本年龄上限 45 秒、相邻有效观测间隔上限 20 秒。规则状态保留在进程内，重启后重新计时，告警持久化属于 3.4。本次验证覆盖 Python、真实历史抓取数据和平台连接失败；未运行 Maven、Vue、全栈 Compose 或新的六服务故障注入。

下一小任务是 3.3，先把各服务的 120 秒指标窗和日志窗对齐到同一实际求值时刻，保留底层样本时间与缺失原因。

## 2026-11-29 Phase 3.3 连续观测与标签

新增检测端 `feature_source.py`、`feature_window.py`、`feature_capture.py`、`feature_batch.py` 和三个 `test_feature_*.py`。采集按固定 15 秒网格执行，从实际 recording rule 样本得到 `t`，以此读取底层抓取和 `(t−120s,t]` 日志证据。离线按服务重算原值、有效值、填补来源、缺项原因和可用性状态；正常准入另检查完整区间的标签、成熟度和成功业务证据。业务 HTTP、业务状态机、Prometheus 规则和 SQLite schema 均沿用原契约。

新增 `scripts/capture-feature-batch.py`、`scripts/label-scrape-outage.py`、[六服务交付包](../experiments/samples/phase33-20261129t110429z/manifest.json)和[逐负载及逐服务验收](validation/continuous-features-2026-11-29.md)。更新 ARCHITECTURE、DATA_MODEL、DETECTION_DESIGN、OBSERVABILITY 和 ROADMAP。

### 本机执行命令

使用锁定的 CPython 3.13.13 环境。在仓库根目录用已缓存镜像和私有环境文件启动独立项目，六个业务容器、MySQL、Prometheus、Jaeger 共九个。五个业务宿主端口为 38081–38085，Prometheus 为 39090；`OBS_LOG_ROOT` 设为该批次的 `logs` 目录。以下是本轮具体路径。重采时使用新的项目、目录和 runId，回放已有交付包只需执行最后一条命令。

```powershell
$py = '.local/phase32-env-1795948911932/venv/Scripts/python.exe'
$run = 'phase33-20261129t110429z'
$batch = ".local/$run"
$envFile = '.local/observability-compose/config.env'
docker compose -p $run -f compose.yaml -f compose.log-files.yaml --env-file $envFile config --quiet
docker compose -p $run -f compose.yaml -f compose.log-files.yaml --env-file $envFile up --no-build --pull never -d
# 日志采集、负载驱动和连续观测分别运行在独立进程中。
python detection-platform/log_collector.py --log-dir "$batch/logs" --db "$batch/observed.sqlite" --follow --interval 2
python scripts/capture-feature-batch.py --env-file $envFile --run-dir $batch --first-port 38081 --phase-seconds 180
& $py detection-platform/feature_capture.py --run-id $run --prometheus http://127.0.0.1:39090 --log-db "$batch/observed.sqlite" --output "$batch/frames.jsonl" --start 2026-11-29T11:06:48Z --rounds 48
# 三段正常负载完成后，在本次独立项目执行一次有界 Product 暂停。
python scripts/label-scrape-outage.py --run-dir $batch --pause-product
& $py detection-platform/feature_batch.py pack --frames "$batch/frames.jsonl" --labels "$batch/labels.json" --outage "$batch/outage.json" --output "experiments/samples/$run" --fill previous
& $py detection-platform/feature_batch.py replay "experiments/samples/$run"
```

Compose 配置校验、启动、负载驱动、48 轮采集、故障实验、封包和回放均退出 0。采集前四个网格点为原时刻补读，此后 44 轮在线读取。48 次查询得到 47 个不同的连续求值时刻，同一时刻重复一次，全批无平台查询失败。115/282 个服务窗有完整四维特征，90 个通过正常准入。Payment 四维有效窗为 0/47。Product 故障经成功业务读与连续抓取确证恢复，本次三个失败抓取的跨度比默认触发时长少 1 毫秒。全部比较及有效窗定义见验收分项。

### 自动验证与范围

| 命令 | 结果 |
|---|---|
| `& $py -m pytest -q detection-platform/test_feature_source.py detection-platform/test_feature_window.py detection-platform/test_feature_batch.py` | exit 0，27 项通过。含时刻不齐、单服务缺项、窗口两端、低流量、两种展示填补、状态机隔离、标签成熟、故障归因、重复回放及归档损坏。 |
| `& $py -m pytest -q detection-platform` | exit 0，125 项通过。 |
| `& $py -m py_compile detection-platform/feature_source.py detection-platform/feature_window.py detection-platform/feature_capture.py detection-platform/feature_batch.py scripts/capture-feature-batch.py scripts/label-scrape-outage.py` | exit 0。 |

本批正常段由日志独立核对 1,980 次 HTTP 200。未重跑 Maven、Vue 或训练模型。已执行 `docker compose -p $run -f compose.yaml -f compose.log-files.yaml --env-file $envFile stop` 并核对九容器均已退出；日志采集器已停止，专用数据卷和原始证据保留。下一小任务是 3.4，先用该批次回放验证可用性告警的 SQLite 状态与事件原子写入、失败重试和重启去重。

## 2026-11-29 Phase 3.4 规则到持久告警

扩展 `detection-platform/availability_rule.py` 的持续触发/恢复判定，新增 `window_rules.py`、`alert_store.py`、`rule_stream.py`、`rule_replay.py` 和对应的四个测试文件。采用规则设计文档的 v1 初始参数。两条 HTTP 规则在开启和恢复时都要求有效请求量估计 ≥ 50。可用性、CPU 和堆分别依据自己的源观测。规则只读取有效值，复用 3.3 的窗口、指标单位和缺失标记。控制台在事件与服务窗进度一起提交后输出 ID 和转换。

持久化合同为独立 SQLite v1 的 `alerts` 与 `rule_states`。原始证据文件和查询时刻可从事件两端回查。六服务业务 API、MySQL Schema 和日志 SQLite v2 继续沿用既有合同。已同步 ARCHITECTURE、API_CONTRACT、DATA_MODEL、DETECTION_DESIGN、OBSERVABILITY、ROADMAP 与检测端 README。[规则门槛](DETECTION_DESIGN.md#phase-34-五条服务规则) · [表与约束](DATA_MODEL.md#规则告警结果库)

### 实际验证

从仓库根目录使用 CPython 3.13.13 执行。以下变量对应本轮运行目录。

```powershell
$py = '.local/phase32-env-1795948911932/venv/Scripts/python.exe'
$run = 'phase34-startup-20261129t114313z'
$base = ".local/$run"
$batch = "experiments/samples/$run"
& $py -m pytest -q detection-platform/test_window_rules.py detection-platform/test_alert_store.py detection-platform/test_rule_replay.py detection-platform/test_rule_stream.py
& $py -m pytest -q detection-platform
& $py -m py_compile detection-platform/availability_rule.py detection-platform/window_rules.py detection-platform/alert_store.py detection-platform/rule_replay.py detection-platform/rule_stream.py
& $py detection-platform/rule_replay.py experiments/samples/phase33-20261129t110429z --db "$base/phase33-replay.sqlite"
& $py detection-platform/rule_stream.py "$base/capture.jsonl" --db "$base/live.sqlite"
& $py detection-platform/rule_replay.py $batch --db "$base/alerts.sqlite"
```

| 验证 | 实际结果 |
|---|---|
| 定向 / 检测端全量 pytest | 42 项通过（11.87 秒）/ 167 项通过（17.61 秒），均 exit 0。py_compile exit 0。 |
| 3.3 原始负载批次 | 282 个服务窗，0 条告警，exit 0。Product 三次失败抓取只跨 29.999 秒。 |
| 新启动批次的原始 JSONL | 114 个服务窗，1 次开启、1 次恢复，均为 Product 的 ID 1，exit 0。 |
| 新启动批次的归档与 SQLite 失败重试 | 专用结果库安装 `BEFORE UPDATE OF recovered_at` 的 `RAISE(ABORT)` 测试触发器。首次进程输出一次开启，关闭写入失败，exit 1，库中 ID 1 仍为 RECOVERING，结束时间为 NULL。移除触发器后新进程回放同批，0 次开启、1 次恢复，更新原 ID，exit 0。第三个进程完整回放，0 次开启、0 次恢复，exit 0。最终 `PRAGMA integrity_check` 返回 `ok`。 |
| 受控回放与提交故障 | 162 个服务窗覆盖五条规则各开启、恢复一次。测试在开启与关闭事务提交时分别制造延迟外键失败，核对五个规则检查点和事件均回滚，再次处理同窗成功。另覆盖并发写入、跨批重复抓取、低流量、采集中断及损坏批次。 |

### 真实批次与证据

在独立本地 Compose 项目 `phase34-startup-20261129t114313z` 中，使用 3.3 已缓存的镜像、独立卷和回环端口，先启动 Prometheus、Jaeger、MySQL 和五个业务容器，再启动 Product。Docker 记录 Product 于 UTC 11:45:43.768816667 启动，启动后目录 API 返回 200。按 15 秒网格用 `feature_capture.py` 读取，三个连续采集段分别从 11:44:20、11:47:20、11:48:05 UTC 开始，轮数为 12、3、5。最后五轮按原查询时刻从 Prometheus 保留数据补读。日志来源不完整时仍保留质量记录。全部 20 轮的证据按原顺序合并，使用 3.3 的 `package` 与 `replay` 重建并校验样本，保留 19 个记录时刻、1 次重复及 2 次记录缺窗。启动批次没有正常负载标签，用于验证规则进度与告警。采集结束后已停止并核对该项目 9 个容器均已退出。[清单与摘要](../experiments/samples/phase34-startup-20261129t114313z/manifest.json)

| ID 1，product-service / TARGET_SCRAPE_FAILED | UTC 源观测时刻 | 值与阈值 | 对应归档查询上界 |
|---|---|---|---|
| 首次观测抓取失败 | 11:43:49.294 | up = 0 | 11:44:20 |
| 确认开启 | 11:44:34.293 | 0，触发阈值 0 | 11:45:05 |
| 确认恢复 | 11:48:34.281 | 1，恢复阈值 1 | 11:48:50 |

两个证据引用分别定位 `evidence.jsonl.gz` 中同一 runId 的开启和恢复轮次。缺窗打断了恢复计时，直到后续成功抓取满足完整时长才关闭。四条新增数值规则的完整生命周期由受控批次验证；本轮未测它们在真实故障下的检出率，也未重新运行 Maven 或 Vue 测试。控制台输出可能因提交后进程立即退出而丢失，已提交记录可从结果库查询。下一小任务为 Phase 3.5，用 Product 的一个指标在同一批合格窗口上对照 Median/MAD 与 Z-Score。

## 2026-11-29 Phase 3.5 滑动统计基线

新增 `detection-platform/stat_baseline.py` 与 `stat_replay.py`、对应的 `test_stat_baseline.py` 与 `test_stat_replay.py`。从 `rule_replay.py` 提取已校验批次的公共读取入口到 `feature_batch.py`，按原始查询顺序返回服务窗及失败轮次。统计回放可据同轮来源证据区分既有失败抓取仍留在窗口内和新出现的来源缺失。3.4 规则回放沿用原有结果库合同。

默认按服务对两分钟 P95 使用 30 分钟参考、3 分钟隔离，两个方法共用候选队列、入选的历史点和冻结条件。先评分再排队，原始观测缺失或流量不足时保留空分数及原因，内存状态可从原批次重建。导出格式是逐服务逐窗口的 JSONL。六个 MySQL Schema、检测 SQLite、Prometheus 记录规则、业务 HTTP 和监控 HTTP 均无变更。同步了 DETECTION_DESIGN、OBSERVABILITY、ARCHITECTURE、统计设计实施说明、检测端 README 与 ROADMAP。[数据与验收明细](validation/statistical-baseline-2026-11-29.md)

在仓库根目录使用锁定的 CPython 3.13.13 执行以下命令。`--output` 指向本地新的结果文件。

```powershell
$py = '.local/phase32-env-1795948911932/venv/Scripts/python.exe'
$out = '.local/phase35-replay-evidence-20261129'
$batch = 'experiments/samples/phase35-product-20261129t120429z'
& $py detection-platform/stat_replay.py experiments/samples/phase33-20261129t110429z --service product-service --output "$out/fault-recovery.jsonl"
& $py detection-platform/stat_replay.py experiments/samples/phase33-20261129t110429z --output "$out/fault-recovery-all.jsonl"
& $py detection-platform/stat_replay.py experiments/samples/phase34-startup-20261129t114313z --output "$out/startup.jsonl"
& $py detection-platform/stat_replay.py $batch --service product-service --output "$out/product.jsonl"
& $py detection-platform/stat_replay.py $batch --output "$out/six-services.jsonl"
& $py detection-platform/stat_replay.py $batch --service product-service --profile short --output "$out/product-short.jsonl"
& $py detection-platform/feature_batch.py replay $batch
& $py -m pytest -q detection-platform/test_stat_baseline.py detection-platform/test_stat_replay.py
& $py -m pytest -q detection-platform
& $py -m py_compile detection-platform/stat_replay.py detection-platform/stat_baseline.py detection-platform/feature_batch.py detection-platform/rule_replay.py
```

| 验证 | 实际结果 |
|---|---|
| 统计专项 / 检测端全量 pytest | 31 项通过（5.98 秒）/ 198 项通过（26.20 秒）。两个命令与 `py_compile` 均 exit 0。专项覆盖同窗配对、先评分再准入、冷启动、零尺度、输入缺失、长故障冻结、过期和恢复。 |
| 新正常负载批次 | `feature_capture.py` 按 15 秒捕获 141 + 16 轮，两个查询起点分别为 UTC 12:05:44.859932、12:40:59.859932。每秒 2→4→2 次读取 Product 实际返回 3,600 + 1,200 + 480 个 HTTP 200。离线重建通过，无重复记录或采集缺轮。采集结束后确认专用 Compose 项目 9 个容器均已退出。[归档与校验和](../experiments/samples/phase35-product-20261129t120429z/manifest.json) |
| 正常负载切换 | 先跑 Product 的 157 个窗口，再跑六个服务的 942 个窗口，Product 输出逐行一致。独立重建 30 个已就绪窗口的历史集合、MAD 与样本标准差，分数与回放一致，均为 0。另以 5 分钟参考做敏感性对照，110 个窗口可评分，MAD 最高 0.403171，Z 最高 0。 |
| 故障恢复与启动 | 3.3 历史批次回放 282 个服务窗，Product 有 3 次抓取失败，恢复后 7 个窗仍缺覆盖。短批次按默认参数独立预热，保留原因和空分数。3.4 启动批次回放 114 个服务窗。各回放命令均 exit 0。 |

本轮只向 Product 发送目录流量，其他五服务的真实结果用于验证缺失与无流量判断，尚缺各服务正常负载下的数值校准。实际故障批次短于预热时长，长故障冻结和过期的验证来自受控 pytest。业务服务及前端代码无改动，本轮未跑 Maven 或 Vue 测试。下一小任务是为 Phase 3.6 核对 Product 四维特征的正常覆盖，列出按独立时段切分且剔除跨界窗口的训练与校准清单。

## 2026-11-29 Phase 3.6 Product 单服务离线 Isolation Forest

核对三个历史归档，Product 原有 155 个正常候选窗。3.5 分配给拟合，3.4 启动批次整批排除，3.3 整批保留作独立测试。在本地专用 Compose 项目补采两段各 8 分钟的 2→4 请求/秒商品目录正常流量，用于校准和发布验证。负载前冻结角色和档位，实测 2,880 次 HTTP 200，日志逐段对账一致。标签在负载结束 180 秒后审核。该项目的采集器与九个容器已停止。[新归档](../experiments/samples/phase36-product-20261129t1258z/manifest.json)

新增 `detection-platform/product_if_data.py`、`product_if_model.py`、`product_if_train.py`、相应 pytest 及 `requirements-if.txt`。原始证据先按冻结清单分配，候选向量只从段内完整支持区间重建。归档质量和规则状态按整批持续回放，防止角色交界丢失恢复状态。正常拟合点至少间隔 120 秒，独立校准映射随模型保存。更新检测端 README、DETECTION_DESIGN、ISOLATION_FOREST_DESIGN、ROADMAP 及实跑验收记录。[切分清单](../experiments/product-if-split.json) · [样本覆盖、分数与工件校验和](validation/product-if-2026-11-29.md)

在仓库根目录创建独立 CPython 3.13.13 环境并安装锁定的训练与测试依赖后，执行以下命令。

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
& $py -m pip check
& $py detection-platform/feature_batch.py replay experiments/samples/phase36-product-20261129t1258z
& $py detection-platform/product_if_train.py --plan experiments/product-if-split.json --samples experiments/samples --output .local/phase36-product-if
& $py -m pytest -q detection-platform/test_product_if_data.py detection-platform/test_product_if_model.py detection-platform/test_product_if_train.py
& $py -m pytest -q detection-platform
& $py -m py_compile detection-platform/product_if_data.py detection-platform/product_if_model.py detection-platform/product_if_train.py
```

上述命令均以 exit 0 结束。依赖检查通过，归档重放得到 65 个不同求值时刻，查询与记录无缺口。专项 pytest 33 项通过（8.84 秒），检测端全量 231 项通过（23.39 秒）。受控样本验证 `score_samples` 越低越异常、校准分数越高越异常，真实归档验证入集向量与原始观测逐项相等。发布验证和独立测试共 39 个正常窗重载前后的两种分数完全一致。在另一临时目录独立重训，逐窗报告和模型 SHA-256 一致。

本地模型、元数据、切分副本和报告在 `.local/phase36-product-if/`。拟合、校准和发布验证仅有 17、3、3 个不重叠块，5xx 比例在拟合数据中恒为 0，工件用于离线实验。业务 HTTP、MySQL、检测 SQLite 和 Prometheus 指标契约均无改动。本轮未运行 Maven、Vue 或故障检出率评测。下一小任务是延长 Product 多负载正常采集，先补足 256 个不重叠的合格拟合块。

## 2026-11-29 Phase 3.7 Product 拟合块补采与日更门控

在独立 Compose 项目启动每秒 1、2、4 次 Product 目录读取，每档 20 分钟。冻结 3.6 的切分清单及留出集。源证据、运行日志和额外训练归档保存在忽略目录。新增 `detection-platform/product_fit_update.py` 与对应 pytest，扩展 `product_if_data.py` 与其测试，更新检测端 README。带更新时点的计划按完整支持区间筛最近 24 小时的成熟窗，再按角色和负载统计不重叠块。补采命令逐项报告缺口，拟合不足 256 块时保留审计，达到拟合要求后生成离线候选。[实测记录](validation/product-fit-update-2026-11-29.md)

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
& $py -m pytest -q detection-platform/test_product_fit_update.py detection-platform/test_product_if_data.py detection-platform/test_product_if_model.py detection-platform/test_product_if_train.py
& $py -m pytest -q detection-platform
& $py -m py_compile detection-platform/product_fit_update.py detection-platform/product_if_data.py
```

前三项验证均 exit 0。专项 50 项通过（13.21 秒），检测端全量 248 项通过（28.42 秒），语法编译通过。业务 API、Prometheus 规则、业务数据库及检测 SQLite schema 沿用原契约。本轮未执行 Maven、Vue 或新故障注入。

用户要求记录进度并停止。北京时间 22:48:26 先保存 `user-stop-snapshot.json`，22:49:17 核实负载、采集器、后台监督、重训等待进程及专用九容器均已停止。完整三档各运行 20 分钟，1,200 / 2,400 / 4,800 个 HTTP 200 均与日志对账。重新封存并回放成熟段，241 个求值时刻通过校验，仅核对模式返回 `BLOCKED`。新收 29 个不重叠块，拟合累计 46，缺 210；校准与发布验证分别缺 97。未完成的第四段未入集，保留原始帧、SQLite 和卷。本轮未训练新模型。[逐档覆盖与停止记录](validation/product-fit-update-2026-11-29.md)

## 2026-12-03 Phase 3.7 Product 多负载补采

重新计算上次停机时的五批归档。以 12 月 3 日的更新时点计，拟合、校准、发布验证各有 0 个有效块，独立历史测试仍有 16 窗。新建独立项目，先固定校准和发布验证的六个负载段，再以单独批次采集拟合数据。留出批次 97 个求值时刻通过回放，3,360 次 HTTP 200 与业务日志对账一致。新增小型留出归档、当日切分清单和验收文档。长拟合源证据存于忽略目录 `.local/phase37-product-20261203t0744z/`。[实测负载和门控](validation/product-fit-update-2026-12-03.md)

仓库根目录的 `.local/phase36-if-env/Scripts/python.exe` 运行 `-m pip check` 无依赖冲突；`-m pytest -q detection-platform/test_product_fit_update.py detection-platform/test_product_if_data.py detection-platform/test_product_if_train.py detection-platform/test_product_if_model.py` 通过 50 项（41.68 秒），`-m pytest -q detection-platform` 通过 248 项（38.18 秒），均 exit 0。此次数据采集与离线训练沿用现有业务和遥测契约，未运行 Maven、Vue 或故障注入实验。

按用户要求于北京时间 22:12:10 保存进度，22:12:43 确认专用 9 个容器和采集、监督、重训进程均已停止。归档前 17 个完整阶段的 1,361 帧和 45,597 次已对账成功请求，保留半途停止的第 18 段原始数据。拟合 169/256，校准 5/100，发布验证 5/100，冻结测试 16 窗、2 块。校验归档和切分摘要后，在临时目录运行 `replay_update(..., check_only=True)` 重现停机计数，另以次日 14:13 UTC 执行 `run_update(..., check_only=True)` 得到 0/0/0/2 块。未生成候选模型。[断点、各档实测覆盖和恢复方法](validation/product-fit-update-2026-12-03.md#12-月-3-日暂停断点)

本机断点旁增加 `continue_capture.py` 和 `refresh_holdouts.py`。前者支持显式恢复、停止和只读查询，后者用于恢复时补采过期的独立留出时段。用锁定的 Python 执行 `-B .local/phase37-product-20261203t0744z/resume-checkpoint/continue_capture.py --status` 成功读回 169 块。离线核查了第一个续采档位为 4 请求/秒和 24 小时后的留出刷新判断。本次保持实验停止。[完整恢复命令](validation/product-fit-update-2026-12-03.md#在原工作区恢复)

## 2026-12-04 Phase 3.7 Product 恢复补采

北京时间 12:51 以实际 UTC 重算昨日断点，拟合 169/256，校准与发布验证各 5/100，历史测试 16 窗、2 块。原项目的两个端口被本机其他进程占用。两次启动尝试均在开始采集前结束。为断点恢复入口增加备用 Compose 项目配置，在回环低端口启动相同的六个业务服务，复核原 MySQL 卷只有一个运行中的使用者。会话的校准、发布验证、拟合和历史测试分别保留原角色；留出时段预先分配。[启动与门控实测](validation/product-fit-update-2026-12-04.md)

锁定 Python 执行 `-B -m pytest -p no:cacheprovider -q detection-platform/test_product_if_model.py`，13 项通过（4.69 秒）；执行 `-B -m pytest -p no:cacheprovider -q detection-platform/test_product_if_data.py detection-platform/test_product_fit_update.py detection-platform/test_product_if_train.py`，37 项通过（18.14 秒）。均 exit 0，覆盖分数方向、重载一致性、角色隔离、抽样步长和 24 小时门控。业务 API、业务数据库结构和指标契约沿用现有版本。

新留出集按角色隔离，6 段共 3,360 次成功请求。拟合从 4 请求/秒开始，26 个完整阶段共 73,200 次 HTTP 200。北京时间 22:11:15 的实际截止窗选出 259 个非重叠拟合块（稳态 234，切换 25），全部来自本日。校准、发布验证分别入选 40/39 个窗口，各 5 块；冻结测试保留 16 窗、2 块。22:11:26 生成离线候选，9 个专属容器及采集进程随后退出。用本次会话的 `verify_candidate_coverage.py <verified-update目录>` 对账、复算和核验逐点重载分数，exit 0。另在临时目录使用 `replay_update` 重训，模型、元数据、切分和报告逐字节一致。[模型、实测分档覆盖与复现命令](validation/product-fit-update-2026-12-04.md#最终拟合与发布缺口)

本轮 5xx 比例始终为 0，未开展故障注入，未运行 Maven 或 Vue 测试。发布数量门槛仍缺 95 个校准块、95 个发布验证块，未上线。下一小任务是补采这两个角色各自独立的正常负载时段，并按新的实际截止时刻复核数量。

## 2026-12-05 Phase 3.7 六服务日更与单日采集准备

用户仅能在 12 月 6 日采集，并确认可连续运行 18–24 小时。本轮并行完成六服务日更、负载驱动、模型注册/评分，主流程集成运行器和真实短采；不沿用到 12 月 6 日已过期的 Product 拟合/留出数据，不降低 256/100/100 块门槛。

修改 `detection-platform/product_if_data.py`、`product_if_model.py`、`product_if_train.py` 和三个对应测试，支持默认 Product 兼容的逐服务参数。新增 `six_service_update.py`、`if_registry.py`、`if_stream.py` 及各自测试，提供独立缺口审计、离线候选、可信版本注册、冻结发布验证影子重算、原子切换与回滚、源质量门控及只预测的连续输出。`feature_capture.py` 增加停止文件，对应新增 `test_feature_capture.py`。低于完整时长的烟测即便偶然满足块数也由用途标签阻止训练发布。

新增 `scripts/capture-six-service-day.py`、`run-six-service-day.py` 及两个对应测试：预先冻结 18 小时四角色/三档负载，六服务同期读取，真实交易建立 Payment 查询实体，提前刷新 JWT，逐分钟检查点和日志对账，监督停止与封包重放。每次新建独立九容器项目与卷，保留数据；Payment 只额外绑定回环端口并继续要求 Order 凭据。

同步 ARCHITECTURE、API_CONTRACT、DATA_MODEL、DETECTION_DESIGN、OBSERVABILITY、ISOLATION_FOREST_DESIGN、ROADMAP、检测端 README；新增 [单日操作说明](SIX_SERVICE_ONE_DAY.md)和[本轮验收](validation/six-service-day-2026-12-05.md)。未提交、推送、合并或重置数据库，工作区原有改动保留。

### 实际命令与结果

```powershell
$py = '.local/phase36-if-env/Scripts/python.exe'
& $py -B -m pip check
& $py -B -m pytest -p no:cacheprovider -q detection-platform scripts/test_capture_six_service_day.py scripts/test_run_six_service_day.py
& $py -B scripts/run-six-service-day.py prepare --run-dir .local/phase37-six-smoke-20261205
& $py -B scripts/run-six-service-day.py run --run-dir .local/phase37-six-smoke-20261205 --phase-scale 0.01
& $py -B detection-platform/feature_batch.py replay .local/phase37-six-smoke-20261205/sealed
& $py -B detection-platform/if_stream.py .local/phase37-six-smoke-20261205/frames.jsonl --registry .local/phase37-six-smoke-20261205/registry --replay
```

以上均 exit 0。依赖完整；最终 **320 项通过，73.15 秒**。实际监督运行于北京时间 18:06:28–18:21:01 完成：真实订单 PAID、支付 SUCCESS；15 片段 6,810 次读取全部 HTTP 200，与六服务完成日志逐段一致。44 轮得到 264 个服务窗，平台故障/查询缺口/记录缺口/重复均 0，每服务 34 个正常候选。按角色隔离后各服务仅 2/1/1/0 块，均 BLOCKED，缺口 254/99/99 且无独立测试窗；另外 smoke-only 强制阻断，未训练或发布模型。无活动版本的 IF 回放输出 rules_only，0 个正式 IF 分数/告警。

已观察九个专属容器全部退出、三个采集/负载子进程全部停止，保留卷和原始证据。短采于停止文件等最终修复前启动，最终代码的优雅停止、源实际年龄检查、JWT 刷新等由 pytest 补证，不宣称本轮已实测 18 小时或跨 JWT 到期。[详细边界与证据](validation/six-service-day-2026-12-05.md)

正式目录 `.local/phase37-six-20261206` 的 `prepare`、`--plan-only`、`status` 均 exit 0：18 小时计划已冻结，状态 prepared/planned=true、started=false，六镜像 ID 与回环端口校验通过。12 月 6 日可直接执行 `run`，无需再次 prepare。[启动命令](SIX_SERVICE_ONE_DAY.md#本机执行)

### 影响、风险与下一任务

业务 HTTP、六套数据库结构、数据库所有权及交易状态机无变更，日志/告警 SQLite schema 不变；新增本地模型文件契约和实验元数据，不新增基础设施。未运行 Maven、Vue 或故障注入，未作准确率/检出率结论。正式发布仍取决于 12 月 6 日的有效数据覆盖、正常验证超阈值比例和模型状态，Phase 3.7 保持未勾选。

下一小任务：12 月 6 日启动已准备的正式采集，封包后核查六服务覆盖和影子准入，再完成真实发布、拒绝与回滚记录。

## 2026-12-05 Phase 3.7 GitHub 与 Codex 云端准备

用户要求配置 GitHub 与 Codex 云端环境以继续 Phase 3.7，并自行创建 `zwz-2021/microservice-starter-6services`。读回确认仓库初始为空、可通过 SSH 访问；用户随后明确确认保持 Public，并授权发布审核后的源码快照。

新增 `scripts/codex-cloud-setup.sh`、`scripts/codex-cloud-check.py`，提供 Linux、精确 CPython/JDK/依赖预检、隔离虚拟环境安装与 Maven JAR 构建，可选安装业务前端依赖。Docker 前置检查要求本地 Unix socket、Compose 和 Linux 容器，并拒绝同时指定 DOCKER_HOST/DOCKER_CONTEXT；预检明确不等于实际采集通过。新增 `docs/CODEX_CLOUD.md` 和 `prompts/phase37-cloud-continue.md`，记录环境安装/发布流程、镜像重建、UID 65532 日志目录权限、首轮短采与正式长采的边界。README 加入口，`.gitattributes` 为 Maven/Bash 脚本固定 LF。

原初始化提交含个人报告和原始 Office 附件，因此首次云端发布采用独立审核快照，不推送原仓库祖先历史。排除个人报告目录、Office/PDF 附件和 UI 截图；保留源码、测试、设计/验收文本、来源提取文本及约 793 KiB 的五组必要回放样本。原始任务书和全部本地数据留在原工作区，不修改原历史；云端不得声称读过未上传的原始 DOCX。未复制 `.env`、私钥、私有配置、数据库、模型或全天采集数据。

### 实际验证

- `D:/Git/bin/bash.exe -n scripts/codex-cloud-setup.sh`：exit 0。提取 `docs/CODEX_CLOUD.md` 中两个 Bash 命令块并分别 `bash -n`：exit 0。
- 对 `scripts/codex-cloud-check.py` 执行 Python AST 解析：exit 0。
- `.local/phase36-if-env/Scripts/python.exe -B -m pytest -q detection-platform scripts/test_capture_six_service_day.py scripts/test_run_six_service_day.py`：**320 passed in 66.53s，exit 0**。
- 本机预检输出 `.local/codex-cloud/local-preflight.json`：exit 1，正确报告 Windows、默认 JDK 25 以及 PATH 缺少 sh，不满足 Linux 云端要求；锁定 Python 依赖和主要科学计算库导入通过。Docker 双选择器冲突的实际检查正确阻断、不访问 daemon，检查程序 exit 0。
- `git ls-remote git@github.com:zwz-2021/microservice-starter-6services.git`：exit 0、无 refs，确认 SSH 可读且初始为空。
- 审核快照共 321 文件、约 3.03 MB；逐文件 SHA-256 校验与私钥/token/JWT 形式扫描未发现阻断项。`git -c core.whitespace=cr-at-eol diff --cached --check`：exit 0。初次普通 diff 检查把原有 CRLF 判作尾随空白；此检查显式识别 CR，不修改或重编码原样本。
- 在 `.local/codex-cloud/publish` 独立 Git 仓库提交并 `git push -u origin main`：exit 0；GitHub branches/main 读回初始源码提交 `197502838dcdb434a0648a36f08cb605635e06b7`。发布副本工作区干净，原工作区仍为初始化提交 `1929c7a`，原有修改全部保留。
- 原工作区只新增名为 `cloud` 的 Git remote，供识别 GitHub 仓库；原 main 不跟踪云端 main，二者历史独立。后续上传应从发布副本或正常 GitHub 克隆工作，禁止强推原工作区来覆盖云端历史。
- 推送后再次查询 Codex 环境，仍仅见未绑定仓库的 Default environment。浏览器访问 Codex 跳转到 ChatGPT 登录入口；已上传源码，但不能将此报告为已创建/发布可复用云端环境。

### 尚未验证与下一任务

本轮准备不改变业务 API、数据库所有权、Schema、交易状态机或 IF 门槛。未运行 Linux 完整安装、云端 Maven/Vue 构建或云端九容器短采；云端环境发布与首次启动仍须在已登录的 Codex 界面完成并实测。18 小时持续运行、存储/导出能力尚未证实。首次模型发布没有 previous，不能据此宣称成功回滚；仍须另一个可审计且有效的旧版本。

下一小任务：使用云端继续提示词，在发布后的环境实测短采并记录条件，再决定正式长采。Phase 3.7 仍未完成。

## 2026-12-05 云端依赖实测与继续执行交接

用户完成 ChatGPT 登录和 GitHub 新仓库授权后，已在 Codex 云端设置选中唯一仓库 `zwz-2021/microservice-starter-6services` 的 main，并启动“设置 microservice-starter-6services”准备会话。环境已命名 `six-services-phase37`、仅本人使用；截至本条记录，尚未发布，不能把已保存状态当作已可选运行。

准备会话读回源码 `9347f52b7b183215d49a897bffec866f846fcfce`。当前已观察到精确 CPython 3.13.13 及锁定 Python 依赖安装成功、320 项 pytest 通过；完整 JDK 21 与六服务 JAR 构建成功。Maven 测试 79 项通过、30 项因未配置 `*_IT_DB_URL` 跳过，0 失败/错误。MySQL、Prometheus、Jaeger、Temurin 固定摘要及六服务镜像已准备。

实测发现 rootless Docker 与默认 umask 077 导致日志目录、公开基础设施配置及构建 JAR/Agent 读取问题。准备会话以独立服务目录 bind、容器用户命名空间内的 UID 65532 所有权，以及限定到公开文件的读取权限修复，不修改业务/模型代码。同步修订 `docs/CODEX_CLOUD.md` 的 Linux 步骤；两个 Bash 文档块均通过 `bash -n`，文档中新示例不冒充全部已逐字执行的命令。后续优先采用准备会话保存的实测 Start skill。

最新短采已观察九个容器启动，真实订单 PAID、支付 SUCCESS，六个 Prometheus 目标 up=1，已完成片段的 HTTP/日志对账一致。整批 648 秒负载、180 秒成熟等待、最终封包重放与停止检查仍在云端进行，**尚不能写为整批通过**。没有运行正式 18 小时采集，没有发布模型，持续运行上限及证据导出仍待确认。

用户要求将剩余工作交给云端。当前客户端的 handoff_thread 明确不支持 cloud handoff，也不能迁移调用中的本聊天；因此延续现有云端准备会话负责后续核验、保存配置及可用范围内的发布。保留原本地聊天与历史，不重启或重复正在运行的采集。云端会话地址：`https://chatgpt.com/local/6b141859-9ad0-83e9-8b5f-da3b9dc4a036`（URL 的 local 字段是该网页路由，实际准备运行在云端 VM）。最终环境发布状态需以该会话和环境列表读回为准。

## 2026-12-05 云端六服务短采最终验收（环境发布待确认）

同一云端准备会话已完成源码 `9347f52b7b183215d49a897bffec866f846fcfce` 的实测验收。CPython 3.13.13、锁定 Python 依赖和完整 JDK 21 已准备；检测端及采集器 pytest **320 项通过**，Maven **79 项通过、30 项 MySQL 集成测试跳过、0 失败/错误**。跳过项仍不计为真实 MySQL 集成测试通过。实际安装和启动命令已保存到环境的 Install script / Start skill；测试、短采和重放的仓库复现入口见 [云端说明](CODEX_CLOUD.md)，该实例的具体路径、变量和执行记录以准备会话为准。

本轮 `--phase-scale 0.01` 短采的 15 个片段合计 **6,810 次 HTTP 200**，六服务逐片段请求数与业务日志匹配。真实建档订单为 `PAID`、支付为 `SUCCESS`；负载结束后的 **180 秒标签成熟等待已完成**，封包重放得到 **264 个服务窗**。六服务日更结果均为 `BLOCKED`，包含 `SMOKE_ONLY_CAPTURE`；无活动模型的评分结果全部为 `rules_only`。短采用途和数量门槛正常阻止发布，不能作为正式训练或模型发布完成的证据。

最终核实本次 **9 个容器、3 个采集/负载相关进程均已停止**，2 个持久卷及约 **8.1 MiB** 原始证据保留在当前云端实例。Install script 与 Start skill 已保存；已在界面确认“仅限我自己”并点击“应用于当前聊天”和“保存以供后续聊天使用”。`six-services-phase37` 显示“正在发布…”，**发布成功状态等待读回确认**，不把保存配置等同于可复用环境已发布。云端会话已接收继续查询发布结果的交接，并实际调用环境状态工具；用户可关闭本地应用后从该云端会话继续。此次仅记录已完成的云端验收；业务 API、Schema、数据库所有权、交易状态机和 IF 准入门槛没有改动。

尚未验证正式 18 小时采集、跨实例证据恢复与导出、正式模型发布及成功回滚。Phase 3.7 继续保持未完成。下一小任务是在新云端实例重新执行预检，核实持久化/导出和 18 小时以上持续运行条件；不启动正式采集。
