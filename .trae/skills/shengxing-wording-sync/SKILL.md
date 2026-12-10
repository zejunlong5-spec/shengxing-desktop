---
name: shengxing-wording-sync
description: 同步声行对外口径（作品介绍页/配置/README/历史文档），验证构建后只暂存本次改动提交推送到 Gitee。用户要求修改/同步/统一作品介绍、README、项目名、团队成员、联系方式或给文档改名时使用。不用于一般功能代码改动，也不用于 Electron 完整重打包（那用 shengxing-build-verify）。
---

# 声行口径同步与提交

把一次对外口径改动安全地落到所有相关表面、验证通过、并干净地推送到 Gitee。项目根目录：`D:\timeplay\TimePlay`，远程 `origin` = Gitee `git@gitee.com:jun-longze/richenganpai.git`，主分支 `master`。

## 受影响的表面（每次都要检查，不能只改一两处）

1. `frontend/src/config/project.js` —— 中央配置：`name` / `shortName` / `slogan` / `team` / `advisors` / `contact`。作品介绍页 hero、页脚、参赛信息都从这里读，**改这里即全局生效**，优先改它。
2. `frontend/src/components/ProjectIntro.vue` —— 应用内作品介绍页（评委演示直接看到）。检查 hero/slogan、02 架构层、03 亮点、05 价值、06 演示路线。
3. `README.md` —— 仓库首页（Gitee 上别人第一眼看到）。检查标题、作品信息表、主要功能、技术架构表。
4. 根目录历史文档（`Day1~Day4 设计思路文档.md`、`声行_Day3实现文档.md`、`声行工具改进方案.md`、`项目解说文稿.md`、`压力测试清单_可执行.md`、`实现文档_本地优先架构改造.md`、`扩展方向.md`）、`桌面启动器.ps1`、`calendar_backend/.env.example` 的注释/标题/UI 文案。

## 步骤

### 1. 定位所有出现位置，区分「作品名」与「代码标识」

全项目 grep 目标旧词（ripgrep 自动忽略 node_modules / dist / .venv）：

```
Grep pattern=<旧词> path=D:\timeplay\TimePlay
```

- **作品名 / UI 文案 / 文档标题 / 代码示例里的字符串** → 替换。
- **代码标识符一律不动**：`voice-calendar`（npm 包名）、`voice_calendar`（Python 模块/变量）、`voice-calendar-frontend`（package.json name）、`.venv`、`dist`、`声行.exe` 等路径与构建产物。改这些会破坏构建或运行。
- 判断不准时，读该行上下文确认；宁可漏改一处文档，也不要改坏代码。

### 2. 文档里的代码示例要和真实代码对齐

历史文档常含 `FastAPI(title="...")`、`logger.info("...")`、UI 文案等代码块。改之前先 grep 真实源文件确认现状（例如 `calendar_backend/main.py` 的 title / 启动日志），让文档示例与实际代码一致，不要凭空写。

### 3. 文件名带旧词 → 用 `git mv` 改名（保留历史）

若某个文档**文件名本身**含旧词：
- 先 grep 全项目确认没有其他文件引用这个旧文件名（避免断链）。
- 内容改完后，在项目根执行 `git mv "旧名.md" "新名.md"`。
- PowerShell 下中文/带空格的文件名必须用双引号包裹。

### 4. 编辑

- 对每个文件用 Edit。全文统一替换时用 `replace_all=true`，但前提是第 1 步已确认该词在该文件里全是作品名用法。
- 文件名含末尾空格（如 `声行_Day3实现文档 .md`）时，改名顺手清掉。

### 5. 验证

- 前端配置/页面改了：在 `D:\timeplay\TimePlay\frontend` 跑 `npm.cmd run build`，确认 `✓ built` 通过（chunk 体积警告是既有的，忽略）。
- 纯文档 / `.ps1` / `.env.example` 文本改动：不需要 build，但要 grep 确认旧词已全项目清零。
- 只有动了 `electron/main.cjs` 或后端 `.py` 才需要完整重打包 exe——那种情况改用 `shengxing-build-verify` skill，不在本流程内。

### 6. 只暂存本次文件，绝不夹带遗留改动

工作区经常有**之前会话遗留的未提交改动**（如 `calendar_backend/agent/agent.py`、`db.py`、`routes/voice.py`、`frontend/src/pet/main.js`、训练数据等）和未跟踪文件。这些不属于本次任务，**禁止 `git add -A` / `git add .`**。

```powershell
# 显式列出本次改动的文件
git add "文件1" "文件2" ...
# 核对暂存清单，确认只含本次文件；遗留改动应仍在未暂存区
git --no-pager diff --cached --name-status
git --no-pager status --short
```

确认无误后提交并推送：

```powershell
git --no-pager commit -m "docs: <本次改动的清晰中文描述>"
git --no-pager push origin master
```

### 7. 回报

告诉用户：commit 短哈希、改了哪些文件、推送结果（`旧hash..新hash master -> master`）。并明确说明工作区里是否还有**未包含在本次提交**的遗留改动，让用户决定是否后续单独处理。

## 禁止

- 只口头说「会同步」却不实际改文件，或不验证就宣称完成。
- 改代码标识符（`voice-calendar` 等）导致构建/运行损坏。
- 用 `git add -A` 把遗留的进行中改动一起提交。
- 未确认无引用就给文档改名，造成断链。
- 擅自扩展用户未要求的内容（乱加按钮/板块/截图）。
