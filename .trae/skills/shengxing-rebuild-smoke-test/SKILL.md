---
name: shengxing-rebuild-smoke-test
description: 重启声行 Electron 应用并执行全功能冒烟测试。当用户说重打验证、rebuild smoke、重启声行、跑冒烟测试、声行 rebuild 时触发。不用于前端 vite build 或 Python 开发调试的单步操作。
---

# 声行 Rebuild + Smoke Test

声行 v16d 及以后版本的 Electron 应用重启 + Python 源码同步 + 21 项 API 冒烟测试的标准流程。

## 关键路径（必须记牢）

| 类型 | 路径 | 备注 |
|------|------|------|
| 开发前端 | `D:\timeplay\TimePlay\frontend\` | vite build 产物 dist/ |
| 开发后端 | `D:\timeplay\TimePlay\calendar_backend\` | Python 源码 + 开发 venv |
| 安装目录 | `D:\timeplay\ShengXing\` | Electron 已打包成品 |
| **Python 生产路径** | `D:\timeplay\ShengXing\resources\calendar_backend\` | ⚠️ 独立目录，**不在 asar 里**！ |
| 生产 DB | `%APPDATA%\声行\calendar.db` | Electron 启动时强制 env.DB_PATH 指向这里 |
| 开发 DB | `calendar_backend\calendar.db` | shell 直接跑 uvicorn 用的 |
| SingletonLock | `%APPDATA%\声行\SingletonLock` | 单实例锁，残留会导致新实例秒退 |

## 7 步 Rebuild 流程

每次改完 Python 或前端后，按此顺序执行：

### Step 1: 杀干净进程

```bash
powershell -Command "Get-Process python,声行 -EA SilentlyContinue | Stop-Process -Force"
sleep 2
```

验证：`(Get-Process python,声行 -EA SilentlyContinue).Count` 应为 0。

### Step 2: 清 SingletonLock

```bash
rm -f "C:/Users/Loen/AppData/Roaming/声行/SingletonLock"
rm -rf "C:/Users/Loen/AppData/Roaming/声行/Cache" 2>/dev/null
rm -rf "C:/Users/Loen/AppData/Roaming/声行/GPUCache" 2>/dev/null
```

### Step 3: 同步 Python 源码到安装目录（最容易漏！）

```bash
cp "D:/timeplay/TimePlay/calendar_backend/agent/*.py" "D:/timeplay/ShengXing/resources/calendar_backend/agent/"
cp "D:/timeplay/TimePlay/calendar_backend/routes/*.py" "D:/timeplay/ShengXing/resources/calendar_backend/routes/"
```

如果改了其他 `.py` 文件，也一并 cp。**只打 asar 没用——Python 在 resources/calendar_backend/ 独立目录里！**

### Step 4: WMI 启动 Electron

```bash
powershell -Command "Invoke-CimMethod Win32_Process -MethodName Create -Arguments @{CommandLine='\"D:\timeplay\ShengXing\声行.exe\"'}"
```

### Step 5: 轮询后端 ready

```bash
for i in 1 2 3 4 5 6; do
  curl -s --max-time 3 "http://localhost:8000/api/health" | grep -q "ok" && break
  sleep 3
done
```

后端 fork Python 子进程通常 3-6 秒 ready，极端慢启动可能 12 秒。

### Step 6: 确认 python 进程来自安装目录

```bash
powershell -Command "Get-Process python -EA SilentlyContinue | Select Path"
```

Path 必须以 `D:\timeplay\ShengXing\resources\calendar_backend\python-runtime\` 开头，不是开发 venv。

### Step 7: 跑冒烟测试

```bash
cd "D:/timeplay/TimePlay/calendar_backend" && source .venv/Scripts/activate
python3 "<SKILL_DIR>/scripts/smoke_test.py"
```

SKILL_DIR 是本 Skill 所在目录。如果脚本在相对路径找不到，用绝对路径。

## 冒烟测试覆盖（21 项）

### 基础路由（4 项）
- health → status=ok
- llm status → provider 可用
- agent/tools → 工具列表非空
- stations/cities → 城市数据可用

### 记忆系统（4 项）
- 自动提取 home=值 写入 DB
- 自动提取 nickname=值 写入 DB
- 疑问句拦截：问「我家在哪」不污染 home 值
- 跨会话持久化：全新 session 也答得出

### 查票（3 项）
- 时段提取：调了 query_trains
- departure_time 非空
- 没追问时段（回复不含"请问/哪个时段"）

### 多轮继承（5 项）
- 调了 query_flights
- 继承 from_city
- 继承 to_city
- 继承 date

### 日历事件 CRUD（5 项）
- 创建（event_date + event_time schema）
- 查询详情
- 修改
- 日历富化（农历/节气）
- 删除

### Agent reset（1 项）
- reset 会话成功

## 常见陷阱速查

| 症状 | 根因 | 解决 |
|------|------|------|
| 改了 Python 代码但行为没变 | Python 同步漏了 | 重跑 Step 3 |
| Electron 刚启动就秒退 | SingletonLock 残留 | Step 2 |
| 查错 DB 数据 | 用了开发 DB 不是 AppData DB | 生产用 `%APPDATA%\声行\calendar.db` |
| 后端端口 8000 不通 | Python 进程没起来 | Step 4 启动后再等 6 秒 |
| LLM 记忆 0 条 | LLM 懒得调 remember function call | auto_extract 正则兜底，检查 `calendar_backend/agent/memory.py` |
| 记忆被疑问句污染 | auto_extract 把「我家在哪」也当陈述存了 | 检查 `_INTERROGATIVE_HINTS` 正则是否在 memory.py |
| crash.log 时间不对 | UTC 比北京时间少 8 小时 | +8h 换算 |
| vite build 后诊断 log 消失 | terser 干掉 log() | 用 console.error 或 IPC pet:diag |

## Python 关键文件（改过的）

- `calendar_backend/agent/memory.py` — auto_extract 18 pattern + `_INTERROGATIVE_HINTS` 疑问句拦截
- `calendar_backend/agent/agent.py` — run_agent 开头调 auto_extract + `_extract_period_from_text` 规则前置 + 查票 prompt 铁律
- `calendar_backend/agent/tools.py` — query_trains/query_flights schema description 加继承说明
