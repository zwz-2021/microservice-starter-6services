# Phase 3.7 Codex 云端环境

目标仓库：`zwz-2021/microservice-starter-6services`，用户确认可见性 **Public**，仅发布审核后的源码快照。环境建议名称：`six-services-phase37`，仅本人使用。仓库创建、源码上传、云端测试与环境发布的实际完成状态以本次 TASK_LOG 和界面为准，文件存在本身不代表已部署。

## 运行范围

Phase 3.7 主体代码和受控测试已经实现，仍缺六服务真实长采与逐服务发布/回滚证据。详细标准见 [单日采集说明](SIX_SERVICE_ONE_DAY.md)。初始化只安装依赖、构建 JAR、检查运行条件，不启动长采或发布模型。

云端任务无法直接使用 Windows 工作区的 `.local/`、已有 Docker 镜像、数据库卷和本机运行进程。新环境须从源码重建并生成自己的凭据。所有原始证据、模型、密钥继续放在 ignored `.local/`，不得用 Git 提交它们来同步。

首次发布使用当前工作区的审核快照，保留本地原 Git 历史。云端快照排除个人报告目录、原始 Office/PDF 文档和 UI 截图；最新原始任务书仍保留在本地 `docs/reference/微服务异常检测系统(2).docx`，云端可查阅 `docs/reference/updated-requirements-extracted.txt` 与需求补充文件。不得宣称在云端已读取未上传的原始文件。

## 在 Codex 中保存环境

当前官方流程：**Work in → Cloud → Select environment → Create environment**，选择上述仓库，进入环境准备会话；准备和测试后 Save/Publish。也可从 **Settings → Codex Cloud → Environments** 进入。新任务选择发布后的环境。参见 [官方云端环境说明](https://learn.chatgpt.com/docs/environments/cloud-environments)。

在准备会话中提供以下要求：

```text
为此仓库准备名为 six-services-phase37、仅本人使用的 Linux Codex 云端环境。
遵守 AGENTS.md 和 docs/CODEX_CLOUD.md。安装 JDK 21、精确 CPython 3.13.13、
Bash、OpenSSL，以及可通过本机 Unix socket 使用的 Docker Engine + Compose v2。
用 bash scripts/codex-cloud-setup.sh 安装锁定 Python 依赖和构建六服务 JAR。
如需要业务前端，另安装满足 frontend/package.json 的 Node 版本，运行
bash scripts/codex-cloud-setup.sh --with-frontend。
使用已有官方/包管理器安装途径，无法获得锁定版本时停止并报告，不能改依赖版本。
运行预检与本文的短采准备步骤，核实 Docker、网络和 Linux 日志权限。
不启动18小时正式采集，不提交代码，不复制本机凭据，不发布模型。
把实际通过的安装命令保存为 Install script，把后续就绪检查保存为 Start skill；
如当前界面不提供这些字段，保留已验证的准备会话和仓库脚本即可。
明确报告未测事项，再保存/发布环境。
```

环境只需项目依赖和本地模拟业务，不需要 OpenAI API Key、真实支付密钥或本机 MySQL 密码。网络使用包管理器预设；按实际安装需要允许 Docker Registry 的认证、镜像和下载域名（常见为 `auth.docker.io`、`registry-1.docker.io`、`production.cloudflare.docker.com`）。若某次请求被拒，按实际错误核对目标域名；不要关闭 TLS 校验。Docker 守护进程是否继承代理需要实测。

## 安装及代码检查

```bash
# 在仓库根目录；CODEX_PYTHON 可指向已有的精确 CPython 3.13.13。
CODEX_PYTHON=python3.13 bash scripts/codex-cloud-setup.sh
PY=.local/codex-cloud-venv/bin/python
"$PY" -B scripts/codex-cloud-check.py
"$PY" -B -m pytest -p no:cacheprovider -q detection-platform \
  scripts/test_capture_six_service_day.py scripts/test_run_six_service_day.py
sh mvnw -B -ntp test
```

Python patch 和 IF 包版本会参与模型重载一致性校验，不得随意替换。JAR 构建成功不等于测试通过；未配置 `*_IT_DB_*` 的 Maven 测试会跳过真实 MySQL 测试，需在报告中明确。前端不属于 Phase 3.7 采集必需项，按需 `--with-frontend` 后执行 lint/test/build。

## Linux 镜像及短采准备

下列命令使用现有九容器拓扑，创建新项目和独立卷，不新增基础设施。先通过 Docker 预检；镜像拉取/构建失败时停在该步，不继续 prepare。

本次云端准备使用 **rootless Docker、`umask 077`**。优先执行已保存环境 Start skill 中的实测步骤，再用下列检查核对结果。不要全局修改 umask；仅调整下面明确列出的公开配置、构建产物和本批次日志目录。私钥、私有环境文件及其父目录保持 `provision.py` 设置的权限。

```bash
set -euo pipefail
PY=.local/codex-cloud-venv/bin/python
ENV_FILE=.local/observability-compose/config.env
PREFIX=phase37-cloud
"$PY" -B scripts/codex-cloud-check.py --require-docker
"$PY" -B infrastructure/provision.py

# umask 077 下，明确允许容器读取公开配置和遍历其目录。
chmod 755 infrastructure infrastructure/mysql infrastructure/prometheus infrastructure/jaeger
chmod 755 infrastructure/mysql/init.sh
chmod 644 infrastructure/jaeger/config.yml \
  infrastructure/prometheus/prometheus.yml infrastructure/prometheus/rules.yml \
  infrastructure/prometheus/rules.test.yml
# Docker COPY 保留文件模式；镜像内应用以 UID 65532 读取这些已构建产物。
for svc in user-service product-service inventory-service cart-service order-service payment-service; do
  chmod a+r "$svc/target/$svc-0.1.0-SNAPSHOT.jar"
done
chmod a+r .local/observability-tools/opentelemetry-javaagent-2.33.1.jar

docker compose -p "$PREFIX" --env-file "$ENV_FILE" config --quiet
docker compose -p "$PREFIX" --env-file "$ENV_FILE" build
docker compose -p "$PREFIX" --env-file "$ENV_FILE" pull mysql prometheus jaeger

# 每次都用全新目录。首次 prepare 将当前镜像 ID 固定到本批次。
RUN=".local/phase37-cloud-smoke-$(date -u +%Y%m%d-%H%M%S)"
"$PY" -B scripts/run-six-service-day.py prepare --run-dir "$RUN" --image-prefix "$PREFIX"

# rootless Docker：在其用户命名空间内设置所有权，不能直接宿主 chown 65532。
# 复用刚才构建所用、已缓存且固定 digest 的 Temurin 基础镜像。
BASE_IMAGE=$(awk '$1 == "FROM" {print $2; exit}' infrastructure/business.Dockerfile)
docker image inspect "$BASE_IMAGE" >/dev/null
for svc in user-service product-service inventory-service cart-service order-service payment-service; do
  log_dir=$(cd "$RUN/logs/$svc" && pwd -P)
  # 每个服务目录独立 bind；不要挂载权限为 0700 的 logs 父目录。
  docker run --rm --pull never --network none --user 0:0 --entrypoint sh \
    --mount "type=bind,src=$log_dir,dst=/logs" "$BASE_IMAGE" \
    -ec 'chown 65532:65532 /logs; chmod 755 /logs'
  docker run --rm --pull never --network none --user 65532:65532 --entrypoint sh \
    --mount "type=bind,src=$log_dir,dst=/logs" "$BASE_IMAGE" \
    -ec 'printf "%s\n" uid65532-ok > /logs/.uid65532-probe'
  # 宿主采集器也必须能读；保留这个非日志探针，不触碰业务证据。
  test "$(cat "$log_dir/.uid65532-probe")" = uid65532-ok
done

"$PY" -B scripts/capture-six-service-day.py --run-dir "$RUN" --phase-scale 0.01 --plan-only
"$PY" -B -u scripts/run-six-service-day.py run --run-dir "$RUN" --phase-scale 0.01
"$PY" -B detection-platform/feature_batch.py replay "$RUN/sealed"
"$PY" -B detection-platform/if_stream.py "$RUN/frames.jsonl" --registry "$RUN/registry" --replay
"$PY" -B scripts/run-six-service-day.py status --run-dir "$RUN"
```

只有普通 rootful Docker、且未启用用户命名空间映射时，才可把上述容器内所有权设置替换为针对六个服务目录逐个执行的宿主 `sudo chown 65532:65532` 和 `sudo chmod 755`；仍须验证容器写入与宿主读取。当前 rootless 云端不适用该替代方法。若权限验证失败，停止并按已保存 Start skill 排查，不能广泛递归改权限或开放目录为全员可写。

镜像构建默认生成 `<PREFIX>-<service>:latest`；若实际 Compose 使用不同命名，先 `docker image inspect` 核对，再明确指定 `--image-prefix`，不能假定 Windows 的历史镜像前缀存在。

短采计划和运行必须使用相同 `--phase-scale 0.01`。正式计划使用新目录和默认比例 1，不复用短采目录。结束后保留原始文件和项目卷，使用运行器的 `stop` 停止；禁止 `down -v`、`volume prune` 或清空 `.local/`。

## 正式长采前的条件

- 在目标 VM 实测九个容器、六服务真实建档交易、HTTP/日志对账和封包。检查实际 CPU/内存、磁盘余量和短采增长速率，为 18 小时数据量预留空间；不能仅凭环境状态为 ready 就认为够用。
- 明确本账号/环境连续运行 18 小时以上的可用性、任务中断行为，以及 `.local/<run>/` 和 Docker 卷的保存/导出方式。官方所述保存状态不等于持续运行保证。未确认前只进行代码验证和短采。
- 正式计划是 fit 9.5h、calibration 4h、release_validation 4h、test 0.5h，另加启动和最后 180 秒成熟时间。每服务仍需 256/100/100 个独立 120 秒块；用实际截止时间审核最近 24 小时，不靠压缩时间补足。
- 首次 promote 后 `previous` 为空，立即 rollback 的 `NO_PREVIOUS_MODEL` 只能证明拒绝。真实成功回滚需要另一个可审计、仍有效的已发布旧版本；提前规划下一次合格日更，不能复制同一版本伪造历史。

新云端任务使用 [Phase 3.7 继续提示词](../prompts/phase37-cloud-continue.md)。首个小任务是实测短采并记录云端运行条件；通过后再安排正式长采。
