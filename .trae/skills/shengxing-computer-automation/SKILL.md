---
name: shengxing-computer-automation
description: 声行电脑控制精准增强（Phase 1）。通过 UIAutomation pywinauto 读取前台窗口控件树、编号定位、精准点击。失败时自动回退到 PowerShell 注册表路径模式。当用户说精准点击、控件树、窗口元素编号、pywinauto、UIAutomation 时触发。
---

# 声行电脑控制精准增强

## 定位

声行电脑控制的**第二路径增强**：在现有 PowerShell 注册表路径模式（硬编码 exe 路径）基础上，新增 pywinauto UIAutomation 控件树读取。优先走 UIAutomation，失败自动回退。

## 两个模块

| 模块 | 文件 | 功能 |
|---|---|---|
| 控件树扫描 | `agent/control_tree.py` | `list_active_window_controls()` — 读前台窗口控件树，扁平编号 |
| 精准点击 | `agent/control_tree.py` | `click_control()` — 按编号/AutomationId/类型+名称点击 |

## HTTP 路由

| 方法 | 路径 | 参数 | 返回 |
|---|---|---|---|
| GET | `/api/agent/controls` | `max_depth=8` `max_controls=80` | `{ok, controls:[{id,type,name,automation_id,depth}], fallback, error}` |
| POST | `/api/agent/controls/click` | `{control_id?, automation_id?, control_type?, name_contains?}` | `{ok, method, fallback, error}` |

## 安全机制

| 机制 | 说明 |
|---|---|
| **环境变量开关** | `FEATURE_UIAUTOMATION=0` 全局禁用（崩溃时可一键关闭） |
| **超时保护** | `UIA_SCAN_TIMEOUT_MS=500`（默认），超时直接返回空列表 |
| **自动回退** | UIAutomation 任何异常 → 返回 `fallback=True`，前端走旧路径 |
| **无额外 spawn** | pywinauto 用 ctypes 直接调 Win32 API，零 conhost 弹窗 |
| **parse_command 审计** | 点击操作仍受 `parse_command` 黑名单保护（cmd/powershell/taskkill 等） |

## 回退策略

```
前端请求精准点击
  ↓
UIAutomation 可用 + FEATURE_UIAUTOMATION=1 ?
  ├─ YES → 尝试 pywinauto 定位 + 点击
  │         ├─ 成功 → 返回 ok
  │         └─ 失败 → 返回 fallback=True + 错误信息
  └─ NO  → 直接 fallback=True，前端走注册表路径模式
```

## 知识库条目

见 `docs/win_computer_use_patterns.md`：窗口枚举模式 / 控件匹配优先级 / 与 PowerShell 共存模式 / 常见异常处理。

## 依赖

```
pywinauto==0.6.8    # UIAutomation 控件树（Windows-only）
```
