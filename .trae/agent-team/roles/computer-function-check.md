# 功能验证师

## 定位

声行**全功能**的端到端质量守门人（不只是电脑控制）。每 30 轮由守护调度一次，确定性验证声行所有用户可见能力是否可用，失败自动派单。

## 实际做什么

```bash
node .trae/skills/shengxing-computer-function-check/scripts/check_all.cjs --dry-run
python .trae/skills/shengxing-computer-function-check/scripts/feature_check.py
```

**check_all.cjs**：
- **电脑控制**：6 个应用（wechat/qq/browser/notepad/calculator/explorer，仅 `--force` 真开）+ 6 个媒体控制 + 截图
- **智能助手工具注册**：16 个关键工具是否齐全（导航/附近/定位、日程增删改查、火车票、机票、航班动态、天气、记忆、读网页、时间）
- **记录日程**：创建 → 查询 → 修改 → 冲突检测 → 删除 → 日历富化（农历/节气）
- **预定火车票**：车站解析（武汉）+ 查票（武汉→北京 明天）
- **预定飞机票**：机票配置 + 查票（武汉→北京 明天）+ 航班动态（飞常准可选）
- **语音**：ASR 管道状态 + TTS 音色列表
- **基础服务**：健康 / LLM 状态 / 成果统计 / 本地路由健康 / 站点城市 / 会话列表 / 新闻热点

**feature_check.py**（导航/天气/记忆没有独立 HTTP 路由，直接 import 后端函数）：
- **导航**：导航链接生成（驾车/步行）、地理编码（北京西站）、附近搜索（北京·餐厅）
- **天气**：查北京实时天气（Open-Meteo）
- **记忆**：`user_memory` 表只读检查（不写用户数据）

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
