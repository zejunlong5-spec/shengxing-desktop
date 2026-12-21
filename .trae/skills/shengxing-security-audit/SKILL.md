---
name: shengxing-security-audit
description: 声行安全与隐私审计。扫描 API key 泄漏、敏感文件、Git 历史与远端推送风险、个人记忆数据边界。当用户说安全审计、密钥泄漏、隐私检查、推送前检查时触发。
---

# 安全与隐私审计 Security Audit

## 职责

- **密钥扫描** — 工作区/暂存区中疑似 API key（智谱、高德、OpenAI 风格 `sk-` 等）
- **敏感文件检查** — `.env`、`calendar.db`、`*.key` 是否被 git 跟踪
- **推送前检查** — 当前改动文件是否含密钥/个人数据，远端配置是否安全
- **隐私边界** — `user_memory` 等个人数据仅本地存储，不进入公开仓库

## 运行

```bash
python3 "<SKILL_DIR>/scripts/security_audit.py"
```

报告写入 `%APPDATA%\声行\security_report.md`。

## 边界

- 只读审计，不修改代码、不推送、不删文件
- 发现密钥泄漏：立即报告并建议轮换 key + 移出 git 历史
- 不打印完整密钥（只显示前后几位）

## 专属 Skill 包

- `shengxing-security-audit` — 本 Skill
- `integrate-api-key` — 接入 key 时配合使用
- 知识库：`team_knowledge_base.md`
