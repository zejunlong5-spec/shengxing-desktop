---
name: shengxing-vad-engine
description: 声行独立 Silero VAD 语音活动检测（Phase 5）。对任意音频判断是否有人声、返回毫秒级人声段与占比。此前 Silero VAD 只藏在 ASR 预检内部，现在可通过 /api/voice/vad/* 单独调用。当用户说 VAD、人声检测、静音判断、语音活动检测、Silero、测一段音频有没有人声时触发。
---

# 独立 Silero VAD 引擎（Phase 5）

## 能力

| 接口 | 说明 |
|---|---|
| `GET /api/voice/vad/status` | 引擎状态：available / engine / threshold / 采样率 / 阈值参数（不触发推理，毫秒级） |
| `POST /api/voice/vad/analyze` | multipart 上传音频 → 人声检测结果 |

返回结构：

```json
{
  "available": true,
  "detected": true,
  "audio_ms": 2000,
  "speech_ms": 2000,
  "speech_ratio": 1.0,
  "segments": [{"start_ms": 0, "end_ms": 2000}],
  "rejected": false,
  "error": null
}
```

## 判定规则

- `detected`：Silero VAD 是否检出人声段
- `rejected`：`detected=false` 且音频时长 ≥ `VAD_MIN_AUDIO_S`（默认 0.8s）
  → 长音频无人声可安全拒绝；**短音频（<0.8s）永不拒绝**，避免极短指令被误杀（与 whisper_asr 预检同一规则）

## 实现要点

- 复用 `faster_whisper.vad.get_speech_timestamps`（venv 已带 Silero ONNX 模型，**零新增依赖**，不需要 torch / silero-vad 包）
- 音频字节解码复用 `cloud_asr._to_pcm`（WAV 直提 / ffmpeg 兜底，统一 16kHz/16bit/单声道）
- 上传入口复用 `routes/voice.py::_validate_multipart`（空文件 400 / >50MB 413 / 非法 magic 415）
- 引擎不可用或推理异常 → 返回 `available=false, detected=null, error=...`，不抛 500

## 阈值环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `VAD_THRESHOLD` | 0.6 | 人声概率阈值 |
| `VAD_MIN_SPEECH_MS` | 250 | 最短人声段 |
| `VAD_MIN_SILENCE_MS` | 500 | 段间最短静音 |
| `VAD_PAD_MS` | 300 | 段前后补齐 |
| `VAD_MIN_AUDIO_S` | 0.8 | 短于此长度不做无人声拒绝 |

## 与 whisper_asr 的关系

`whisper_asr._trim_by_vad()` 仍走自己的预检逻辑（含裁剪合并），**未改动**。
本模块是**独立可调用**的 VAD 能力层，供前端、诊断脚本、功能验证师使用。

## 测试

```powershell
cd D:\timeplay\TimePlay\calendar_backend
.\.venv\Scripts\python.exe -m pytest tests\test_vad_service.py -q   # 7 passed
```

## 排障

| 症状 | 原因 | 处理 |
|---|---|---|
| `available=false` | faster_whisper.vad 导入失败 | 检查 venv 是否完整；`import faster_whisper` 测试 |
| 上传返回 415 | 音频头不在白名单（如纯 PCM 裸流） | 先封装成 WAV（RIFF 头） |
| 静音返回 rejected=false | 音频 < 0.8s | 设计如此（短音频豁免） |
| detected 误报 | 环境噪声像人声 | 调高 `VAD_THRESHOLD` 或用 `segments` 时长过滤 |
