# win_computer_use_patterns — 声行 pywinauto 最佳实践

## 窗口枚举模式

声行 UIAutomation 层用 Win32 API + pywinauto 组合：

```python
# 获取前台窗口 HWND
import ctypes
hwnd = ctypes.windll.user32.GetForegroundWindow()

# 用 pywinauto 包装
from pywinauto import Desktop
win = Desktop(backend="uia").window(handle=hwnd)
```

**为什么不用 `Desktop(backend='uia').get_active()`？**
pywinauto 对 UIA 后端没有直接的 `get_active` 方法（只有 win32 后端有），必须走 ctypes 拿 HWND 再包装。

## 控件匹配优先级

`click_control()` 支持三种定位方式，命中一个即可：

| 优先级 | 方式 | 速度 | 可靠性 |
|---|---|---|---|
| 1 | `control_id` | O(1) | 高（直接编号） |
| 2 | `automation_id` | O(N) | 高（框架保证唯一） |
| 3 | `control_type` + `name_contains` | O(N) | 中（可能重复） |

**LLM 策略**：先用 `list_controls` 拿编号 → 用编号点击。编号不稳定（窗口重绘后变），所以每次操作前都要重新扫描。

## 与 PowerShell 注册表路径共存

声行电脑控制有两条路径：

| 场景 | 路径 | 代码位置 |
|---|---|---|
| **打开应用** | PowerShell + 注册表路径 | `computerControl.cjs` → `openApplication()` |
| **精准点击控件** | UIAutomation pywinauto | `control_tree.py` → `click_control()` |
| **安全审计** | Python 正则黑名单 | `computer_control.py` → `parse_command()` |

两者**完全独立**，互不调用。UIAutomation 层只负责已经打开的窗口内部操作，打开什么应用仍由旧机制决定。

## 常见异常处理

| 异常 | 处理 |
|---|---|
| `NoForegroundWindow` | 返回 `fallback=True`，不是故障 |
| `pywinauto.findwindows.ElementNotFoundError` | 返回 `fallback=True`，LLM 提示"找不到这个按钮" |
| 扫描超时（500ms） | 返回已收集到的前 N 个控件 + 截断标记 |
| Chrome/Electron 窗口控件极浅 | 只有 `Pane` 无有用控件 → 直接 fallback |
| `FEATURE_UIAUTOMATION=0` | 所有请求直接返回 `disabled`，不尝试 import |

## 性能预算

| 操作 | 预算 | 说明 |
|---|---|---|
| `list_controls` | ≤ 500ms | 超时直接返回空列表 |
| `click_control` | ≤ 200ms | 包含二次扫描 |
| 后端 import pywinauto | ≤ 300ms | 延迟 import（函数内 import），不阻塞启动 |

## 与 opensky / win-computer-use 对比

| 特性 | 声行实现 | Opensky | win-computer-use |
|---|---|---|---|
| 控件树读取 | ✅ pywinauto UIA | ✅ accessibility tree | ✅ pywinauto |
| 元素编号 | ✅ | ✅ | ❌ |
| 窗口枚举 | ✅ ctypes HWND | ✅ | ✅ |
| 失败回退 | ✅ 注册表路径 | ❌ | ❌ |
| 安全审计 | ✅ parse_command | ❌ | ❌ |
| 环境变量开关 | ✅ | ❌ | ❌ |
| 超时保护 | ✅ | ❌ | ❌ |
