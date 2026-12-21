---
name: shengxing-voice-check
description: 声行语音体验体检。检查语音路由、ASR/TTS 成功率与延迟、音频设备错误、唤醒词日志。当用户说语音体检、测语音、TTS/ASR 检查、语音卡顿、听不清时触发。
---

# 语音体验体检 Voice Check

## 职责

- **语音路由探活** — 通过 OpenAPI 检查 `/api/voice/*`（asr/synthesize/voices 等）是否注册
- **语音指标统计** — `voice_metrics` 近期成功率、平均/95 分位延迟、失败 kind 分布
- **音频异常扫描** — crash.log 中音频设备被劫持、TTS 超时等关键词
- **体验建议** — 针对延迟高/失败多的 kind 给出排查方向

## 运行

```bash
python3 "<SKILL_DIR>/scripts/voice_check.py"
```

报告写入 `%APPDATA%\声行\voice_report.md`。

## 边界

- 只读体检，不改代码、不重启、不操作音频设备
- 发现问题派给后端（ASR/TTS）或前端（麦克风/口型）

## 专属 Skill 包

- `shengxing-voice-check` — 本 Skill
- `shengxing-asr-diagnose` — 识别差/幻听深度诊断
- 知识库：`team_knowledge_base.md`
