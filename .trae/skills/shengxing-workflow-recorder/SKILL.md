---
name: shengxing-workflow-recorder
description: 声行工作流录制与回放（Phase 4）。通过手动录制模式捕获 UIAutomation 控件点击序列，存独立 SQLite，支持导出/导入/倍率回放。对标 Opensky workflow recording。当用户说录制工作流、自动化、回放、宏、工作流时触发。
---

# 工作流录制与回放

## 核心架构

```
录制模式（手动）:
  POST /api/workflow/start           → 创建工作流，进入录制状态
  POST /api/workflow/record-click    → 执行点击 + 记录到内存缓冲
  POST /api/workflow/stop             → 停止录制，缓冲写入 DB

回放:
  POST /api/workflow/{id}/play        → 按 delay_ms × speed 重放 click_control

存储:
  calendar_backend/workflow/workflows.db   ← 独立 SQLite，不碰 calendar.db
  两张表: workflows (元信息) + workflow_steps (操作序列)
```

## 为什么用"手动录制模式"而不是 hook click_control

Phase 1 的 `agent.control_tree.click_control()` 是被 `/api/agent/controls/click` 直接调用的。如果在 click_control 里埋钩子：
- ❌ 污染生产代码（每次点击都判断 recording？）
- ❌ 无法控制"从什么时候开始录"

**手动录制模式**（显式 start → 执行若干 record-click → stop）更干净：
- ✅ recorder 状态机独立存在
- ✅ 5 分钟上限 + 100 步上限，防误录
- ✅ 完全不干扰正常 controls/click 调用

## 安全机制

| 机制 | 实现 |
|---|---|
| 独立 SQLite | `workflows.db`，不锁 `calendar.db` |
| 录制上限 | 5 分钟 / 100 步（超限自动 stop） |
| 回放安全审计 | `cmd/powershell/taskkill/shutdown/reg/net user/del /s/format` 黑名单 |
| graceful fail | 回放失败不中断，`stop_on_error=true` 才停 |
| speed 倍率 | 0.1x ~ 10x，回放按 delay_ms/speed 等待 |
| export/import | JSON 格式，可跨机器传递 |

## API 一览

| Method | Path | 说明 |
|---|---|---|
| POST | `/api/workflow/start` | 开始录制（body: {name, description}） |
| POST | `/api/workflow/stop` | 停止录制 |
| GET | `/api/workflow/status` | 录制状态（recording, steps, elapsed_ms） |
| GET | `/api/workflow/list` | 列出所有工作流 |
| GET | `/api/workflow/{id}` | 查看详情 |
| DELETE | `/api/workflow/{id}` | 删除 |
| GET | `/api/workflow/{id}/export` | 导出 JSON |
| POST | `/api/workflow/import` | 导入 JSON（body: {json, name?}） |
| POST | `/api/workflow/{id}/play` | 回放（body: {speed, stop_on_error}） |
| POST | `/api/workflow/record-click` | 录制+执行一步点击（仅在录制中有效） |

## 回放流程

```python
def play_workflow(wf_id, speed=1.0):
    wf = storage.get_workflow(wf_id)
    for step in wf["steps"]:
        time.sleep(max(50, step["delay_ms"] / speed))  # 步骤间隔
        result = click_control(                         # Phase 1 的函数
            control_id=params.get("control_id"),
            name_contains=params.get("name_contains"),
            ...
        )
        # 失败不中断，继续下一步
```

## 限制

| 限制 | 原因 | 未来 |
|---|---|---|
| 只能录 click_control | 只接入了 Phase 1 的控件树点击 | 未来加 type_text / scroll |
| 回放依赖控件仍在 | click_control 通过 automation_id / name_contains 匹配 | 录屏 + OCR 双重定位 |
| 不录制非控件操作 | 菜单导航、快捷键不经过 UIAutomation | hook SendInput |
| 非录制时调用 record-click 返回 recording=False | 未 start | 正常行为 |
