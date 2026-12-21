---
name: shengxing-crash-triage
description: 快速诊断声行 crash.log。解析 UTC 时间戳、定位崩溃类型、给出修复建议。当用户说出问题了、崩了、打不开、看 crash、查日志、triage 时触发。不做自动修复，只做诊断+建议。
---

# Crash 日志快速诊断

## crash.log 位置

```
%APPDATA%\声行\crash.log
```

注意：文件里时间戳是 **UTC**（比北京时间少 8 小时）。

## 诊断流程

### Step 1: 读取最新 50 行

```bash
tail -50 "C:/Users/Loen/AppData/Roaming/声行/crash.log"
```

如果 tail 不可用，用 PowerShell：
```powershell
Get-Content "$env:APPDATA\声行\crash.log" -Tail 50
```

### Step 2: UTC → 北京时间换算

日志格式示例：
```
[2026-12-20T17:47:35.235Z] [watchdog] 心跳#160 parentAlive=true
```

`17:47:35Z` → 北京时间 `01:47:35`（次日）。加 8 小时，过 24 点则日期 +1。

### Step 3: 识别崩溃类型

| 关键词 | 含义 | 常见原因 |
|--------|------|---------|
| `Unhandled Exception` | JS 未捕获异常 | vite 打包后逻辑错 |
| `Renderer crashed` | 渲染进程崩 | 页面 JS crash |
| `Browser process exited` | 主进程崩 | native module / 内存 |
| `backend not responding` | Python 后端无响应 | Python 崩了 / 端口被占 |
| `SingletonLock` | 单实例锁冲突 | 旧进程没杀干净 |
| `watchdog restarted` | watchdog 重启了后端 | Python 崩后 watchdog 拉起 |
| `ImportError / ModuleNotFoundError` | Python 模块缺失 | 生产路径缺依赖 |
| `SQLite / database is locked` | DB 锁 | 两个 Python 实例同时写 |
| `AudioContext sinkId` | 音频设备问题 | 默认设备被劫持 |
| `nvda` / `tts` / `edge-tts` | TTS 问题 | edge-tts 服务挂 / 网络 |
| `port 8000 already in use` | 端口冲突 | 旧进程没退干净 |

### Step 4: 匹配修复方案

| 诊断 | 方案 |
|------|------|
| SingletonLock | 执行 Skill `shengxing-rebuild-smoke-test` 的 Step 1-2 |
| Python 崩 + ImportError | 检查 `ShengXing/resources/calendar_backend/python-runtime/` 是否完整 |
| DB locked | 杀所有 python.exe，清 cache，重启 |
| 端口 8000 被占 | `netstat -ano | grep 8000` 找到 PID → taskkill |
| AudioContext sinkId | Windows 声音设置 → 默认设备选 Senary Audio（不是虚拟声卡） |
| LLM API 超时 | 检查网络 + `/api/llm/status` 看 provider 状态 |

### Step 5: 输出给用户

```
════════════════════════════════════
crash.log 诊断
════════════════════════════════════
最新 UTC: 2026-12-20T17:47:35Z (北京 12/21 01:47)

崩溃类型: Python ImportError
位置: ShengXing/resources/calendar_backend/agent/memory.py
模块: auto_extract

根因: 生产目录缺少 memory.py（开发改过但没 cp）

建议:
  1. 执行 Skill「shengxing-python-sync」同步 Python
  2. 执行 Skill「shengxing-rebuild-smoke-test」重启并冒烟

相关日志:
  [17:47:35] ImportError: cannot import name '_INTERROGATIVE_HINTS'
════════════════════════════════════
```

## 常见快速修复

| 症状 | 最快修法 |
|------|---------|
| 声行秒退 | 清 SingletonLock → 重开 |
| 有气泡没声音 | Windows 声音设置切默认设备 |
| 后端超时 | 杀 python.exe → 重启声行 |
| DB 被污染 | `DELETE FROM user_memory WHERE value IN ('在哪','什么','哪类')` |
| 改了代码没效果 | cp Python → 重启 Electron |
