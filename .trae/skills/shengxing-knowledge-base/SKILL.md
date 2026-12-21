---
name: shengxing-knowledge-base
description: 声行常见 bug 速查知识库。当用户说查知识、常见问题、faq、bug 大全、修法速查、知识库查询时触发。按症状快速定位根因和修法。
---

# 声行常见 Bug 速查知识库

## 核心架构认知（必看）

| 认知 | 详情 |
|------|------|
| **Python 代码不在 asar 里** | 打包后在 `D:\timeplay\ShengXing\resources\calendar_backend\` 独立目录 |
| **每次改 Python 后** | 必须 cp 到 ShengXing，然后重启 Electron |
| **每次重打流程** | 杀进程 → 清 SingletonLock → 同步 Python → 启动 → 轮询 health |
| **DB 路径** | Electron 用 `%APPDATA%\声行\calendar.db`；dev 用 `calendar_backend/calendar.db` |
| **crash.log 时间** | UTC（比北京时间少 8h） |
| **vite terser** | 会干掉 log()，诊断用 console.error 或 IPC pet:diag |

## Bug → 根因 → 修法速查

### 🔴 启动类

| 症状 | 根因 | 修法 |
|------|------|------|
| Electron 刚启动秒退 | SingletonLock 残留 | 清 `%APPDATA%\声行\SingletonLock` |
| 后端端口 8000 不通 | 旧 Python 没退干净 | `netstat -ano \| findstr 8000` → taskkill |
| 启动问候无声 | edge-tts 超时 + muted=true | 轮询 health + muted=false + gain=1 |
| watch dog 连续重启 | Python 崩了 | 查 crash.log 定位 ImportError / 锁 |

### 🔴 功能类

| 症状 | 根因 | 修法 |
|------|------|------|
| 右键菜单有气泡无声 | WebAudio AnalyserNode 没连 destination | `useWebAudio && false` 绕过 |
| 有声音但嘴不动 | AnalyserNode 没数据 | MediaElementSource → AnalyserNode（不连 destination） |
| 微信多开 | Start-Process 不管旧进程 | Get-Process → 存在就 ShowWindow 不 Start |
| LLM 不调用工具 | prompt 铁律不够强 | prompt 加 ⛔禁止复述+追问 等显式约束 |
| LLM 追问时段 | 没提取时段 | 规则前置 `_extract_period_from_text` 强制补 |
| 多轮丢上下文 | LLM 懒继承 | schema description + prompt 双重约束 |

### 🔴 记忆类

| 症状 | 根因 | 修法 |
|------|------|------|
| user_memory 永远 0 条 | LLM 懒得调 remember function call | auto_extract 正则兜底 |
| home 变成"在哪" | auto_extract 把疑问句存了 | `_INTERROGATIVE_HINTS` 拦截 |
| 重启后记忆丢 | 跨会话 recall 不注入 | 确认 format_for_prompt 在 run_agent 开头调用 |
| recall 答不出 | DB 有数据但 LLM 没用 | 看 recall 工具返回是否为空 |

### 🔴 开发类

| 症状 | 根因 | 修法 |
|------|------|------|
| 改了 Python 没效果 | 没同步到 ShengXing | cp → 重启 Electron |
| 改了前端没效果 | vite build 没打 asar | vite build → createPackageWithOptions |
| 查错 DB 数据 | 用了 dev DB 不是 AppData DB | Electron 用 `%APPDATA%\声行\` |
| Python ImportError 生产才出 | 开发 venv 有包但 runtime 没装 | 检查 ShengXing/python-runtime 是否完整 |
| SQLite database is locked | 两个 Python 实例 | 杀所有 python.exe → 清 cache → 重启 |

## Skill 组合推荐

| 场景 | Skill 组合 |
|------|-----------|
| 改了代码要部署 | python-sync → rebuild-smoke-test |
| 每天开工 | runtime-check → 冒烟 |
| 崩了不知道为什么 | crash-triage → (看情况) → rebuild-smoke-test |
| 记忆有问题 | memory-integrity → db-integrity |
| 订票出问题 | query-train / query-flight |
| 日程出问题 | schedule |
| 想长期监控 | watchdog 开机自启 |
