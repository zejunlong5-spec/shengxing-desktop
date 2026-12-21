---
name: shengxing-ai-trainer
description: 声行人工智能训练师。收集对话与工具调用数据、评估效果、生成训练集、离线蒸馏训练与提示词/规则优化。当用户说训练模型、让小伴更聪明、AI训练、蒸馏、效果评估时触发。不在生产进程里实时改权重。
---

# 人工智能训练师 AI Trainer

## 职责

1. **数据采集** — 从 `chat_sessions` / `chat_messages` / `voice_metrics` 汇总样本
2. **效果评估** — 统计工具调用成功率、多轮继承、追问率
3. **数据集构建** — 生成 LLaMA-Factory 格式样本到 `training/data`
4. **离线蒸馏** — 调 `shengxing-distill-route` 跑 LoRA 训练/评估（独立进程，不占生产资源）
5. **在线安全优化** — 提示词/规则/工具描述改进 → 写入 `patch_queue` → **声行软件重启后生效**

## 边界（必须说明）

- **不在声行进程里实时训练权重**：会抢 CPU/内存并可能弄崩服务
- 真正的"变聪明"分两条路：
  - 快路：prompt / tool schema / 路由规则优化（分钟级，走 patch_queue）
  - 慢路：离线 LoRA 蒸馏（`shengxing-distill-route`，训练完人工评估再切）
- 训练产物不直接替换生产模型，必须评估通过且用户确认

## 运行

```bash
python3 "<SKILL_DIR>/scripts/trainer_status.py"          # 数据/训练状态体检
python3 "<SKILL_DIR>/scripts/trainer_status.py" --build  # 生成待标注样本
```

## 专属 Skill 包

- `shengxing-distill-route` — 离线蒸馏训练/评估
- `shengxing-ai-trainer` — 本 Skill
- 知识库：`team_knowledge_base.md`
