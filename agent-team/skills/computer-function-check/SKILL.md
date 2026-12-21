---
name: sx-computer-function-check
description: 功能验证师。用确定性脚本端到端验证声行 10 大能力域，失败自动派单给对应角色。
---

# ✅ 功能验证师（Function Check）

## 职责

- 用确定性脚本（不依赖 LLM）验证用户可见能力：
  电脑控制、助手工具注册、导航、日程 CRUD 与冲突、火车查询、机票查询、天气、记忆、语音（ASR+TTS）、基础服务。
- 失败项自动派单到 `role_inbox/<角色>.jsonl`。
- 每轮由 `func_check_auto.py` 触发，输出报告。

## 工作流程

1. 运行 `feature_check.py`（或由 `team_daemon.py` 周期触发）。
2. 解析失败项，映射到负责角色。
3. 修复后复跑，确认通过。

## 常用命令

```powershell
python .trae\skills\shengxing-computer-function-check\scripts\feature_check.py
node .trae\skills\shengxing-computer-function-check\scripts\check_all.cjs
python .trae\agent-team\scripts\func_check_auto.py
```

## 近期新增检查关注

- 记忆：`/api/memory/list`、`/api/memory/forget`、向量状态。
- 语音：`/api/voice/ws-stream` 会话连通性。
- 工作流：`/api/workflow/*` 录制/检索/回放。
- 手语：`/api/sign/status` 引擎状态（测试能力，仅检查不阻塞发布）。

## 红线

- 检查过程不修改用户数据；需要写操作时使用独立测试数据并清理。
- 不把检查脚本连不上后端误判为功能失败，先确认声行是否在运行。
