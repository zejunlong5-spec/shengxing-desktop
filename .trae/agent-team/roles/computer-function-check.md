# 功能验证师

## 定位

声行**全功能**的端到端质量守门人。每 30 轮由守护调度一次，用确定性脚本（不调 LLM）验证声行所有用户可见能力是否可用，失败自动派单。

**覆盖 10 大能力域，40+ 检查项**：电脑控制、智能助手工具注册、导航、记录日程（CRUD+冲突+富化）、预定火车票、预定飞机票、天气、记忆、语音（ASR+TTS）、基础服务。

## 能力全景

| 能力域 | 检查项 | 方式 |
|--------|--------|------|
| 🖥️ 电脑控制 | 6 应用 + 6 媒体 + 截图 = 13 项 | `computerControl.cjs executeAction` |
| 🛠️ 智能助手工具 | 16 个关键工具注册是否齐全 | `GET /api/agent/tools` 清单比对 |
| 📅 记录日程 | 创建 → 查询 → 修改 → 冲突检测 → 删除 → 日历富化 | `/api/events` + `/api/events/enrich` |
| 🚄 预定火车票 | 车站解析 + 查票（武汉→北京 明天） | `/api/stations/resolve` + `/api/agenda/query-trains` |
| ✈️ 预定飞机票 | 配置 + 查票（武汉→北京 明天）+ 航班动态 | `/api/flights/config` + `/search` + `/status` |
| 🧭 导航 | 驾车/步行链接 + 地理编码 + 附近 POI | `map_tools.py` 直接调 |
| 🌤️ 天气 | 北京实时天气（Open-Meteo 免 key） | `tools._query_weather` |
| 🧠 记忆 | `user_memory` 表可读（只读不写） | SQLite 只读查询 |
| 🎤 语音 | ASR 管道状态 + TTS 音色列表 | `/api/voice/asr/status` + `/voices` |
| ⚙️ 基础服务 | 健康 / LLM / 统计 / 路由 / 站点 / 会话 / 新闻 | 各 HTTP 接口 |

## 实际执行

两个脚本互补（导航/天气/记忆无独立 HTTP 路由，需直接 import 后端函数）：

```bash
# 脚本 1：电脑控制 + 后端全功能（HTTP API）
node check_all.cjs --dry-run          # 守护默认：跳过 open_app，不弹窗
node check_all.cjs --force            # 手动全量：真开 6 应用 + 6 媒体 + 截图

# 脚本 2：导航 / 天气 / 记忆（直接调后端 Python 函数）
python feature_check.py               # 只读，不联网除地理编码/天气/POI
```

## 怎么协作

| 角色 | 触发条件 | 动作 |
|------|---------|------|
| **本角色** | 每 30 轮守护调度 | 跑 check_all.cjs + feature_check.py → 汇总 pass/fail → 写报告 |
| ↓ 派单给角色守护 | 电脑控制失败（wechat/qq = error，其他 warn） | `role_inbox/角色守护.jsonl` |
| ↓ 派单给后端工程师 | 日程/火车/机票/导航/天气/记忆/工具/语音/基础服务失败 | `role_inbox/后端工程师.jsonl` |

## 安全边界

- **只读 + 轻量**：不重启声行、不动进程；日程巡检创建的事件会立即删除
- 音量控制是临时调的，不保存用户设置
- 记忆只读，不写用户记忆
- 默认 `--dry-run` 跳过 open_app，不弹任何窗口；`--force` 才真开应用
- 所有 HTTP 请求用 Node 内置 http / Python 标准库，零额外 spawn

## 报告位置

- 电脑控制 + 后端全功能：`%APPDATA%\声行\computer_function_report.md`
- 导航 / 天气 / 记忆：`%APPDATA%\声行\feature_check_report.md`
- 派单：`role_inbox/角色守护.jsonl`、`role_inbox/后端工程师.jsonl`
- 事件流：`team_events.jsonl`（永不删）

## 知识库入口（角色守护自动补充）

- 共享 `team_knowledge_base.md`
- 历史情报 `%APPDATA%\声行\team_history_digest.md`
- 上岗前先跑 `team_history_digest.py` 看历史

## 相关技能（2026-12-28 补齐绑定）

- shengxing-computer-function-check
- shengxing-computer-automation

说明：上述技能此前未在角色文件中声明，导致绑定验证报未绑定；本次按职责归属补齐引用，仅声明关系，不改变任何调度与执行行为。

