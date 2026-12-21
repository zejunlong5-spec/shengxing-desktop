# vad_engine — 独立 Silero VAD 引擎（Phase 5）

## 背景

声行原本的 VAD 有两条线，但都**不可独立调用**：

| 位置 | 形态 | 用途 |
|---|---|---|
| `whisper_asr._trim_by_vad()` | Silero（faster-whisper 内置） | ASR 预检裁剪，内部函数 |
| `frontend/src/pet/energyVad.js` | 能量 VAD（RMS） | 前端录音停录判断 |

外部（前端、诊断脚本、功能验证师）想知道「这段音频里有没有人声」时没有接口。
Phase 5 把 Silero VAD 抽成独立服务模块 + HTTP 路由。

## 模块

`calendar_backend/vad_service.py`

| 函数 | 说明 |
|---|---|
| `get_vad_status()` | 引擎状态（不推理） |
| `analyze_audio(audio: np.ndarray)` | 16k float32 单声道 → 人声检测 |
| `analyze_bytes(audio_bytes)` | WAV/常见音频字节 → `_to_pcm` → 分析 |

返回字段：

```python
{
  "available": True,        # 引擎是否可用
  "detected": True,         # 是否检出人声（None=不可用/出错）
  "audio_ms": 2000,
  "speech_ms": 2000,
  "speech_ratio": 1.0,
  "segments": [{"start_ms": 0, "end_ms": 2000}],
  "rejected": False,        # detected=False 且时长 >= VAD_MIN_AUDIO_S
  "error": None,
}
```

## HTTP 路由（routes/voice.py）

- `GET /api/voice/vad/status`
- `POST /api/voice/vad/analyze`（multipart 字段名 `file`）

上传校验复用 `_validate_multipart`：空 400 / >50MB 413 / 非法 magic 415。

## 关键设计决策

1. **不引入新依赖**：直接用 `faster_whisper.vad.get_speech_timestamps`，
   venv 已带 Silero ONNX（`faster_whisper 1.2.1`，onnxruntime 已装，无 torch）。
2. **不碰 whisper_asr 预检**：`_trim_by_vad` 的裁剪/合并/原音频复核逻辑保持原样，
   零回归风险。
3. **短音频豁免**：与 whisper 预检同一规则——`< VAD_MIN_AUDIO_S`（0.8s）不因
   `detected=False` 标 `rejected`，避免极短指令被误杀。
4. **优雅降级**：引擎导入失败 / 推理抛异常 → `available=False` 或
   `detected=None + error`，路由永远返回结构化结果，不 500。
5. **阈值环境变量**：`VAD_THRESHOLD=0.6`、`VAD_MIN_SPEECH_MS=250`、
   `VAD_MIN_SILENCE_MS=500`、`VAD_PAD_MS=300`、`VAD_MIN_AUDIO_S=0.8`。

## 实测（2026-12-21）

- `GET /api/voice/vad/status` → `available=true, engine=silero-onnx (faster-whisper), threshold=0.6`
- 2s 静音 WAV → `detected=false, rejected=true`
- 0.4s 静音 WAV → `detected=false, rejected=false`
- 2s 合成谐波语音 → `detected=true, speech_ms=2000, segments=[0..2000]`
- 单元测试 `tests/test_vad_service.py` 7/7 通过
- `check_all.cjs --dry-run` 新增「Silero VAD 引擎」检查 ✅

## 常见问题

| 问题 | 原因 | 处理 |
|---|---|---|
| `available=false` | faster_whisper.vad 导入失败 | 检查 venv 依赖 |
| 415 未识别音频格式 | 上传了裸 PCM | 先包 WAV 头 |
| 噪声被当成语音 | 阈值偏低 | 调 `VAD_THRESHOLD` 或按 segments 时长过滤 |
| 与 whisper 预检行为不一致 | 两者独立配置 | 预检读 `WHISPER_VAD_*`，本模块读 `VAD_*` |
