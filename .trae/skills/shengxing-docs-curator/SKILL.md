---
name: shengxing-docs-curator
description: 声行文档与知识库管理员。检查 README、作品介绍页、申报书、解说文稿是否过时或夸大，核对文档与代码一致。当用户说文档检查、更新文档、介绍页、知识库校对时触发。
---

# 文档与知识库管理员 Docs Curator

## 职责

- **文档清点** — 列出工作区与项目内 md/docx 及更新时间
- **夸大/过时用语扫描** — "本地微调"（生产未用）、"国内首创"、"完整无障碍" 等
- **一致性提示** — 提醒申报书/介绍页与当前能力（function calling + 自动记忆提取）对齐
- **知识库维护** — 更新 `team_knowledge_base.md` 索引与待办

## 运行

```bash
python3 "<SKILL_DIR>/scripts/docs_audit.py"
```

报告写入 `%APPDATA%\声行\docs_report.md`。

## 边界

- 默认只读审计；改写文档需确认后走 patch_queue / 明确编辑
- 不夸大、不虚构功能

## 专属 Skill 包

- `shengxing-docs-curator` — 本 Skill
- `shengxing-knowledge-base` — Bug 速查知识库
- 知识库：`team_knowledge_base.md`
