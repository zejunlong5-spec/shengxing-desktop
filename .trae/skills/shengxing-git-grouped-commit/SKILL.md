---
name: shengxing-git-grouped-commit
description: 把声行仓库的未提交改动按功能域分组、验证、逐组提交并推送，识别另一路并发写入的半成品。用户要求分类/分批提交、处理多个未提交改动、提交并推送或核对远端时使用。不用于单个明确文件的普通提交，也不替代代码审查或打包验证。
---

# 声行 Git 分组提交

把一堆混杂改动整理成可回滚的主题提交，并在多路会话同时写仓库时避免把半成品、调试产物或别人的进行中工作提交进去。

## 先确认交付边界

一次问清，之后不要反复追问；用户在同一任务里已经回答过就直接沿用：

1. 只提交还是 commit + push。
2. 范围：仅本轮改动 / 全部已跟踪修改 / 包含未跟踪文件。
3. 目标分支：本仓库通常是 `master -> origin/master`；upstream 错配时显式推送到同名分支，绝不裸推到其他分支。

用户说「继续处理其他未提交改动」时，默认指处理所有**已完成且稳定**的改动，不是把仍在写入的 WIP 全部打包。

## 第 1 步：生成变更地图

运行只读脚本（输出为 ASCII，避免 PS5 读取无 BOM 中文脚本乱码）：

```powershell
& "D:\timeplay\TimePlay\.trae\skills\shengxing-git-grouped-commit\scripts\change-map.ps1" -Repo "D:\timeplay\TimePlay"
# 需要直连 Gitee 核对远端时加 -Remote
```

再补充阅读实际 diff，不能只看文件名：

```powershell
$env:GIT_PAGER = "cat"
git -C "D:\timeplay\TimePlay" -c core.quotepath=false status --porcelain=v1 -uall
git -C "D:\timeplay\TimePlay" diff --stat
git -C "D:\timeplay\TimePlay" diff -- <path>
```

- 中文路径展示一律加 `-c core.quotepath=false`；不要把 git 输出的八进制转义路径（如 `\351\241\279`）直接传给 `Test-Path`，会报「路径中具有非法字符」。
- 检查 `HEAD`、`origin/master`、`git log origin/master..master`，区分「未提交」和「已提交未推送」。
- `git fetch` 在受限沙箱可能失败；`git ls-remote origin master` 往往可用，用它做实时远端核对。

## 第 2 步：识别并发写入与半成品

本仓库可能有另一个 Trae 会话同时改代码、跑训练、提交。以下信号必须重视：

- 同一文件在几分钟内持续变化，或状态清单不断冒出新文件；
- 两次命令之间 `HEAD` 前进、已修改文件突然变干净（说明被另一路提交）；
- `.git/index.lock` 存在、出现 git 进程；
- 训练脚本暂停但 `training/*.log` 仍在更新，可能正在跑评测。

处理规则：

1. 每组提交前重新读取目标文件的 mtime 和 diff；与审查时不一致就重新审查。
2. 只提交已形成闭环且稳定的组。代码最新写入后至少观察 2–5 分钟；训练/评测组还要确认日志停写。
3. 活跃 WIP 不追着提交。可以起后台只读监视（每 20 秒查一次「文件进入 HEAD」或「连续 8 分钟无写入且日志静默」，最长 25 分钟），期间先处理其他稳定组。
4. 超过等待上限仍在写：保留并在最终报告里列出，不要为了「清空 status」而提交。
5. `index.lock` 存在时先查 git 进程，不要直接删锁；等待或报告。
6. 暂存与提交紧凑执行，一次只处理一组；绝不用 `git add -A` / `git add .`，只 `git add -- <明确路径>`，降低把并发新改动卷入的概率。

## 第 3 步：按功能域分组

先输出一张拟提交分组表（提交标题 → 文件 → 依赖/原因），范围存在歧义时让用户确认一次。按「用户可感知功能 / 缺陷域」拆分，而不是按文件类型。

必须同组提交的耦合：

- 新工具/模块 + 所有 import 它的文件；
- IPC 的 main + preload + renderer 调用方；
- 后端路由/schema + 前端 api/store/组件；
- 数据生成脚本 + 对应 yaml + `dataset_info.json` + 必要评测脚本；
- 文档若描述的是同一次代码行为变更，与该代码同组；若文档删除的功能在代码里仍存在，视为未完成，先不提交。

本仓库惯例：

- `calendar_backend/training/_*.py`、`train_v*.yaml` 是**跟踪的源码**，按版本/主题提交。
- `training/*.txt`、`*.log`、`data/*.jsonl` 已被忽略，属于报告/产物，不要强行加入。
- `debug-*.md` 已忽略；本地排查记录不入库，除非用户明确要求。
- `dist/`、`build/`、`.venv/`、`*.db`、crash 日志不提交。
- 密钥文件 `.env` 不提交；`.env.example` 只允许空值占位，提交前扫描 `sk-...`、真实 key/token/密码。

单文件混合两个目的时，优先整体归入主要目的并在提交说明里写明；确实需要拆 hunk 时，不要用交互式 `git add -p`（当前终端不支持），可生成 diff 后用 `git apply --cached` 精确筛选，并在提交前用 `git diff --cached` 复核。

## 第 4 步：提交前验证

按改动类型选择，不必全跑：

| 类型 | 验证 |
| --- | --- |
| Python | `calendar_backend\.venv\Scripts\python.exe -m py_compile <files>`；有隔离单测则运行 |
| Electron CJS / JS | `node --check <file>`；纯函数模块可 `node -e` 或 `node --input-type=module` 做行为断言 |
| JSON / YAML | 用同一 Python 解释器 `json.load` / `yaml.safe_load` |
| PowerShell | `[System.Management.Automation.Language.Parser]::ParseFile(...)`，只解析不执行 |
| 前端 `.vue/.js` | `npm.cmd run build`，以 `✓ built` 和退出码 0 为准 |
| 通用 | `git diff --check`；扫描新增 `console.log`/`debugger`/`breakpoint()` 与密钥 |

前端构建前先用 `Get-CimInstance Win32_Process` 查命令行：若已有 `vite build` 或 `electron-builder` 在跑，等待，不要并发写 `dist`。注意带 `vite.js --host 127.0.0.1 --port 5173` 的是 dev server，不是构建。

不要为了验证而擅自重启应用或重新打包；提交源码不会更新已打包的 `app.asar`。需要预览时改用 `shengxing-dev-restart`，出包用 `shengxing-build-verify`。

## 第 5 步：提交

沿用仓库的中文 Conventional Commits 风格：

```text
feat(桌面端): 一句话说明用户可感知变化
fix(日程简报): 一句话说明修复的问题
refactor(剪贴板): 一句话说明重构
chore(training): 新增 v11 数据与评测配置
docs: 更新快捷键说明
```

正文用 `-` 列「做了什么 + 为什么 + 回滚/兼容注意」，不要贴大段日志。

PowerShell 5 环境要点：

- 不支持 `&&` / `||`；用 `;` 和 `$LASTEXITCODE` 判断。
- 每条命令前把 `D:\libretv\node` 加入 `PATH`，避免 pre-commit / lint-staged 报 `node not found`。
- 用 `npm.cmd`，不要用可能被执行策略拦截的 `npm.ps1`。
- 原生程序写 stderr 时 PS5 会包装成 `ErrorRecord`；不要在 `$ErrorActionPreference='Stop'` 下用 `2>&1` 并「见到 stderr 就判失败」，以真实退出码为准。

流程：

```powershell
$env:GIT_PAGER = "cat"
$env:PATH = "D:\libretv\node;" + $env:PATH
git -C $repo add -- <paths>
git -C $repo diff --cached --stat
git -C $repo commit -m "type(scope): 标题" -m "正文"
```

提交失败要读完整输出：hook 失败就修问题后新建提交；**不要 `--amend`**，除非用户明确要求。不要跳过 hooks。

## 第 6 步：推送与核对

1. 推送前 `git ls-remote origin master` 看远端是否已被别人推进。
2. `git push origin master`；非快进被拒绝时**绝不 force**，先 fetch 并报告分歧，是否 rebase/merge 由用户确认。
3. Gitee 的 `remote: Powered by ...` 经 PowerShell 可能显示为 `NativeCommandError`；只要 `$LASTEXITCODE=0` 且出现 `master -> master` 就是成功。
4. 最后再 `git ls-remote origin master`，确认返回的 SHA 等于 `git rev-parse HEAD`，并确认 `git log origin/master..HEAD` 为空（必要时先更新本地远端引用）。
5. 不能只凭「执行过 push」或终端没有红字就宣称成功。

## 第 7 步：交付报告

用表格列出：提交 SHA、主题、主要文件；列出执行过的验证及结果；单独列出仍未提交的文件与原因（活跃 WIP、文档与代码矛盾、无法判定的未跟踪文件）。说明远端已核对到哪个 SHA。不要把未执行的界面/业务测试说成已通过。

## 快速判断：哪些不要提交

- 正在写入的 `local_router`、v12 数据生成等半成品；
- 与现有代码矛盾的文档删除（例如代码仍绑定右键菜单，文档却删掉右键说明）；
- `_make_v11.py` 同类文件在历史上已跟踪，但刚创建且仍在改时，等稳定；
- 无法确认来源的临时脚本、评估报告、dump、截图、日志；
- 别人刚提交到一半的改动、`index.lock` 未释放时的暂存区。
