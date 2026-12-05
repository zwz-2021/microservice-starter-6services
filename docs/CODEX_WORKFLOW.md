# Codex 独立开发工作流

## 三种文件解决三种问题
- `AGENTS.md`：每次任务均需遵守的短规则（长期保持简洁）。
- `docs/`：项目事实、API、架构、状态和验收（按任务相关性查阅，不要求每次全文阅读）。
- `.agents/skills/`：可重复工作程序，例如变更验证和故障实验；不是“Java 编程百科”。

## 提示词六段式
1. Context：分支、现有实现、使用的相关 docs 路径；
2. Goal：本次唯一交付目标；
3. Scope：可以修改/禁止修改的目录；
4. Contracts：输入输出、API/Schema、权限与部署约束；
5. Acceptance：可实际运行的验收命令和成功标准；
6. Output：变更文件、测试结果、风险、下一步。

不必重复所有历史背景；开新会话时从 `docs/TASK_LOG.md` 定位最新状态，并附当前要做的一项具体任务。不要要求每次读取所有 docs。

## 推荐日常循环
1. `git status` 检查工作区清洁，更新 main 并创建 task branch。
2. 开新 Codex 会话：先让其确认影响面/小计划，然后写代码。
3. 审核 diff：是否越界、是否改变既有 API、是否混入秘密、是否用 mock 假装集成。
4. 运行最小相关测试，再做集成测试；必要时使用 `$verify-change`。
5. 通过人工验收，更新 docs/ROADMAP 和 TASK_LOG。
6. 运行 `codex review --base main` 或 CLI 内 `/review`；修复问题后合并 main。
7. 合并后再次运行关键端到端检查。

## 分支策略（一个人，短分支）
- `main` 稳定。
- `docs/project-foundation` -> `feat/user-auth` -> `feat/product-catalog` -> `feat/inventory-reservation` -> `feat/cart` -> `feat/order` -> `feat/payment` -> `feat/observability` -> `feat/detection` -> `feat/correlation` -> `feat/ui` -> `feat/evaluation`。
- 以上是推荐的依赖方向，实际可进一步切小；单个分支一项可独立验收的功能。
- 实现阶段不要同时并行大改 `compose.yaml`、API 入口与数据库迁移。

## 两工作区并行示例（Git Bash / WSL）
```bash
# 在仓库根目录，确保 main 干净
 git switch main
 git worktree add ../msad-detector -b feat/detection main
 git worktree add ../msad-ui -b feat/ui main
# 分别在两个 worktree 启动 codex；前提：API_CONTRACT 已冻结。
```
两个工作区同属一个仓库，不能在两个 worktree 同时检出同一分支。不同工作区如共用 Docker/数据库，仍要隔离容器项目名、端口和数据库卷。

## 合并前审查
- `git diff main...HEAD --stat`
- `git diff main...HEAD`
- `codex review --base main`
- 真实验收：构建、测试、Compose（可用时）。
- 由用户决定是否 `git switch main && git merge --no-ff <feature>`；Codex 不自动推送/合并。

## 新会话交接格式
“当前分支 X；Phase Y 已通过门槛 Z；最新证据在 docs/TASK_LOG.md。请只做任务 A，可改路径 B/C，禁止修改 D；以测试 E/F 为完成条件。结束后更新 TASK_LOG。”

## 六服务分支注意事项
前四服务完成后才能开始跨服务 Order/Payment 纵切片，注意前一阶段先冻结必要 API；只在互不依赖的任务之间使用多 Worktree 并行。`prompts/01b-inventory-cart.md` 专门负责两项新增业务服务。
