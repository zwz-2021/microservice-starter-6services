# 六服务日志增量采集验收

2026-11-29 在 Windows 本机验收了检测端的两种输入。历史请求回放检查轮转与进程重启；独立 Compose 项目检查六个运行中的 JVM 到本地 SQLite 的文件采集路径。

## 原生六服务归档回放

输入取自 [11 月 6 日六 JVM 可观测性验收](observability-2026-11-06.md) 的六份原始 `*-baseline.log`。本次从中选择有换行符的 `http_request` 记录，将原始字节写入临时目录。六个服务共 219 条请求，含业务和 Actuator 探针。HTTP 状态分别为 207 条 200、6 条 201、6 条 503。

[回放脚本](../../scripts/smoke-log-collector.py) 在独立子进程中运行采集 CLI。每个检查点通过只读 SQLite 连接比对预期与实际的 `(service, request_id)` 多重集，既检查遗漏、重复，也能发现条数相同但具体请求不同。源文件保留在被 Git 忽略的目录。临时日志、检查点和事件库随回放结束清理。

从仓库根目录复核本机归档：

```powershell
python scripts/smoke-log-collector.py --source .local/phase2-20261106T071009Z-79c832
```

其他机器可按 11 月 6 日验收文档的原生观测命令生成新的六 JVM 日志目录，再把该目录传给 `--source`。回放按各源文件实际事件校验，新的请求量及时间可能不同。

Python 3.13.13，命令退出 0。每次采集的实际持久化结果如下。

| 文件操作与进程状态 | 事件总数 |
| --- | ---: |
| `--follow` 首次读取，每服务有 2 条完整行及第 3 条半行 | 12 |
| 同进程轮询，补全第 3 条、写入第 4 条半行 | 18 |
| 强制终止该采集器；离线补全第 4 条并追加第 5 条，旧文件改名 `.1`，建立新活动文件并写入第 6–8 条；独立进程重启 | 48 |
| 第二次离线追加第 9 条，将当前文件压缩为 Spring 日期/序号 `.gz`，重建活动文件写入后续完整行；独立进程重启 | 219 |
| 所有文件保持不变，再启动新采集进程 | 219 |

各服务最终计数为 User 47、Product 34、Inventory 37、Cart 46、Order 30、Payment 25。强制终止发生在 SQLite 已可观察到完整行后，归档在补读前保留。此次没有在六个业务进程内制造新的 503。

## 六个 Compose 容器实采

[Compose 文件日志覆盖配置](../../compose.log-files.yaml) 将每个业务容器的应用日志写入独立绑定目录，文件使用原有 Spring JSON 格式。验收项目名为 `phase2-log-read-20261129`，已确认同名项目不存在，设置独立日志目录、新 MySQL 卷、Prometheus 卷和宿主端口。镜像沿用 11 月 6 日保留的六服务镜像。Python 在宿主机直接读绑定目录，无须访问 Docker 守护程序。Linux 主机需预先创建六个日志子目录并允许容器用户 UID 65532 写入。

在仓库根目录执行的 Compose 和采集命令如下。凭据通过既有私有 env 文件交给 Compose；`config --quiet` 只检查配置。

```powershell
$env:OBS_LOG_ROOT='./.local/log-collector-compose-20261129/logs'
$env:USER_HOST_PORT='28081'
$env:PRODUCT_HOST_PORT='28082'
$env:INVENTORY_HOST_PORT='28083'
$env:CART_HOST_PORT='28084'
$env:ORDER_HOST_PORT='28085'
$env:PROMETHEUS_HOST_PORT='29090'
$env:JAEGER_UI_HOST_PORT='26687'
$dcArgs=@('compose','-p','phase2-log-read-20261129','-f','compose.yaml','-f','compose.log-files.yaml','--env-file','.local/observability-compose/config.env')
docker @dcArgs config --quiet
foreach ($svc in @('user','product','inventory','cart','order','payment')) {
    New-Item -ItemType Directory -Force -Path (Join-Path $env:OBS_LOG_ROOT ($svc+'-service')) | Out-Null
    docker tag ('phase2-obs-smoke-'+$svc+'-service:latest') ('phase2-log-read-20261129-'+$svc+'-service:latest')
}
docker @dcArgs up --no-build --pull never -d
python detection-platform/log_collector.py --log-dir .local/log-collector-compose-20261129/logs --db .local/log-collector-compose-20261129/observed.sqlite
docker @dcArgs stop
python detection-platform/log_collector.py --log-dir .local/log-collector-compose-20261129/logs --db .local/log-collector-compose-20261129/observed.sqlite
python detection-platform/log_collector.py --log-dir .local/log-collector-compose-20261129/logs --db .local/log-collector-compose-20261129/observed.sqlite
```

上列命令全部退出 0。九个容器启动，Prometheus 查询 `up{job="business"}` 的六个目标均为 1。原生 HTTP 客户端通过五个映射端口读到健康状态 UP，再读取 `GET /api/products` 得到 200。Payment 保持容器内可达，其 Prometheus 抓取请求出现在宿主日志文件内。

运行中首轮新增 166 条。停止此次项目的九个容器后，第二轮补读 26 条。第三轮新增 0 条。三轮均无拒绝、缺失或采集错误。对照六个文件的完整 JSON 行，SQLite 中每个服务的后台日志数及请求标识多重集全部匹配。

| 服务 | SQLite 事件数 | 其中请求数 |
| --- | ---: | ---: |
| User | 32 | 3 |
| Product | 33 | 4 |
| Inventory | 32 | 3 |
| Cart | 32 | 3 |
| Order | 32 | 3 |
| Payment | 31 | 2 |
| **合计** | **192** | **18** |

报表中的 Product 请求含一次 `GET /api/products` 200。原始日志和 SQLite 文件保存在被 Git 忽略的 `.local/log-collector-compose-20261129/`，两份专用卷保留。启动全新环境时可按[观测栈说明](../../infrastructure/README.md)构建镜像并使用上述覆盖配置。

## 运行中的 Logback 自动轮转

再次使用上述专用测试项目，只启动 Product 和它依赖的测试 MySQL。为这一轮创建全新的源目录和事件库，临时给 Product JVM 设置 8 KB 的轮转大小、7 天历史、4 MB 总上限，并关闭这一轮的 OTel SDK。临时覆盖内容如下。

```yaml
services:
  product-service:
    environment:
      JAVA_TOOL_OPTIONS: '-Dlogging.logback.rollingpolicy.max-file-size=8KB -Dlogging.logback.rollingpolicy.max-history=7 -Dlogging.logback.rollingpolicy.total-size-cap=4MB'
      OTEL_SDK_DISABLED: "true"
```

以下命令对应本机实际验收。驱动脚本和临时覆盖保存在忽略目录，首次实跑时脚本创建独立读取进程，在停止时只处理本轮启动的 Product、MySQL 和采集器。

```powershell
$env:OBS_LOG_ROOT='./.local/log-collector-compose-20261129/roll/logs'
$env:PRODUCT_HOST_PORT='28082'
$dcArgs=@('compose','-p','phase2-log-read-20261129','-f','compose.yaml','-f','compose.log-files.yaml','-f','.local/log-collector-compose-20261129/roll/roll.yaml','--env-file','.local/observability-compose/config.env')
docker @dcArgs config --quiet
docker @dcArgs up --no-build --pull never -d product-service
python .local/log-collector-compose-20261129/roll/run.py
```

运行命令全部退出 0。驱动以 `python detection-platform/log_collector.py --log-dir .local/log-collector-compose-20261129/roll/logs --db .local/log-collector-compose-20261129/roll/events.sqlite --follow --interval 0.05` 启动采集器。确认健康后，最多发送 120 次只读 `GET /api/products`，每次请求完成后等待 65 毫秒；达到 30 次且已观测到两份 gzip 归档即停止发送。实际 33 次商品请求全部返回 200，另有 1 次健康查询。驱动没有手工移动或压缩任何日志。

Logback 自动生成 `product-service.log.2026-11-29.0.gz` 与 `.1.gz`，两份归档分别包含 28、26 条完整记录，活动文件保留 5 条。采集器在 79 轮中有 37 轮新增事件，采集错误 0 次。验证程序读完两个 gzip 流和活动文件，SQLite 中的 34 个请求及 25 条后台日志与源文件一致，共 59 条；缺失 0 条，额外 0 条。停止本次容器与采集器后，用同一检查点运行两次单次采集，均新增 0 条。两份归档、活动文件、轮询摘要和数据库保留在本机忽略目录 `.local/log-collector-compose-20261129/roll/`。

收尾时另以只读方式复核两个数据库。将保留的普通及 gzip 文件逐行按投影规则解析，用全部 11 个事件字段组成多重集，与 SQLite 中相应列比较。六服务实采的 192 条与 Product 自动轮转的 59 条均完全匹配。
