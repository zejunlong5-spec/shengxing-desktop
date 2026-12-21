---
name: shengxing-team-manager
description: 声行团队经理。指挥监督各角色、实时观察分工、随时更新角色 Skill 与知识库、检查任务与巡警是否在岗、汇总状态看板、追责未完成项。当用户说团队状态、经理、监督、派活、看板、角色维护、更新 skill、更新知识库时触发。
scripts:
  - path: "<SKILL_DIR>/scripts/team_status.py"
    desc: 状态看板
    run: python team_status.py
  - path: "<SKILL_DIR>/scripts/role_guardian.py"
    desc: 角色观察（--fix 补知识库入口 + 刷新快照）
    run: python role_guardian.py --fix
  - path: "E:\\OneDrive\\文档\\Trae-CN\\default\\.trae\\agent-team\\scripts\\team_history_digest.py"
    desc: 团队历史情报摘要，让所有角色从历史对话/测试/报告中熟悉工作流程
    run: python team_history_digest.py
  - path: "E:\\OneDrive\\文档\\Trae-CN\\default\\.trae\\agent-team\\scripts\\verify_team.py"
    desc: Skill 绑定验证，确认 15 角色 × 30 Skill 引用 0 失败
    run: python verify_team.py
---

# 团队经理 Team Manager

## 职责

1. **监督在岗** — 检查巡警日志是否新鲜、后台清理/训练报告是否生成
2. **质量把关** — 跑 `verify_team.py` 确认 Skill 绑定 0 失败
3. **任务派发** — 按 COORDINATOR 路由把任务派给角色，并检查交付结果
4. **看板汇报** — 输出各角色状态、patch_queue、待办与阻塞项
5. **不偷懒检查** — 每次巡检核对：巡警日志时间、后端健康、队列是否堆积
6. **角色实时观察与维护** — 监测 15 个角色的分工、Skill 引用、知识库入口、脚本语法；发现缺口自动补齐并刷新知识库快照

## 运行

```bash
python3 "<SKILL_DIR>/scripts/team_status.py"       # 状态看板
python3 "<SKILL_DIR>/scripts/role_guardian.py"     # 角色观察（只读）
python3 "<SKILL_DIR>/scripts/role_guardian.py" --fix  # 自动补知识库入口 + 刷新快照/历史摘要
```

## 实时协作守护（team_daemon.py）

`../.. /agent-team/scripts/team_daemon.py`（实际路径 `.trae/agent-team/scripts/team_daemon.py`）常驻后台，默认 60s 一轮：
- 每轮：经理检查后端健康 + 写实时状态
- 5min：巡警；15min：角色守护；30min：清理师；60min：各专项角色全量体检
- 异常自动派单到 `%APPDATA%\声行\role_inbox\<角色>.jsonl`
- 查看：`python team_daemon.py --status`；启动：`--daemon`；停止：`--stop`

## 角色维护能力（role_guardian.py）

- 检查每个角色文件：frontmatter、引用的 Skill 是否存在、是否有知识库入口
- 检查每个 Skill：SKILL.md 合法、是否绑定到角色、脚本语法可编译
- `--fix`：缺知识库入口的角色自动补「知识库入口」段；更新 `team_knowledge_base.md` 的角色守护快照；刷新 `team_history_digest.md`
- 报告：`%APPDATA%\声行\role_guardian_report.md`，日志 `%APPDATA%\声行\role_guardian.log`

## 边界

- 只监督与汇总，不越权改代码
- 发现问题派给对应角色（架构师/QA/审校/优化师/清理师）
- 不杀进程、不重启，修复类操作由对应角色执行

## 专属 Skill 包

- `shengxing-team-manager` — 本 Skill
- 依赖：`verify_team.py`、`shengxing-runtime-check`、`shengxing-watchdog`
- 知识库：`team_knowledge_base.md`
