---
name: shengxing-atomic-split
description: 声行项目有并行会话未提交改动或 HEAD 持续前进时，安全提交自己的改动而不混入、不回退他人工作。用户要求原子提交、目标文件被其他会话改动、担心混合提交或提交期间出现新 commit 时使用。不要用于干净文件的普通提交。
---

# 声行原子拆分提交

工作区有大量父对话/并行会话未提交的改动时，直接 `git commit` 会把别人的改动一起提交进去。本流程把"我的改动"从混杂的工作区里原子地拆出来单独提交，最后工作区恢复成"别人的改动 + 我的改动"（相对 HEAD 只剩别人的改动）。

## 先判断要不要用

| 情况 | 用不用本流程 |
|---|---|
| 目标文件 `git status` 是干净的（未被并行改动） | 不用，直接 `git add <file>; git commit` |
| 目标文件是 `M`（被父对话/并行会话改动中），我也要改它 | **用**下面的备份/checkout 流程 |
| 并行会话正在连续 commit，操作期间 HEAD 可能移动 | **用 CAS 流程**（见「HEAD 移动场景」与 [references/cas-plumbing.md](references/cas-plumbing.md)），不要用备份/checkout 流程 |
| 只新增全新文件（未跟踪，别人没碰） | 不用，直接 add 新文件提交 |
| 我改的文件和别人改的文件完全不重叠 | 不用，直接 `git commit -- <my files>` 限定路径即可 |

关键判断：`git status --short -- <file>` 为准，不要凭记忆。

## 核心流程（单 shell 进程内完成，顺序不能乱）

> **前提：HEAD 稳定。** 本流程假设从记录 `H0 = git rev-parse HEAD` 到 commit 的窗口内 HEAD 不移动。若并行会话正在连续提交，直接改用后面的 CAS 流程。把基于旧 H0 的 T 提交到新 HEAD 之上，可能回退别人刚提交的同文件改动。

设目标文件为 `<F>`，我的改动用一个 Python 脚本应用（带 assert 校验锚点）。开始时记录 `H0`，第 7 步提交前重新 `git rev-parse HEAD` 核对；不一致就**停止提交**，转 CAS 流程或等用户确认。

### 1. 备份别人的当前版本到 TEMP

```powershell
$tmp = $env:TEMP
Copy-Item '<F>' (Join-Path $tmp '<name>.user.bak') -Force
```

### 2. 恢复干净基线

```powershell
git checkout HEAD -- <F>
```

此时工作区的 `<F>` = 基线（HEAD 版本），不含任何人的未提交改动。

### 3. 确认基线锚点

**必须**用 `git show HEAD:<F>` 看基线文本，脚本里的锚点字符串必须来自基线版本，不能来自工作区（工作区是别人改过的，锚点对不上会 assert 失败）。

### 4. 在基线上应用我的改动

跑 Python 脚本（模板见下）。脚本内部：
- read 时 `s.replace('\r\n','\n')` 归一化行尾（`core.autocrlf=true`，工作区文件是 CRLF）
- 锚点匹配用 assert 校验存在且唯一
- write 时字节级检测原文件是否 CRLF，恢复原行尾（`open(p,'wb')` 或 `newline=''` 写）

### 5. 验证基线 + 我的改动

- 前端：`npm.cmd run build`（先 `$env:PATH="D:\libretv\node;"+$env:PATH`）
- 主进程 `.cjs`：`node --check <file>`（vite build 不检查主进程文件，必须单独验）
- 后端 `.py`：`.venv\Scripts\python.exe -m py_compile <file>`
- 先测**纯基线** build 记录失败点，再测基线+我的改动，对比确认失败非我引入

### 6. 暂存并确认纯净

```powershell
git add <F>
git diff --cached --stat                          # 只应含我的文件
git diff --cached -- <F> | Select-String '标记'    # 确认无别人的改动标记（如父对话加的 import）
```

### 7. 立刻提交（此时工作区是我的干净版）

先核对 HEAD 仍是开始时记录的 `$H0`：

```powershell
if ((git rev-parse HEAD) -ne $H0) { throw "HEAD moved; abort and use CAS flow" }
git commit -m "<msg>" -- <F>
```

若 HEAD 已移动，**不要提交**：T 基于旧 H0，`git commit -- <F>` 会把别人刚提交到新 HEAD 的同文件改动回退掉。暂存 diff 里出现别人的功能标记（如 `stopPhrases`）就是这个信号，立即 `git reset -q -- <F>` 中止，工作区先别恢复，转 CAS 流程。

语法：`git commit -m "msg" -- <path>` ✓；`git commit -- <path> -m "msg"` ✗。
直接用 `-m` 传 message，不要写文件再 `-F`（PowerShell `Set-Content -Encoding UTF8` 会写 BOM，message 开头出现乱码）。

### 8. 提交之后才恢复别人的备份

```powershell
Copy-Item (Join-Path $tmp '<name>.user.bak') '<F>' -Force
```

### 9. 在别人的版本上重跑脚本应用我的改动

同一个脚本再跑一次。此时 `<F>` = 别人改动 + 我的改动。脚本锚点如果是别人没碰的区域，仍能匹配；如果别人改了锚点行，assert 会失败 → 停下来针对别人的版本调整锚点，不要硬来。

### 10. 验证别人改动 + 我的改动

同第 5 步，build 必须通过。

### 11. 最终确认

```powershell
git diff -- <F>   # 相对 HEAD 应只剩别人的改动，我的已进 commit
```

我的改动痕迹（如新增的 import、删除的函数）不应出现在未提交 diff 里；若出现说明第 9 步脚本没正确叠加，回去查。

## HEAD 移动场景：CAS 零接触流程

并行会话正在连续 commit（几分钟内 HEAD 前进多次）时，备份/checkout/恢复会与对方的编辑器保存竞争，且基于旧 H0 的 T 可能回退新提交。此时用 git plumbing，**完全不修改工作区文件**：

1. `H0 = git rev-parse HEAD`，所有基线读取固定用 `H0:<path>`，不要用会移动的 `HEAD:<path>`。
2. 在内存中对 `H0` 版本应用我的替换，断言锚点唯一；新文件从磁盘读取。
3. 建临时 index：`GIT_INDEX_FILE=<temp>/index`，`git read-tree H0`；对每个目标文件 `git hash-object -w` 后 `git update-index --add --cacheinfo <mode>,<blob>,<path>`。
4. 校验 `git diff --cached --name-only H0` 恰好是目标文件，且 diff 中无别人的功能标记。
5. `tree=$(git write-tree)`；`new=$(git commit-tree $tree -p H0 -F <msgfile>)`。
6. **比较交换更新分支**：`git update-ref refs/heads/<branch> $new $H0`。若期间 HEAD 移动，CAS 失败，分支不动，只留下悬空 commit 对象。
7. 成功后 `git reset -q HEAD -- <paths>` 只刷新这几个路径的真实索引（不 `--hard`、不碰工作区、不动其他暂存）。
8. 验证 `git show --stat $new` 与 `git status -- <paths>`；工作区里别人的在途改动原样保留。

优点：无备份恢复窗口、不覆盖并发保存、不会把别人的未提交改动带入。完整可运行脚本（多文件替换、锚点断言、暂存区保护、用户标记闸口、CAS）见 [references/cas-plumbing.md](references/cas-plumbing.md)。

注意：若目标路径在**真实索引**里已被别人 `git add`，脚本应中止（不要打乱其暂存区）；若别人改的正是我的锚点，断言会失败，需人工合并或等待。

## Python 编辑脚本模板

放工作区外（如 `D:\timeplay\_edit.py`），用完即删。锚点和替换内容每次改。

```python
# -*- coding: utf-8 -*-
import os, sys

PATH = r"D:\timeplay\TimePlay\<relpath>"
ANCHOR = "<基线里唯一存在的字符串>"
NEW = "<替换后的文本>"

with open(PATH, 'r', encoding='utf-8') as f:
    raw = f.read()
has_crlf = '\r\n' in raw
s = raw.replace('\r\n', '\n')

cnt = s.count(ANCHOR)
assert cnt == 1, f"anchor count={cnt}, expected 1: {ANCHOR!r}"
s = s.replace(ANCHOR, NEW, 1)

out = s.replace('\n', '\r\n') if has_crlf else s
with open(PATH, 'w', encoding='utf-8', newline='') as f:
    f.write(out)
print("OK", os.path.basename(PATH))
```

多文件或多行块删除时，扩展脚本：按行号范围定位（`lines.split('\n')`），assert 范围内函数/标记数量符合预期，再 `del lines[start:end+1]`。行尾处理同上。

## 硬约束（踩过的坑，违反就会出问题）

- **顺序不能反**：必须先 commit 我的干净版，再恢复别人的备份，再在别人版上重跑脚本。先恢复再 commit 会把别人的改动 add 进我的 commit。
- **H0 过期必须停**：`T` 只对生成它的 H0 有效。HEAD 移动后，旧 T 不能直接提交（会回退别人的新提交），也不要用旧备份覆盖当前工作区。转 CAS 流程，或基于新 H0 重新生成 T。
- **HEAD 频繁移动时别用备份/恢复**：恢复旧备份会覆盖对方在备份之后的编辑器保存。用 CAS 零接触流程。
- **锚点必须来自基线**：改前用 `git show HEAD:<file>` 确认基线文本，工作区是别人改过的，锚点会对不上。
- **CRLF**：`core.autocrlf=true`，checkout 出的工作区文件是 CRLF。脚本 read 归一化 `\r\n`→`\n`，write 时检测并恢复。
- **限定提交路径**：`git commit -m "..." -- <path>` 只提交指定文件。即使暂存区有别人 staged 的内容，也不会被带进来。
- **commit message 别写文件**：直接 `-m` 传，PowerShell 写 UTF8 文件带 BOM 会污染 message 首字符。
- **PowerShell 嵌套子表达式别太复杂**：`$((Select-String ... | Measure-Object).Count)` 会触发 `ParserError: IncompleteDollarSubexpressionReference`，拆成简单步骤：`$c = (Select-String ... | Measure-Object).Count; Write-Output $c`。
- **build 失败归因**：纯基线 build 可能本来就失败（是别人的未提交改动修复了它）。先测纯基线记录失败点，再测基线+我，失败点一致才说明非我引入。
- **主进程 .cjs 必须单独 `node --check`**：vite build 不检查 `main.cjs`/`preload.cjs`，改了不验会留运行时 `ReferenceError`。

## 边界

- 目标文件干净、或只改全新文件 → 跳过本流程，直接提交
- 别人正在改的区域正好是我要改的锚点 → 停下来，等别人提交或与用户确认，不要硬改
- 别人在我操作期间连续 commit → 用 CAS 流程；CAS 也失败（锚点变了）就保留 commit 对象/补丁并报告，不要强推或 reset 别人的提交
- 本流程只解决"提交不混入"，不解决"我的改动和别人的改动语义冲突"——叠加后 build 通过不代表逻辑没问题，必要时人工 review
- CAS 提交基于 H0 的树，**不含**工作区里别人的未提交改动；提交后若别人的在途改动与我的重构相邻，`git status`/diff 仍会显示他们的改动，这是正常的
- 临时脚本和 TEMP 备份用完清理，不要留在工作区或提交进 git
