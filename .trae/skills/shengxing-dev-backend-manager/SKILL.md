---
name: shengxing-dev-backend-manager
description: 声行开发环境后端管理器。一键清理残留进程（pythonw + Electron 主进程）、用 venv pythonw 启动开发后端、等待+健康检查。当用户说启动后端、重启后端、清理后端进程、开发环境时触发。不用于生产环境（生产用 Electron main.cjs startBackend）。
---

# 声行开发环境后端管理器

## 核心痛点（为什么需要这个 Skill）

1. **Electron 主进程会拉生产版后端**（`D:\timeplay\ShengXing\resources\...pythonw.exe`），覆盖开发版端口 8000
2. **pythonw.exe 可能残留多个**，端口被占导致新启动 `[WinError 10048]`
3. **后端启动慢**（whisper medium 模型加载 25-35 秒），过早 curl 得到空响应误判
4. **必须用 venv pythonw.exe**，才能拿到最新代码 + pywinauto 等开发依赖

## 一键清理 + 启动

```bash
# Step 1: 清理所有后端相关进程
powershell.exe -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { \$_.CommandLine -match 'uvicorn main:app' -or \$_.Name -match '^python(w)?\.exe$' } | ForEach-Object { Stop-Process -Id \$_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Output ('Killed ' + \$_.ProcessId + ' ' + \$_.Name) }"

# Step 2: 可选 — 如果 Electron 主进程在拉生产后端，也一起停
powershell.exe -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { \$_.Name -match '声行|ShengXing' } | ForEach-Object { Stop-Process -Id \$_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Output ('Killed Electron ' + \$_.ProcessId) }"

# Step 3: 用 venv pythonw 启动（关键！全局 pythonw 拿不到 venv 依赖）
cd /d/timeplay/TimePlay/calendar_backend && \
  ./.venv/Scripts/pythonw.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 &

# Step 4: 等待 whisper 模型加载（25-35 秒），循环直到健康检查 OK
for i in $(seq 1 20); do
  curl -s http://127.0.0.1:8000/api/health > /dev/null 2>&1 && break
  sleep 2
done

# Step 5: 验证 controls 路由（Phase 1 新增，确认功能全齐）
curl -s "http://127.0.0.1:8000/api/agent/controls?max_controls=5" 2>&1 | grep -q '"fallback":false' && echo "controls OK" || echo "controls fallback"
```

## 关键路径

| 资源 | 路径 |
|---|---|
| 开发 venv pythonw | `D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\pythonw.exe` |
| 生产 pythonw（不要用） | `D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\pythonw.exe` |
| 全局 pythonw（不要用） | `C:\Users\Loen\AppData\Roaming\uv\python\cpython-*\pythonw.exe` |
| 开发 DB | `D:\timeplay\TimePlay\calendar_backend\calendar.db` |
| 生产 DB | `C:\Users\Loen\AppData\Roaming\声行\calendar.db` |
| 端口 | `127.0.0.1:8000` |

## 进程识别

```bash
# 正确的 venv 后端（期望）
Cmd: D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\pythonw.exe -m uvicorn main:app

# 错误的生产后端（Electron 拉的，会抢端口）
Cmd: D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\pythonw.exe -m uvicorn main:app
```

## 环境变量（可选）

```bash
# 如果 UIAutomation 层出问题，一键关闭
export FEATURE_UIAUTOMATION=0

# 调整控件树扫描超时（毫秒）
export UIA_SCAN_TIMEOUT_MS=500
```

## 启动超时行为

| 阶段 | 超时 | 现象 |
|---|---|---|
| Python import + DB init | ~2s | 快 |
| whisper medium 加载 | 25-35s | CPU 打满，日志里看到 `model.bin size=1457MB` |
| 12306 Cookie 预热 | ~2s | 快 |
| ASR 管道就绪 | 再 ~3s | 之后 /api/health 返回 OK |

**不要在 whisper 加载期间 curl**——会得到空响应，误以为后端没起来。

## 与 runtime-check / build-verify 的区别

| Skill | 场景 | 端口 | DB |
|---|---|---|---|
| **shengxing-dev-backend-manager**（本 Skill） | 开发迭代，改代码后重启 | 8000 | 开发目录 |
| shengxing-runtime-check | 体检，不重启 | 现有 | 现有 |
| shengxing-build-verify | 打包后冒烟测试 | Electron 自启 | 生产目录 |

## 弹窗安全

本 Skill 用 `pythonw.exe`（PE=WINDOWS 子系统）+ Git Bash 后台 `&`，**不产生 conhost 黑窗口**。不要换成 `python.exe`，会弹黑窗。
