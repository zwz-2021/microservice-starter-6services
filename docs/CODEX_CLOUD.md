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

```bash
set -euo pipefail
PY=.local/codex-cloud-venv/bin/python
ENV_FILE=.local/observability-compose/config.env
PREFIX=phase37-cloud
"$PY" -B scripts/codex-cloud-check.py --require-docker
"$PY" -B infrastructure/provision.py
docker compose -p "$PREFIX" --env-file "$ENV_FILE" config --quiet
docker compose -p "$PREFIX" --env-file "$ENV_FILE" build
docker compose -p "$PREFIX" --env-file "$ENV_FILE" pull mysql prometheus jaeger

# 每次都用全新目录。首次 prepare 将当前镜像 ID 固定到本批次。
RUN=".local/phase37-cloud-smoke-$(date -u +%Y%m%d-%H%M%S)"
"$PY" -B scripts/run-six-service-day.py prepare --run-dir "$RUN" --image-prefix "$PREFIX"

# 仅修改本次新建的六个空日志目录，供镜像 UID 65532 写入。
# 当前用户保留读/遍历能力；父批次目录仍归当前用户。
for svc in user-service product-service inventory-service cart-service order-service payment-service; do
  sudo chown 65532:65532 "$RUN/logs/$svc"
  sudo chmod 755 "$RUN/logs/$svc"
done

"$PY" -B scripts/capture-six-service-day.py --run-dir "$RUN" --phase-scale 0.01 --plan-only
"$PY" -B -u scripts/run-six-service-day.py run --run-dir "$RUN" --phase-scale 0.01
"$PY" -B detection-platform/feature_batch.py replay "$RUN/sealed"
"$PY" -B detection-platform/if_stream.py "$RUN/frames.jsonl" --registry "$RUN/registry" --replay
"$PY" -B scripts/run-six-service-day.py status --run-dir "$RUN"
```

若当前用户为 root，可省略 `sudo`；若没有权限，应修复本次目录的所有权/ACL 后再运行，不能开放所有目录为全员可写。镜像构建默认生成 `<PREFIX>-<service>:latest`；若实际 Compose 使用不同命名，先 `docker image inspect` 核对，再明确指定 `--image-prefix`，不能假定 Windows 的历史镜像前缀存在。

短采计划和运行必须使用相同 `--phase-scale 0.01`。正式计划使用新目录和默认比例 1，不复用短采目录。结束后保留原始文件和项目卷，使用运行器的 `stop` 停止；禁止 `down -v`、`volume prune` 或清空 `.local/`。

## 正式长采前的条件

- 在目标 VM 实测九个容器、六服务真实建档交易、HTTP/日志对账和封包。检查实际 CPU/内存、磁盘余量和短采增长速率，为 18 小时数据量预留空间；不能仅凭环境状态为 ready 就认为够用。
- 明确本账号/环境连续运行 18 小时以上的可用性、任务中断行为，以及 `.local/<run>/` 和 Docker 卷的保存/导出方式。官方所述保存状态不等于持续运行保证。未确认前只进行代码验证和短采。
- 正式计划是 fit 9.5h、calibration 4h、release_validation 4h、test 0.5h，另加启动和最后 180 秒成熟时间。每服务仍需 256/100/100 个独立 120 秒块；用实际截止时间审核最近 24 小时，不靠压缩时间补足。
- 首次 promote 后 `previous` 为空，立即 rollback 的 `NO_PREVIOUS_MODEL` 只能证明拒绝。真实成功回滚需要另一个可审计、仍有效的已发布旧版本；提前规划下一次合格日更，不能复制同一版本伪造历史。

新云端任务使用 [Phase 3.7 继续提示词](../prompts/phase37-cloud-continue.md)。首个小任务是实测短采并记录云端运行条件；通过后再安排正式长采。
