# CAS 零接触提交参考

适用于并行会话持续修改工作区、甚至连续 commit 的场景。脚本只构建 `H0 + 我的替换` 的提交树，不 checkout、不备份覆盖、不 `git add` 用户的其他文件。

## 准备 job.json

建议用 Python 生成 JSON（避免手写多行字符串和转义错误）。`old` 必须在 **H0 版本**中唯一出现；可先 `git show H0:<path>` 核对。

```python
import json

old = """function decodePct(text) {
  if (typeof text !== 'string') return text
}
"""
new = "import { decodePct } from '@/utils/text'\n"

job = {
    "message": "refactor: ...",
    # 命中暂存 diff 的 +/- 行就中止，防止把别人的功能混进来
    "forbidden": ["stopPhrases", "greetSummon"],
    "files": [
        {
            "path": "frontend/src/example.js",
            "replacements": [
                {"old": old, "new": new, "count": 1},
                # 同一文件可给多组；后一组在前一组替换后的文本上匹配
                {"old": "foo()", "new": "bar()", "count": 2}
            ]
        },
        {
            # H0 中不存在的新文件，直接读磁盘；不能与 replacements 同用
            "path": "frontend/src/utils/text.js",
            "from_disk": True
        }
    ]
}
with open(r"C:\Users\Loen\AppData\Local\Temp\cas_job.json", "w", encoding="utf-8") as f:
    json.dump(job, f, ensure_ascii=False, indent=2)
```

运行（用后端 venv 的 Python 即可，脚本只用标准库）：

```powershell
& 'D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\python.exe' `
  'D:\timeplay\TimePlay\.trae\skills\shengxing-atomic-split\scripts\cas_commit.py' `
  --repo 'D:\timeplay\TimePlay' `
  --job (Join-Path $env:TEMP 'cas_job.json')
```

## 脚本执行顺序与退出码

| 退出码 | 含义 |
|---|---|
| 0 | commit 成功；工作区已同步或明确跳过/警告 |
| 3 | 目标路径已在真实索引中被别人暂存 → 中止，不打乱其暂存区 |
| 4 | 锚点匹配次数不符（H0 已变或文本抄错）→ 中止，未写任何东西 |
| 5 | 临时索引文件列表与 job 不符 |
| 6 | 暂存 diff 命中 `forbidden` 标记 → 中止 |
| 7 | 生成 commit 后、update-ref 前 HEAD 已移动 → 分支未更新 |
| 8 | `update-ref` CAS 失败（分支已移动）→ 分支未更新 |

脚本会打印 `new_commit`。若返回 7/8，该 commit 是悬空对象，可用 `git show <sha>` 查看；HEAD 稳定后修正锚点重跑即可，不要强推或 reset。

## 提交后的工作区同步

commit 成功后，脚本对每个现有文件做三方合并：

- base = H0 原文
- ours = 提交前磁盘上的工作区内容（含他人在途改动）
- theirs = H0 + 我的替换

因此他人未提交的修改会保留，我的改动会叠加进工作区；若工作区已经包含同样改动，合并结果不变，不写盘。

以下情况**不写盘**并打印 `WARN`，commit 本身仍然有效：

- commit 窗口内文件再次被修改（哈希 CAS 失败）；
- 与他人在途改动发生文本冲突；
- 工作区文件被删除。

此时不要强行覆盖。先 `git show <new_commit> -- <path>` 看我的改动，再人工应用/合并。

## 验证清单

```powershell
git show --stat <new_commit>          # 恰好 job 中的文件
git show <new_commit> -- <path>       # 只含我的改动
git status --short -- <paths>         # 他人在途改动应仍在（若有）
git diff --check                      # 可选：检查冲突标记/空白
```

前端仍需按项目规范跑 `npm.cmd run build`；主进程 `.cjs` 单独 `node --check`；后端跑 `py_compile` / pytest。构建验证应在**提交前**基于「H0 + 我的替换」的临时工作树做，或提交后在当前工作区做并区分他人半成品导致的失败。

## 注意

- `forbidden` 是字符串闸口，不是语义证明；仍要人工扫一遍 `git diff`。
- 所有基线读取固定为 `H0:<path>`，不要改成 `HEAD:<path>`。
- 不要在脚本外提前 `git add` 目标文件；脚本检测到已暂存会退出。
- 脚本只刷新目标路径的真实索引（`git reset -q HEAD -- <paths>`），不使用 `--hard`，不删除未跟踪文件。
- `core.autocrlf=true` 时内部统一 LF 比较；回写工作区沿用原文件的 CRLF/BOM。
