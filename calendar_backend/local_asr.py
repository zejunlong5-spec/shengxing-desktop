"""本地离线语音识别（Vosk）。

特点：
- 完全离线，不需要云服务与网络，适合现场演示；
- 首次识别时加载模型（约 1~2 秒），之后常驻内存；
- 输入为前端上传的音频字节，自动转为 16kHz 16bit 单声道 PCM。

模型目录默认：calendar_backend/models/vosk-model-small-cn-0.22
可通过环境变量 VOSK_MODEL_PATH 指定。
"""

import json
import os
import threading

from loguru import logger

from config import VOSK_MODEL_PATH
from cloud_asr import AsrResult, _to_pcm
from audio_preprocess import webrtc_clean_pcm

_MODEL = None
_MODEL_LOCK = threading.Lock()
_RECOG_LOCK = threading.Lock()   # Vosk 模型不支持并发识别，串行化保证稳定


def _get_model():
    """懒加载 Vosk 模型（进程内单例）。"""
    global _MODEL
    if _MODEL is None:
        with _MODEL_LOCK:
            if _MODEL is None:
                from vosk import Model, SetLogLevel

                if not os.path.isdir(VOSK_MODEL_PATH):
                    raise RuntimeError(
                        f"本地语音模型不存在：{VOSK_MODEL_PATH}，"
                        "请将 vosk-model-small-cn-0.22 放到 calendar_backend/models/ 下"
                    )
                SetLogLevel(-1)          # 关闭 Vosk 的调试日志
                logger.info(f"加载本地语音模型：{VOSK_MODEL_PATH}")
                _MODEL = Model(VOSK_MODEL_PATH)
                logger.info("本地语音模型加载完成")
    return _MODEL


def _pcm_diag(pcm: bytes) -> str:
    """诊断 PCM：样本数 + 峰值振幅，判断前端是否录到静音。"""
    import struct
    n = len(pcm) // 2
    if n == 0:
        return "samples=0 peak=0.0000 (EMPTY)"
    max_amp = 0
    step = max(1, n // 4000)   # 抽样，避免大音频太慢
    for i in range(0, n, step):
        v = abs(struct.unpack_from("<h", pcm, i * 2)[0])
        if v > max_amp:
            max_amp = v
    peak = max_amp / 32768.0
    tag = "SILENT" if peak < 0.01 else ("LOW" if peak < 0.05 else "OK")
    return f"samples={n} peak={peak:.4f} [{tag}]"


def _normalize_pcm(pcm: bytes, target_peak: float = 0.6) -> bytes:
    """峰值归一化：把音量太低的音频放大到 target_peak，提升 Vosk 识别率。

    - 原始音量已足够（peak≥0.55）→ 不动；
    - 接近静音（peak<0.012）→ 不放大，避免把环境噪声放大成假词；
    - 中间区间 → 线性放大并限幅，gain 上限 8 倍防噪声爆炸。
    输入/输出均为 16kHz 16bit 单声道小端 PCM（与 _to_pcm 一致）。
    """
    import struct
    n = len(pcm) // 2
    if n == 0:
        return pcm
    samples = struct.unpack(f"<{n}h", pcm)
    max_amp = 0
    for s in samples:
        a = s if s >= 0 else -s
        if a > max_amp:
            max_amp = a
    if max_amp == 0:
        return pcm
    current_peak = max_amp / 32768.0
    if current_peak >= 0.55 or current_peak < 0.012:
        return pcm
    gain = min(target_peak / current_peak, 8.0)
    out = bytearray(len(pcm))
    for i, s in enumerate(samples):
        v = int(s * gain)
        if v > 32767:
            v = 32767
        elif v < -32768:
            v = -32768
        struct.pack_into("<h", out, i * 2, v)
    return bytes(out)


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """本地离线识别：音频字节 → 文本。"""
    from vosk import KaldiRecognizer

    model = _get_model()
    pcm = _to_pcm(audio_bytes)
    pcm = webrtc_clean_pcm(pcm)   # WebRTC 降噪/AGC，提升嘈杂环境识别率
    logger.info(f"ASR 诊断: audio={len(audio_bytes)}B pcm={len(pcm)}B {_pcm_diag(pcm)}")
    pcm = _normalize_pcm(pcm)   # 低音量自动增益，提升识别率

    with _RECOG_LOCK:
        rec = KaldiRecognizer(model, 16000)
        rec.SetWords(True)
        chunk_size = 8000
        for i in range(0, len(pcm), chunk_size):
            rec.AcceptWaveform(pcm[i: i + chunk_size])
        result = json.loads(rec.FinalResult() or "{}")

    # 中文模型输出词之间带空格，处理成连续文本
    text = "".join((result.get("text") or "").split())
    words = result.get("result") or []
    if words:
        confidence = round(sum(w.get("conf", 0.0) for w in words) / len(words), 3)
    else:
        confidence = 1.0 if text else 0.0

    logger.info(f"本地语音识别结果：{text!r}  conf={confidence:.2f}")
    return AsrResult(text=text, confidence=confidence, raw_text=text)


_PARTIAL_MODEL = None
_PARTIAL_MODEL_LOCK = threading.Lock()
_PARTIAL_RECOG_LOCK = threading.Lock()   # 部分识别独立锁，不与主链路 vosk 回退互相阻塞


def _get_partial_model():
    """部分识别专用模型：固定用内置小模型。

    绕开可能被 VOSK_MODEL_PATH 环境变量指向的大模型——实测 vosk-model-cn-0.22
    在本机加载会原生崩溃（进程 exit -1）；生产主链路走 whisper 从不碰它所以没暴露。
    小模型 vosk-model-small-cn-0.22 加载 ~0.5s、稳定，识别「我说完了」等短语足够。
    """
    global _PARTIAL_MODEL
    if _PARTIAL_MODEL is None:
        with _PARTIAL_MODEL_LOCK:
            if _PARTIAL_MODEL is None:
                from vosk import Model, SetLogLevel
                small = os.path.join(
                    os.path.dirname(os.path.abspath(__file__)),
                    "models", "vosk-model-small-cn-0.22",
                )
                model_path = small if os.path.isdir(small) else VOSK_MODEL_PATH
                SetLogLevel(-1)
                logger.info(f"加载部分识别模型：{model_path}")
                _PARTIAL_MODEL = Model(model_path)
                logger.info("部分识别模型加载完成")
    return _PARTIAL_MODEL


# 结束短语专用语法。小模型词典按中文单字建图，不能直接写整词（会被忽略）。
# 除标准说法外，也收入本机真实出现过的误听，仅用于“停止录音”，最终命令仍由
# 前端严格规则清洗，不会把这些近似词从正文中随意删除。
_STOP_GRAMMAR = [
    "我 说 完 了", "说 完 了", "我 讲 完 了", "讲 完 了",
    "我 输 完 了", "我 吃 完 了", "不 吃 完 了",
    "我 是 晚 了", "我 是 完 了", "我 是 晚 样", "我 是 说 了",
    "我 说 话 呀", "我 说 完 了 呀", "我 输 完 了 呀", "我 好 了",
    "就 这 些", "就 这 些 吧", "没 别 的 了", "没 有 别 的 了",
    "好 了 就 这 样", "就 这 样 吧", "就 这 样", "可 以 了 就 这 些",
    "[unk]",
]


def _run_partial_recognizer(model, pcm: bytes, grammar=None) -> dict:
    from vosk import KaldiRecognizer

    rec = (
        KaldiRecognizer(model, 16000, json.dumps(grammar, ensure_ascii=False))
        if grammar is not None else KaldiRecognizer(model, 16000)
    )
    rec.SetWords(True)
    chunk_size = 8000
    for i in range(0, len(pcm), chunk_size):
        rec.AcceptWaveform(pcm[i: i + chunk_size])
    return json.loads(rec.Result() or "{}")


def _sensevoice_partial(audio_bytes: bytes):
    """录音中部分识别优先走内置 SenseVoice（准确率高、短句 0.6~1.0s）。

    不可用或失败返回 None，由调用方回退 Vosk 小模型；识别到空文本也返回 ""（不触发回退）。
    """
    try:
        import funasr_asr
        if not funasr_asr._check_available():
            return None
        result = funasr_asr.recognize_audio(audio_bytes)
        return (result.text or "").strip()
    except Exception as e:
        logger.debug(f"SenseVoice 部分识别不可用，回退 Vosk: {type(e).__name__}: {e}")
        return None


def recognize_partial(audio_bytes: bytes, with_stop_grammar: bool = False):
    """录音中途的部分识别。

    优先用 SenseVoice 做自由文本实况转写（准确率远高于 Vosk 小模型）；
    结束短语由前端停在状态机按文本末尾匹配。SenseVoice 不可用时回退 Vosk：
    默认返回普通文本字符串；with_stop_grammar=True 时返回：
      {"text": 普通识别, "stop_text": 专用语法候选, "stop_confidence": 平均置信度}
    普通 Vosk 自由识别会把「我说完了」听成「今天妻子说 / 我是晚了」，
    所以 Vosk 分支的结束短语另走限定语法；它只负责停录，不替代最终识别。
    """
    sense_text = _sensevoice_partial(audio_bytes)
    if sense_text is not None:
        if with_stop_grammar:
            return {"text": sense_text, "stop_text": "", "stop_confidence": 0.0}
        return sense_text

    model = _get_partial_model()
    pcm = _to_pcm(audio_bytes)
    pcm = webrtc_clean_pcm(pcm)
    pcm = _normalize_pcm(pcm)
    if not pcm:
        return {"text": "", "stop_text": "", "stop_confidence": 0.0} if with_stop_grammar else ""

    with _PARTIAL_RECOG_LOCK:
        result = _run_partial_recognizer(model, pcm)
        stop_result = (
            _run_partial_recognizer(model, pcm, _STOP_GRAMMAR)
            if with_stop_grammar else {}
        )

    text = "".join((result.get("text") or "").split())
    if not with_stop_grammar:
        return text

    stop_text = "".join((stop_result.get("text") or "").split())
    stop_words = stop_result.get("result") or []
    stop_conf = (
        sum(float(w.get("conf", 0.0) or 0.0) for w in stop_words) / len(stop_words)
        if stop_words else 0.0
    )
    return {
        "text": text,
        "stop_text": stop_text,
        "stop_confidence": round(stop_conf, 3),
    }
