# phase4_workflow — 工作流录制回放

## 依赖链

```
Phase 1 control_tree.py (pywinauto click_control)
       ↓
Phase 4 replayer.py (调用 click_control 重放)
       ↓
Phase 4 storage.py (独立 SQLite workflows.db)
       ↓
Phase 4 recorder.py (内存缓冲 + 写库)
       ↓
routes/workflow.py (HTTP)
       ↓
main.py (include_router)
```

## 关键设计决策

### 1. 独立 SQLite 文件（workflows.db）

不和 calendar.db 合并。原因：
- calendar.db 被日程/Agent 频繁读写，工作流是低频批量操作
- 万一工作流库坏了，不影响主业务
- 跨机器拷贝工作流只需要 workflows.db

路径：`calendar_backend/workflow/workflows.db`（和模块放一起）

### 2. 手动录制模式 vs 自动 hook

选手动模式（显式 start → 执行 → stop）：
- 零侵入生产代码
- 用户能精确控制录制范围
- 5 分钟 / 100 步双上限防误录

### 3. 内存缓冲 + stop 时写库

录制期间步骤存在 `_recording["steps"]` 列表（内存）。stop 时批量 insert。
这样录制过程几乎零开销（每次只 append dict），不会因为频繁写 DB 丢帧。

### 4. click_control 双重路径定位

Phase 1 实现：先查 automation_id，再回退 name_contains。
录下来的 params 包含这两个字段，回放时和录制时逻辑一致。

### 5. 回放 graceful fail

单步失败不中断整个工作流，继续跑并记录在 results 里。只有 stop_on_error=True 才停。

### 6. 安全审计复用 parse_command 黑名单

replayer._safe_click() 先过一遍 `cmd/powershell/taskkill/shutdown/reg/net user/del /s/format` 关键词检查。
因为录下来的 params 可能被篡改（虽然是本地 DB，但防人之心不可无）。

## 模块结构

| 文件 | 职责 | 行数 |
|---|---|---|
| `workflow/__init__.py` | 空包 | 0 |
| `workflow/storage.py` | SQLite CRUD + WAL + 线程锁 | ~190 |
| `workflow/recorder.py` | 全局录制状态机 + 内存缓冲 | ~130 |
| `workflow/replayer.py` | 线程池回放 + speed + 安全审计 | ~80 |
| `routes/workflow.py` | 9 个 HTTP 路由 + Pydantic 模型 | ~170 |

## 常见问题

| 问题 | 原因 | 解法 |
|---|---|---|
| record-click 返回 `execution.ok=false` | 录制时的控件在回放时可能不存在 | 设计行为；graceful fail |
| workflow DB 表不存在 | 模块 import 没走 init_db | storage.py 底部有 try: init_db()，如果还不行手动调 `init_db()` |
| 录制超时自动停了 | 超过 5 分钟 / 100 步 | 重新 start |
| 回放 find too many controls | automation_id 冲突 | Phase 1 click_control 会选第一个，正常 |
| Export/Import 的 json 字段名冲突 | Pydantic BaseModel 有 .json() | 用 `Field(alias="json")` + `data_json` 变量名 |

## 数据库 schema

```sql
workflows (
  id INTEGER PK AUTOINCREMENT,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  created_at TEXT DEFAULT datetime('now','localtime'),
  updated_at TEXT,
  step_count INTEGER,
  duration_ms INTEGER
)

workflow_steps (
  id INTEGER PK,
  workflow_id INTEGER FK CASCADE,
  step_index INTEGER,
  action TEXT,                  -- 只有 click_control
  params TEXT NOT NULL,         -- JSON: {name_contains, control_id, ...}
  delay_ms INTEGER,             -- 距上一步的间隔（回放用）
  window_title TEXT DEFAULT ''  -- 录制时的前台窗口
)
```
