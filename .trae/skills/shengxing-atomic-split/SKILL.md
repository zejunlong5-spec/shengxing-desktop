---
name: shengxing-atomic-split
description: 声行项目工作区存在父对话或并行会话未提交改动时，安全提交自己的改动而不混入他人改动。用户要求提交且目标文件同时被其他会话改动、或担心混合提交时使用。不要用于干净文件的普通提交，也不要用于未被并行改动的文件。
---

# 声行原子拆分提交

工作区有大量父对话/并行会话未提交的改动时，直接 `git commit` 会把别人的改动一起提交进去。本流程把"我的改动"从混杂的工作区里原子地拆出来单独提交，最后工作区恢复成"别人的改动 + 我的改动"（相对 HEAD 只剩别人的改动）。

## 先判断要不要用

| 情况 | 用不用本流程 |
|---|---|
| 目标文件 `git status` 是干净的（未被并行改动） | 不用，直接 `git add <file>; git commit` |
| 目标文件是 `M`（被父对话/并行会话改动中），我也要改它 | **用** |
| 只新增全新文件（未跟踪，别人没碰） | 不用，直接 add 新文件提交 |
| 我改的文件和别人改的文件完全不重叠 | 不用，直接 `git commit -- <my files>` 限定路径即可 |

关键判断：`git status --short -- <file>` 为准，不要凭记忆。

## 核心流程（单 shell 进程内完成，顺序不能乱）

设目标文件为 `<F>`，我的改动用一个 Python 脚本应用（带 assert 校验锚点）。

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

```powershell
git commit -m "<msg>" -- <F>
```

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
- 本流程只解决"提交不混入"，不解决"我的改动和别人的改动语义冲突"——叠加后 build 通过不代表逻辑没问题，必要时人工 review
- 临时脚本和 TEMP 备份用完清理，不要留在工作区或提交进 git
