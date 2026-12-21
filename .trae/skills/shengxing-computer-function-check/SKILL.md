---
name: shengxing-computer-function-check
description: 声行全功能验证师。每 30 轮端到端验证声行的全部核心能力：电脑控制（微信/QQ/浏览器/记事本/计算器/资源管理器 + 音量/媒体/截图）、导航、日程（记录/查询/修改/冲突/删除）、火车票、飞机票、天气、记忆、语音、新闻、基础服务。失败自动派单给角色守护/后端工程师。当用户说功能验证、全功能巡检、测打开微信、测导航、测日程、测火车票、测机票、电脑控制验证时触发。
---

# 声行全功能验证师

## 定位

声行全部用户可见能力的**端到端质量守门人**。不只是电脑控制——导航、记录日程、预定火车票、飞机票、天气、记忆、语音都在巡检范围内。

## 覆盖范围（人话版）

| 类别 | 测什么 | 怎么测 |
|------|--------|--------|
| **电脑控制** | 打开 6 个应用（微信/QQ/浏览器/记事本/计算器/资源管理器）+ 音量/媒体控制 6 项 + 截图 | 直接 `require computerControl.cjs` → `executeAction` |
| **智能助手工具** | 确认 16 个关键工具全注册：导航/附近/定位、日程增删改查、火车票、机票、航班动态、天气、记忆、读网页、时间 | `GET /api/agent/tools` 比对清单 |
| **记录日程** | 创建 → 查询 → 修改 → 冲突检测 → 删除 → 日历富化（农历/节气） | `POST/GET/PUT/DELETE /api/events` |
| **预定火车票** | 车站解析（武汉）+ 查票（武汉→北京 明天） | `GET /api/stations/resolve` + `POST /api/agenda/query-trains` |
| **预定飞机票** | 机票配置 + 查票（武汉→北京 明天）+ 航班动态（飞常准可选） | `GET /api/flights/config`、`/api/flights/search`、`/api/flights/status` |
| **导航** | 导航链接生成（驾车/步行）+ 地理编码（北京西站）+ 附近搜索（北京·餐厅） | `map_tools.navigation_url / geocode / search_poi` |
| **天气** | 查北京天气（Open-Meteo 实时） | `tools._query_weather` |
| **记忆** | `user_memory` 表可读（只读，不写用户数据） | SQLite 只读查询 |
| **语音** | ASR 管道状态 + TTS 音色列表 | `GET /api/voice/asr/status`、`/api/voice/voices` |
| **基础服务** | 后端健康 / LLM 状态 / 成果统计 / 本地路由健康 / 站点城市 / 会话列表 / 新闻热点 | 对应 HTTP 接口 |

## 调用方式

```bash
# 电脑控制 + 后端全功能（daemon 默认 --dry-run：跳过 open_app，不弹窗）
node check_all.cjs --dry-run

# 手动全量 --force（真开 6 应用 + 6 媒体 + 截图 = 13 项，会弹窗口）
node check_all.cjs --force

# 导航 / 天气 / 记忆（直接调后端函数，不联网除地理编码/天气/POI）
python feature_check.py
```

守护每 30 轮（`team_daemon.py`）自动依次跑两个脚本，结果合并写入状态看板的「功能验证师」：
- `check_all.cjs --dry-run`：电脑控制 7 项 + 后端全功能（约 25 项）
- `feature_check.py`：导航 4 项 + 天气 1 项 + 记忆 1 项

## dry-run vs force（避免弹窗）

| 模式 | 参数 | 电脑控制项 | 弹窗？ |
|------|------|-----------|--------|
| **dry-run（默认）** | `--dry-run` | 6 媒体 + 截图 = 7 项（+ 后端全功能） | ❌ 不弹 |
| **force** | `--force` | 6 应用 + 6 媒体 + 截图 = 13 项 | ⚠️ 真开应用 |

## 失败派单规则

| 失败项 | 派给谁 | severity |
|--------|--------|----------|
| `open_app(wechat)` / `open_app(qq)` | **角色守护** | `error` |
| 其他电脑控制项 | **角色守护** | `warn` |
| 日程 / 火车票 / 机票 / 导航 / 天气 / 记忆 / 工具注册 / 语音 / 基础服务 | **后端工程师** | 核心项 `error`，外部数据源 `warn` |

角色守护拿到电脑控制派单后检查：
1. `D:\timeplay\TimePlay\frontend\electron\computerControl.cjs` 的 PowerShell 脚本
2. `registryValueCandidates` 能不能从 registry 拿到正确路径
3. `normalizeAppTarget` 的白名单有没有覆盖 exe 名
4. 实际 exe 路径是否存在（`E:\weixin\Weixin.exe` / `E:\QQ.exe`）

后端工程师拿到后端派单后检查：
1. 对应路由/工具是否报错（后端日志 `%APPDATA%\声行\backend.log`）
2. 外部数据源（12306/飞猪/高德/Open-Meteo）是否限流或未配置 key（属于降级不是崩溃）
3. 日程 CRUD 失败优先查 DB 锁 / `%APPDATA%\声行\calendar.db`

## 报告产出

- `%APPDATA%\声行\computer_function_report.md` — 电脑控制 + 后端全功能（每次覆盖写）
- `%APPDATA%\声行\feature_check_report.md` — 导航 / 天气 / 记忆

## 与 QA 回归 / 专项测试的边界

| 角色 | 测什么 | 怎么测 |
|------|--------|--------|
| **功能验证师**（本 Skill） | 全功能确定性巡检（不调 LLM） | 直接调 API / 后端函数，秒级 |
| QA 回归 | 事件 CRUD + 工具注册 + 实时回归 | HTTP（qa_probe.py，每 30 轮） |
| 火车/机票/记忆 E2E | LLM 语义链路（说人话能不能调对工具） | `/api/agent/chat`（每 720 轮） |
