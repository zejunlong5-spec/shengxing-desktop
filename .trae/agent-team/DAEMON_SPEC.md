# daemon 调度规范
## 子进程 Helper 规范

| Helper | 用途 | 命令 |
|--------|------|------|
| `run_py(path)` | 跑 Python 脚本 | pythonw.exe + CREATE_NO_WINDOW |
| `run_node(path)` | 跑 Node 脚本 | Trae node.exe + CREATE_NO_WINDOW + windowsHide |
| `_find_node()` | 定位 node.exe | 硬编码 `C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe` |

## 调度时机

| 轮次 | 角色 | 说明 |
|------|------|------|
| 每 1 轮 | 后端健康 + 声行状态 | 基础巡检 |
| 每 5 轮 | 巡警 + 弹窗盯哨 | 深度巡检 |
| 每 15 轮 | 角色守护 | 知识库 + 快照 |
| 每 30 轮 | 前端探测 + QA 回归 + 功能验证 + frontend_auto + architect_auto + func_check_auto | **自动处理派单** |
| 每 60 轮 | 各专项角色全量体检 | DEEP_ROLES |
| 每 360 轮 | GitHub 侦察 | 版本守护 |
| 每 720 轮 | LLM E2E（火车/机票/记忆） | 端到端回归 |

## emoji print 保护

daemon 代码里 log() 的 print 必须只在 python.exe 下执行：
```python
if PY.endswith("python.exe") or "--once" in sys.argv:
    try: print(line)
    except: pass
```
## 子进程 Helper 规范

| Helper | 用途 | 命令 |
|--------|------|------|
| `run_py(path)` | 跑 Python 脚本 | pythonw.exe + CREATE_NO_WINDOW |
| `run_node(path)` | 跑 Node 脚本 | Trae node.exe + CREATE_NO_WINDOW + windowsHide |
| `_find_node()` | 定位 node.exe | 硬编码 `C:\Users\Loen\.trae-cn\binaries\node\versions\*\node.exe` |

## 调度时机

| 轮次 | 角色 | 说明 |
|------|------|------|
| 每 1 轮 | 后端健康 + 声行状态 | 基础巡检 |
| 每 5 轮 | 巡警 + 弹窗盯哨 | 深度巡检 |
| 每 15 轮 | 角色守护 | 知识库 + 快照 |
| 每 30 轮 | 前端探测 + QA 回归 + 功能验证 + frontend_auto + architect_auto + func_check_auto | **自动处理派单** |
| 每 60 轮 | 各专项角色全量体检 | DEEP_ROLES |
| 每 360 轮 | GitHub 侦察 | 版本守护 |
| 每 720 轮 | LLM E2E（火车/机票/记忆） | 端到端回归 |

## emoji print 保护

daemon 代码里 log() 的 print 必须只在 python.exe 下执行：
```python
if PY.endswith("python.exe") or "--once" in sys.argv:
    try: print(line)
    except: pass
```
