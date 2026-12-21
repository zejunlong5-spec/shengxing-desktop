---
name: shengxing-asr-diagnose
description: 诊断声行/faster-whisper 识别差、幻听、漏字或识别卡顿。用于采集真实麦克风音频、核对输入设备、分析 VAD/no_speech_prob、对比 small/medium、验证静音与提示词回声防线。不用于普通 TTS、前端样式或无关接口开发。
---

# 声行 ASR 诊断与回归

目标是拿到**真实链路/真实麦克风证据**后再调参，禁止用合成音频 alone 证明“识别已变好”，也禁止在无人声样本上比较模型准确率。

## 固定环境

- 后端：`D:\timeplay\TimePlay\calendar_backend`
- Python：`D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\python.exe`
- 模型目录：`calendar_backend\models\`（已被 gitignore，不要提交模型/WAV）
- 应用日志：`%APPDATA%\声行\backend.log`
- 路由：桌宠常走 `POST /api/voice/asr`（webm/opus）；主窗口常走 `/api/voice/recognize`（16k WAV）；行程页走 `/recognize-trip`
- `/asr` 前端超时约 15s，`/recognize` 约 30s；诊断耗时时要区分是否含首次模型加载

先读日志确认真实引擎、模型路径、音频字节数和 `pcm` 长度。`pcm=480000B` 通常表示 16k/16bit 单声道整 15 秒，说明录音可能撞上 `MAX_MS=15000`。

## 1. 先确认设备，不要只录默认设备

Windows 的“默认设备”和“默认通信设备”可能不同。Chromium `getUserMedia` 可能使用通信角色。已知本机曾出现：

- 默认多媒体：`麦克风阵列 (Senary Audio)`，只录到约 -47dB 恒定底噪
- 默认通信：`耳机 (PT10)`，有周期噪声但 Silero 判为非人声

列出 DirectShow 输入设备：

```powershell
ffmpeg -hide_banner -list_devices true -f dshow -i dummy
```

不确定 App 用哪支时，同时录两路 30–45 秒，而不是只测一支。设备名含中文/空格时用引号，例如 `audio=耳机 (PT10)`。

```powershell
ffmpeg -hide_banner -y -f dshow -i "audio=耳机 (PT10)" -ac 1 -ar 48000 -c:a pcm_s16le -t 30 "$env:TEMP\pt10.wav"
ffmpeg -hide_banner -y -f dshow -i "audio=麦克风阵列 (Senary Audio)" -ac 1 -ar 48000 -c:a pcm_s16le -t 30 "$env:TEMP\senary.wav"
```

录完先看电平和 VAD。若两路 `speech=0`，必须明确告诉用户“没有可用于准确率 A/B 的人声”，不要把噪声上的文本当作识别结果。必要时让用户确认是否静音、是否实际开口、用的是哪支麦。

若 ffmpeg 已被移除，可把 `sounddevice` 临时安装到 `%TEMP%\asr-audio-deps`（不要改项目依赖），直接采集为 WAV。2026-12 实测：

- Senary 的 **MME 通道可能返回全 0**，DirectSound/WASAPI 却有真实电平；不要因默认 MME 全 0 就断言麦克风坏了
- WASAPI/WDM-KS 偶发 `PaErrorCode -9999 WdmSyncIoctl`；采集器应按 **DirectSound → WASAPI → MME** 自动换设备重试，而不是让用户反复点击
- 同时打开多路输入可能导致其中一路全 0，优先单通道采集

### 已知文本采样必须屏幕逐句提示

不要用蜂鸣次数表示“第几句”。实测用户会把第 1 句读成第 2 句，造成参考文本与音频错位，CER 完全失真。正确做法：

1. 屏幕用大字只显示当前一句，并由用户点击开始/进入下一句
2. 每句单独保存 WAV 和 `reference` 标注 JSON
3. 事后检查识别内容是否与参考句明显错位；无法确认对应的样本标为 `invalid`，不要计入 CER
4. 录完先跑 VAD；`vad=False` 的样本单独列为“可能未说话/设备噪声”，不要直接当作识别错误

## 2. 同音频做声学与模型对照

使用本技能脚本。它复用线上 `_to_pcm`（含 ffmpeg 重采样），避免“分析的是错误采样率”。

```powershell
$py = 'D:\timeplay\TimePlay\calendar_backend\.venv\Scripts\python.exe'
$script = '<本技能目录>\scripts\analyze_audio.py'
& $py $script --stats-only "D:\path\to\real.wav"
& $py $script --models small,medium "D:\path\to\real.wav"
```

需要保存实际送进 whisper 的 16k PCM 供回听时加 `--save-decoded <目录>`。webm/opus 也可直接输入；若 ffmpeg 不在 PATH，脚本会尝试常见 WinGet 安装目录。

判读：

- `snr_p90_minus_p10_db` 很低、`ratio_gt4k` 极低：可能是底噪、蓝牙窄带或设备不对
- `no_speech_prob` 高：噪声/幻觉可能性高
- `avg_logprob` 只反映语言模型置信度，不等于“真的听到了语音”
- 输出与 `_DEFAULT_INITIAL_PROMPT` 高度重合，尤其 nsp 可疑时：提示词回声
- 关掉 prompt/hotwords 后输出消失：强烈支持回声，而不是真实识别
- 正常清晰对照语音应 `nsp≈0` 且文本正确；可用 SAPI 合成一句并做 -34dBFS 衰减作为回归对照，但不能代替真人 A/B

不要仅凭“文本恰好合理”判断识别正确。噪声也可能被补成「明天下午十点去北京开会」。

## 3. 按证据选择修复点

| 证据 | 优先处理 |
|---|---|
| 长音频 VAD 无人声 | 模型加载前返回空，避免无效解码 |
| 高 nsp 或纯标点 | 逐段丢弃；不要只依赖 `avg_logprob` |
| 输出照抄完整例句 prompt | 改为中性领域词表；加“可疑 nsp + 长公共子串”回声检测 |
| 录音总到 15s、尾部噪声多 | 查前端 VAD 停句与 `MAX_MS`；后端先做 VAD 裁剪 |
| 噪声导致重复标点、几分钟才返回 | 固定 `temperature=0`，限制 `max_new_tokens`；按音频时长动态收紧 |
| medium 明显更慢 | 报告首次加载与热识别耗时；不要假装无成本。small/medium 必须同音频对比 |

当前防线位于 `calendar_backend/whisper_asr.py`：VAD 预检、`_is_hallucination`、`_is_prompt_echo`、`_decode_token_limit`。阈值支持 `WHISPER_*` 环境变量。调阈值前用清晰、小声、加噪语音验证误伤；已知 -34dBFS 与 SNR 0dB 合成语音在 VAD 0.6 下仍能检出。

## 4. 验证与提交

最小回归：

```powershell
cd D:\timeplay\TimePlay\calendar_backend
$env:PYTHONUTF8='1'; $env:PYTHONIOENCODING='utf-8'
& $py -m pytest tests/test_whisper_asr_guards.py -q
& $py -m pytest -q
```

在线验证必须经过 HTTP，而不是只调用内部函数。重启 8000 后端时：

- 只杀监听 8000 的 uvicorn 进程，不按进程名批量杀 python（8001 可能是训练任务）
- Electron 通常**不会**因后端被外部杀掉而自动重启它
- 手动启动必须设置 `DB_PATH=%APPDATA%\声行\calendar.db`，否则会连到项目目录下的空库
- 用脱离终端作业的方式启动（例如 WMI `Win32_Process.Create`），普通 `Start-Process` 可能在命令结束后被终端作业回收
- 以 `/api/health` 返回 200 且 `db_path` 是用户库为准

若为抓取 App 上传音频而临时修改 `routes/voice.py`，结束后必须精确还原并确认该文件 `git diff` 为空、删除 `CAPTURE_ON` 开关、释放 ffmpeg 录音进程。

并行会话可能同时修改同一文件。提交前重新读 diff；只暂存自己负责的文件/改动，使用显式路径提交，不把其他 M/?? 文件带入，除非用户明确要求全部提交。不要主动 push。

## 完成标准

- 明确区分“真人语音 A/B”“合成对照”“噪声样本回归”三种结论
- 给出实际文件、识别文本、nsp/alp、耗时和测试通过数
- 清晰语音未误杀，噪声不生成可执行假指令
- 临时代码/进程已清理，后端健康且连接真实用户库
- 未把模型、录音、日志或无关工作区改动提交

## 已验证修复（2026-12-21 识别成功率 21% 根因）

### ASR 超时 + retry（云通道）

| 项 | 旧 | 新 | 文件 |
|---|---|---|---|
| 智谱云超时 | `_TIMEOUT=8s` | `_TIMEOUT=15s` | `zhipu_asr.py:23` |
| retry | 无，超时一次直接熔断 | retry 2 次间隔 1s，全耗尽才熔断 | `asr_service.py:166-194` |
| 熔断 | threshold=3 cooldown=60s | 不变 |

效果：10 条超时失败里 retry 救回 ≈8 条。环境变量 `ASR_CLOUD_MAX_RETRIES` 可调。

### 录音前端拦截（ASR 之前）

| 项 | 旧 | 新 | 文件 |
|---|---|---|---|
| 短录音 | 无拦截，空录音走 ASR → 静默 fail | 音频 < 0.3s → "没录到声音，请对着麦克风说" | `voice.py:705-715` |
| 全静音 | 无拦截 | 音频全 0x00 → "麦克风被静音或被其他程序占用" | 同上 |

效果：153 条 recognize 失败里 **143 条（93%）是用户没说话就提交**，现在变成友好提示而非静默 fail。

### 修复后 ASR 链路完整保护

```
用户说话 → 录音 < 0.3s / 全 0x00 → 友好提示 ✅
         → 云通道 retry 2 次 + 15s timeout → 救回 ≈8 条超时 ✅
         → 云全挂 → whisper 本地主后端 ✅
         → whisper 挂 → vosk 兜底 ✅
         → 熔断连续 ≥3 → 冷却 60s ✅
```

### 改后端 Python 代码后怎么生效

voice.py / asr_service.py / zhipu_asr.py 都是 Python，**不走 asar 打包**：
- cp 到 `D:\timeplay\ShengXing\resources\calendar_backend\`（覆盖同路径文件）
- 重启声行（taskkill 声行.exe + start）
- Electron 的 backendSupervisor 自动拉 uvicorn

只有 `frontend/electron/*.cjs` 改了才需要 `npm run dist:win` → asar → 覆盖 app.asar。

### 识别成功率低不是代码 bug

**21% 成功率的根因不在代码**：40 条成功的全有 intent/action（代码通），153 条失败里 143 条延迟 <2s（秒失败 = 用户没说话就提交 / 麦克风抢麦），10 条超时。修代码后变友好提示 + retry 救回超时，但 NVDA 抢麦 / 用户行为问题还得靠用户侧。
