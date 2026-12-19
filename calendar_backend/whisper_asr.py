"""faster-whisper 本地高精度语音识别后端。

接口与 local_asr.recognize_audio 完全一致：audio_bytes -> AsrResult。
- 输入前端 WAV（16kHz/16bit/单声道），经 _to_pcm 提取 PCM；
- 转 numpy float32 直接推理，绕过 PyAV（规避 av 19 的 metadata_errors 兼容问题）；
- 输出繁体时自动转简体（zhconv），下游 LLM/规则解析不受影响；
- 模型优先读本地打包目录（离线），不存在则回退 HF 自动下载/缓存（dev）。
"""

import os
import queue
import re
import threading
from contextlib import contextmanager
from typing import Optional

import numpy as np
from loguru import logger

from cloud_asr import AsrResult, _to_pcm
from config import (
    MODELS_DIR,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_HOTWORDS,
    WHISPER_INITIAL_PROMPT,
    WHISPER_LANGUAGE,
    WHISPER_MODEL_PATH,
    WHISPER_POOL_ACQUIRE_TIMEOUT,
    WHISPER_POOL_SIZE,
    WHISPER_CPU_THREADS,
)
# 注意：whisper 不接 webrtc_clean_pcm 预处理——WebRTC 降噪会轻微削波，
# 反而拖累对前端敏感的 whisper；whisper 自带稳健特征提取，直接喂原始 PCM。
# webrtc 预处理仅用于较弱的 vosk 后端（见 local_asr.py）。

# 内置默认热词表：常见城市 + 日程/出行高频词。
# 精简在 ~150 token 以内（超过会让 whisper 忽略提示），按场景可在 .env 用 WHISPER_HOTWORDS 覆盖。
# 注意：不含唤醒词「小伴」——唤醒词由前端 KWS 消费，若放进热词/前缀会偏置模型，
# 导致「小伴」碎片漏进指令识别结果（用户反馈的「小伴 小伴小伴」即与此有关）。
_DEFAULT_HOTWORDS = (
    "北京 上海 广州 深圳 杭州 武汉 成都 重庆 西安 南京 天津 苏州 "
    "提醒 日程 会议 闹钟 明天 今天 后天 早上 下午 晚上 上午 中午 "
    "火车 高铁 机票 航班 订票 导航 天气 "
    # 只放实体/领域词，不放“打开QQ/开始录屏”等完整动作短语。
    # 2026-12-14 实测完整命令热词与用户声音相互强化，输出循环为
    # “打开QQ 录屏 开始录屏……”；动作词由语言模型与确定性解析负责。
    "微信 QQ 录屏 屏幕录制 我说完了"
)
# 解码前缀提示：只给领域风格与标点引导，不给具体可执行指令。
# 之前的「提醒我明天上午十点去北京开会。今天北京天气怎么样？」是条完整指令，
# 当音频听不清时模型会照抄/改写它，生成假日程（实测 PT10 噪声 seg5 被听成
# 「明天下午十点去北京开会。」并绕过幻觉过滤）。中性化后仍保留领域词偏置，
# 城市等专名的抗误听由 hotwords 负责，不再用指令句做种子。
_DEFAULT_INITIAL_PROMPT = "中文语音指令，涉及日程、提醒、天气、导航、出行、查询。"

_MODEL = None
_LOAD_LOCK = threading.Lock()

# 多槽位模型池：槽位懒加载，空闲队列保证同一实例同时只服务一个请求。
_POOL_SIZE = WHISPER_POOL_SIZE
_POOL_LOCKS = [threading.Lock() for _ in range(_POOL_SIZE)]
_POOL_MODELS = [None] * _POOL_SIZE
_POOL_FREE_SLOTS: "queue.Queue[int]" = queue.Queue()
for _i in range(_POOL_SIZE):
    _POOL_FREE_SLOTS.put(_i)
_POOL_LOCAL = threading.local()

# ── 幻觉/静音防线（均可用环境变量关闭或调阈值）─────────────────────
# Silero VAD：长音频未检出人声时直接返回，避免把十几秒环境噪声送进模型。
_VAD_ENABLED = os.getenv("WHISPER_VAD_GUARD", "1") == "1"
# 0.6：实测可拒绝 PT10 耳机的周期噪声，而 -34dBFS 小声语音、SNR 0dB 语音仍完整检出。
_VAD_THRESHOLD = float(os.getenv("WHISPER_VAD_THRESHOLD", "0.6"))
_VAD_MIN_SPEECH_MS = int(os.getenv("WHISPER_VAD_MIN_SPEECH_MS", "250"))
_VAD_MIN_SILENCE_MS = int(os.getenv("WHISPER_VAD_MIN_SILENCE_MS", "500"))
_VAD_PAD_MS = int(os.getenv("WHISPER_VAD_PAD_MS", "300"))
# 短于此长度的音频不做「无人声直接拒绝」，防止极短指令被 VAD 误杀。
_VAD_MIN_AUDIO_S = float(os.getenv("WHISPER_VAD_MIN_AUDIO_S", "0.8"))
# 预检未运行/异常时走 model.transcribe 内置 VAD，把同一组阈值显式传下去。
# 否则内置 VAD 会用 faster-whisper 默认值（0.5 / 2000ms），与上面的预检
# （0.6 / 500ms）不一致：同一段音频在两条路径上切分不同，识别结果也不一致。
_VAD_PARAMETERS = {
    "threshold": _VAD_THRESHOLD,
    "min_speech_duration_ms": _VAD_MIN_SPEECH_MS,
    "min_silence_duration_ms": _VAD_MIN_SILENCE_MS,
    "speech_pad_ms": _VAD_PAD_MS,
}
# no_speech_prob 过滤：faster-whisper 内置规则还要求 avg_logprob < -1.0，
# 导致 nsp=0.87、alp=-0.73 的噪声假指令（甚至照抄提示词）被保留。
_NSP_REJECT = float(os.getenv("WHISPER_NSP_REJECT", "0.6"))
_NSP_SUSPECT = float(os.getenv("WHISPER_NSP_SUSPECT", "0.35"))
_ALP_LOW = float(os.getenv("WHISPER_ALP_LOW", "-0.9"))
# 视频片尾常见的「点赞、订阅、转发、打赏」模板有时 avg_logprob 很高，
# 不能只靠低 logprob 拦截。必须同时满足 nsp 可疑和足够多的媒体引导动作；
# 单个正常提醒（如“给主播打赏”“提醒我点赞并转发”）不在此列。
_MEDIA_CTA_WORDS = ("点赞", "订阅", "转发", "分享", "打赏", "投币", "收藏")
_MEDIA_CTA_MARKERS = ("不吝", "支持", "栏目", "频道", "观看", "谢谢观看")
_MEDIA_CTA_COMMAND_RE = re.compile(
    r"提醒|帮我|给我|记得|明天|今天|后天|日程|会议|安排|天气|打开|关闭|导航"
)
# 听不清时模型会复述/改写 initial_prompt。仅在「模型对语音不自信」（nsp 可疑）
# 且输出与 prompt 共享连续 ≥ 该长度的片段时才拒绝，避免误伤真实指令
# （如用户真的说到 prompt 里的领域词，nsp 低时不拦）。
_PROMPT_ECHO_MIN_CHARS = int(os.getenv("WHISPER_PROMPT_ECHO_MIN", "6"))
# 噪声会让模型重复标点并触发 5 档温度重试（实测 0.9s 音频可耗 ~180s）。
# 指令场景固定 temperature=0，不重试；并限制单次生成 token，封死病态循环。
_TEMPERATURE = float(os.getenv("WHISPER_TEMPERATURE", "0"))
# 128 是绝对上限；短音频再按时长收紧。实测正常中文指令约 3–6 token/s，
# 用 10 token/s + 12 token 余量、下限 24，既不会截断正常指令，
# 也能把 1s 左右噪声的病态输出限制在 24 token（原来可生成 128 token）。
_MAX_NEW_TOKENS = int(os.getenv("WHISPER_MAX_NEW_TOKENS", "128")) or None
_TOKENS_PER_AUDIO_SEC = float(os.getenv("WHISPER_TOKENS_PER_SEC", "10"))
_MIN_NEW_TOKENS = int(os.getenv("WHISPER_MIN_NEW_TOKENS", "24"))
# 外部 VAD 偶尔会把短指令的第一个字截掉，导致整句变成高 nsp 幻觉。
# 首轮所有分段都被拒绝时，用未裁剪原音频复核一次；仍走完全相同的过滤规则。
# 仅当 VAD 确实裁掉了至少 0.2s 音频时才重试，避免无意义地重复解码。
_RAW_RESCUE_ENABLED = os.getenv("WHISPER_RAW_RESCUE", "1") == "1"
_RAW_RESCUE_MIN_TRIMMED_S = float(os.getenv("WHISPER_RAW_RESCUE_MIN_TRIMMED", "0.2"))
# 长音频完整复核会让识别耗时翻倍；短指令才是 VAD 截头的高风险场景。
_RAW_RESCUE_MAX_AUDIO_S = float(os.getenv("WHISPER_RAW_RESCUE_MAX_AUDIO", "10"))
_SAMPLE_RATE = 16000
# 只剩标点/空白/重复语气词的结果视为无有效指令。
_PUNCT_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def _decode_token_limit(audio_s: float):
    """按送入模型的音频时长限制单段生成 token 数；配置为 0 时不限制。"""
    if _MAX_NEW_TOKENS is None:
        return None
    wanted = int(audio_s * _TOKENS_PER_AUDIO_SEC) + 12
    return max(1, min(_MAX_NEW_TOKENS, max(_MIN_NEW_TOKENS, wanted)))


def _pcm_stats(audio: np.ndarray) -> dict:
    """时长 / 峰值 / 噪声底（10 分位帧）/ 语音帧占比，仅用于诊断日志。"""
    if audio.size == 0:
        return {"dur_s": 0.0, "peak_db": -99.0, "noise_db": -99.0, "active_ratio": 0.0}
    frame = int(_SAMPLE_RATE * 0.02)
    n_frames = audio.size // frame
    if n_frames <= 0:
        rms = float(np.sqrt(np.mean(audio * audio) + 1e-12))
        return {
            "dur_s": round(audio.size / _SAMPLE_RATE, 2),
            "peak_db": round(float(20 * np.log10(np.max(np.abs(audio)) + 1e-9)), 1),
            "noise_db": round(float(20 * np.log10(rms + 1e-9)), 1),
            "active_ratio": 1.0 if rms > 0.01 else 0.0,
        }
    frames = audio[: n_frames * frame].reshape(n_frames, frame)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    noise_db = float(np.percentile(db, 10))
    return {
        "dur_s": round(audio.size / _SAMPLE_RATE, 2),
        "peak_db": round(float(20 * np.log10(np.max(np.abs(audio)) + 1e-9)), 1),
        "noise_db": round(float(noise_db), 1),
        "active_ratio": round(float(np.mean(db > noise_db + 10)), 2),
    }


def _trim_by_vad(audio: np.ndarray):
    """用 Silero VAD 检测人声段并裁剪。

    返回 (裁剪后音频, 语音总时长秒, 是否检测到语音, 时间戳)。
    未启用/检测失败时返回原音频与 detected=None，由调用方走原链路。
    """
    if not _VAD_ENABLED or audio.size < int(_SAMPLE_RATE * 0.2):
        return audio, 0.0, None, []
    try:
        from faster_whisper.vad import get_speech_timestamps

        timestamps = get_speech_timestamps(
            audio,
            sampling_rate=_SAMPLE_RATE,
            threshold=_VAD_THRESHOLD,
            min_speech_duration_ms=_VAD_MIN_SPEECH_MS,
            min_silence_duration_ms=_VAD_MIN_SILENCE_MS,
            speech_pad_ms=_VAD_PAD_MS,
        )
    except Exception as e:
        logger.warning(f"VAD 预检失败，跳过裁剪: {e}")
        return audio, 0.0, None, []

    speech_s = sum(max(0, t["end"] - t["start"]) for t in timestamps) / _SAMPLE_RATE
    if not timestamps:
        return audio, 0.0, False, []

    # 只合并重叠/几乎相邻的区间。不能用大间隔把碎段链式连起来：
    # 否则环境噪声每隔几秒触发一次 VAD，会把几十秒噪声重新拼回音频。
    merged = [[timestamps[0]["start"], timestamps[0]["end"]]]
    for t in timestamps[1:]:
        if t["start"] - merged[-1][1] <= int(_SAMPLE_RATE * 0.15):
            merged[-1][1] = max(merged[-1][1], t["end"])
        else:
            merged.append([t["start"], t["end"]])

    chunks = []
    gap = np.zeros(int(_SAMPLE_RATE * 0.25), dtype=audio.dtype)
    for start, end in merged:
        start = max(0, start)
        end = min(audio.size, end)
        if end > start:
            if chunks:
                chunks.append(gap)   # 不把两句直接拼接，避免声学上粘成一个词
            chunks.append(audio[start:end])
    trimmed = np.concatenate(chunks) if chunks else audio
    return trimmed, speech_s, True, timestamps


_WAKE_WORD_VARIANTS = (
    "小伴儿", "小小伴", "小爱同学", "你好小伴", "小范范",
    "小伴", "小半", "小版", "小范", "小贩", "小艾", "小爱",
)
_CONFIRM_WORDS = {
    "对", "对对", "是", "是的", "嗯", "嗯嗯", "好", "好好", "好的",
    "行", "行行", "可以", "没错", "正确", "确认", "不", "不是",
    "没有", "不对", "错了", "否",
}
_CLAUSE_SPLIT_RE = re.compile(r"[，。！？、,.!?~～…﹑;；\n]+")

# 结束短语是录音控制信号，判断“剩下的内容是否只是噪声单字”前先剥离。
_FINISH_PHRASE_RE = re.compile(
    r"(?:我说完了|我输完了|我讲完了|说完了|讲完了|就这些吧|就这些|"
    r"没有别的了|没别的了|好了就这样|就这样吧|就这样)"
    r"[\s，。！？、,.!?~～…﹑;；:：\"'“”‘’()（）\[\]【】_-]*$"
)
# 单字回答/控制词有明确语义，不能按“无效单字”误杀。
_VALID_SINGLE_CHAR_COMMANDS = {
    "对", "是", "嗯", "好", "行", "不", "否", "停", "删", "改",
    "开", "关", "查", "读", "去", "听", "确认",
}


def _is_invalid_short_asr_text(text: str) -> bool:
    """丢弃纯符号，以及去掉结束短语后只剩无意义单个汉字的结果。

    真实事故：智谱把环境声识别为 ``#``，又把用户的“确认”识别为
    ``天，我说完了``；前端剥离结束语后会把“天”当成用户消息发给 Agent。
    这里只拦单个非常用指令汉字，不拦截正常短句、数字或拉丁字母。
    """
    raw = (text or "").strip()
    if not raw:
        return False
    core = _FINISH_PHRASE_RE.sub("", raw)
    norm = _PUNCT_RE.sub("", core)
    if not norm:
        return True
    if (
        len(norm) == 1
        and "\u4e00" <= norm <= "\u9fff"
        and norm not in _VALID_SINGLE_CHAR_COMMANDS
    ):
        return True
    return False


def _is_repeated_wake_or_short(text: str) -> bool:
    """拦截只有唤醒词，或同一短句被标点隔开重复的识别结果。

    实测噪声会生成「小范﹑小范…」「没机会哦，没机会哦」。这些文本即使
    avg_logprob 较高也不是可执行指令；正常指令中出现唤醒词+内容时不匹配。
    """
    norm = _PUNCT_RE.sub("", text or "")
    if not norm:
        return False
    for word in _WAKE_WORD_VARIANTS:
        if norm == word:
            return True
        if norm.startswith(word) and len(norm) > len(word):
            rest = norm[len(word):]
            if len(rest) % len(word) == 0 and rest == word * (len(rest) // len(word)):
                return True
    raw = (text or "").strip()
    if len(raw) > 80:
        return False
    parts = [
        re.sub(r"[\s\"'“”‘’]+", "", p).lower()
        for p in _CLAUSE_SPLIT_RE.split(raw)
        if re.sub(r"[\s\"'“”‘’]+", "", p)
    ]
    if not (2 <= len(parts) <= 8):
        return False
    if any(not (2 <= len(p) <= 16) for p in parts):
        return False
    if all(p in _CONFIRM_WORDS for p in parts):
        return False
    return all(p == parts[0] for p in parts)


def _is_degenerate_repetition(text: str, min_run_chars: int = 24) -> bool:
    """拦截弱音频上 Whisper 的病态循环重复。

    真实样本包括「本来就是 本来就是 …」「早上 早上 …」
    「日程、提醒 日程、提醒 …」。这类输出即使 no_speech_prob 低、
    avg_logprob 高也不能进入意图解析，否则会被当成超长日程标题。
    正常叠词（谢谢、慢慢、一点点）远达不到连续重复字数门槛。
    """
    compact = _PUNCT_RE.sub("", text or "").lower()
    n = len(compact)
    if n < min_run_chars:
        return False
    for i in range(n):
        for period in range(1, 13):
            if i + period * 2 > n:
                break
            unit = compact[i:i + period]
            count = 1
            j = i + period
            while j + period <= n and compact[j:j + period] == unit:
                count += 1
                j += period
            if count * period >= min_run_chars:
                return True
    return False


def _is_hallucination(text: str, no_speech_prob: float, avg_logprob: float) -> bool:
    """判定单个分段是否为噪声幻觉/空指令。

    - nsp 高：模型自己都认为这不是语音；
    - nsp 可疑且解码置信度低：双重证据才拒绝，避免误伤小声/口音；
    - 无有效字符（标点、语气符号）：没有可执行内容；
    - 纯唤醒词/重复短句：没有可执行意图，高置信度也丢弃。
    """
    if not text:
        return True
    if not _PUNCT_RE.sub("", text):
        return True
    if _is_invalid_short_asr_text(text):
        return True
    if _is_repeated_wake_or_short(text) or _is_degenerate_repetition(text):
        return True
    nsp = float(no_speech_prob or 0.0)
    alp = float(avg_logprob if avg_logprob is not None else 0.0)
    if nsp >= _NSP_REJECT:
        return True
    if nsp >= _NSP_SUSPECT:
        cta_hits = sum(word in text for word in _MEDIA_CTA_WORDS)
        looks_like_command = bool(_MEDIA_CTA_COMMAND_RE.search(text))
        has_media_marker = any(marker in text for marker in _MEDIA_CTA_MARKERS)
        # 实测样本：“请不吝点赞、订阅、转发、打赏支持明镜与点点栏目。”
        # nsp=0.486、alp=-0.347，高置信度也仍是视频片尾幻觉。
        if not looks_like_command and (cta_hits >= 3 or (cta_hits >= 2 and has_media_marker)):
            return True
        if alp <= _ALP_LOW:
            return True
    return False


def _longest_common_substring(a: str, b: str) -> int:
    """两字符串最长公共子串长度（按字符）。用于检测输出是否复述了 prompt。"""
    if not a or not b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _is_prompt_echo(text: str, prompt: str, no_speech_prob: float) -> bool:
    """检测「听不清时模型照抄/改写 initial_prompt」的复述幻觉。

    双重证据才拒绝，避免误伤真实指令：
    - nsp 必须可疑（模型自己都不太确定这是语音）；模型自信时不拦，
      即使用户真的说到了 prompt 里的领域词也放行；
    - 输出与 prompt 在去掉标点/空白后，存在连续 ≥ _PROMPT_ECHO_MIN_CHARS
      个字符的公共片段（单字/两字词如「北京」不构成触发）。
    """
    if not text or not prompt:
        return False
    if float(no_speech_prob or 0.0) < _NSP_SUSPECT:
        return False
    norm_text = _PUNCT_RE.sub("", text)
    norm_prompt = _PUNCT_RE.sub("", prompt)
    if not norm_text or not norm_prompt:
        return False
    return _longest_common_substring(norm_text, norm_prompt) >= _PROMPT_ECHO_MIN_CHARS


def _resolve_model_ref() -> str:
    """选最优可用的本地模型：medium（更准）优先，其次配置的 small。

    必须目录内存在 model.bin 才算完整（避免下载中途切换导致加载失败 →
    回退到会崩溃的大 vosk）。都不完整时返回 "small"，让 faster-whisper 走 HF 下载/缓存。
    """
    medium = os.path.join(MODELS_DIR, "faster-whisper-medium")
    for cand in (medium, WHISPER_MODEL_PATH):
        if cand and os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "model.bin")):
            return cand
    return "small"


def _create_model():
    from faster_whisper import WhisperModel

    model_ref = _resolve_model_ref()

    # model.bin 完整性预检 —— 损坏文件会让 CTranslate2 native loader segfault
    # （Python except 接不住 native signal，进程直接退）。
    if os.path.isdir(model_ref):
        bin_path = os.path.join(model_ref, "model.bin")
        try:
            size = os.path.getsize(bin_path)
            if size < 1024 * 1024:  # <1MB 不可能是完整模型（small 至少 ~150MB）
                raise RuntimeError(f"model.bin 过小 ({size} bytes)，可能已损坏")
            logger.info(f"model.bin size={size/1024/1024:.0f}MB 预检通过")
        except OSError as e:
            raise RuntimeError(f"model.bin 不可访问 {bin_path}: {e}") from e

    kwargs = {"device": WHISPER_DEVICE, "compute_type": WHISPER_COMPUTE_TYPE}
    if WHISPER_CPU_THREADS > 0:
        kwargs["cpu_threads"] = WHISPER_CPU_THREADS
    logger.info(
        f"加载 faster-whisper 模型: {model_ref} "
        f"({WHISPER_DEVICE}/{WHISPER_COMPUTE_TYPE}, cpu_threads={WHISPER_CPU_THREADS or 'default'})"
    )
    try:
        model = WhisperModel(model_ref, **kwargs)
    except Exception as e:
        # native segfault 这里跑不到（进程直接退），但能接住：
        # - model.bin 真正损坏但 size 过了预检（CTranslate2 抛 ImportError/ValueError）
        # - device/compute_type 组合非法
        # - OOM
        logger.error(f"WhisperModel 加载失败: {e}")
        # 清 _POOL_MODELS / _MODEL 的 None 保持未加载态，下次重试
        global _MODEL
        _MODEL = None
        for i in range(_POOL_SIZE):
            _POOL_MODELS[i] = None
        raise
    logger.info("faster-whisper 模型加载完成")
    return model


def _get_model():
    """获取模型：池化时取当前线程绑定的槽位，否则加载进程内单例。

    保持无参签名，兼容预热调用与测试中的 monkeypatch 注入。
    """
    global _MODEL
    if _POOL_SIZE > 1:
        slot = getattr(_POOL_LOCAL, "slot", 0)
        return _get_pool_model(slot)
    if _MODEL is None:
        with _LOAD_LOCK:
            if _MODEL is None:
                _MODEL = _create_model()
    return _MODEL


def _get_pool_model(slot: int):
    if _POOL_MODELS[slot] is None:
        with _POOL_LOCKS[slot]:
            if _POOL_MODELS[slot] is None:
                logger.info(f"加载 whisper 模型池槽位 {slot + 1}/{_POOL_SIZE}")
                _POOL_MODELS[slot] = _create_model()
    return _POOL_MODELS[slot]


@contextmanager
def _borrow_model():
    """独占一个模型槽位；池耗尽超时则抛错，由上层回退 vosk。"""
    if _POOL_SIZE <= 1:
        yield _get_model()
        return

    try:
        slot = _POOL_FREE_SLOTS.get(timeout=WHISPER_POOL_ACQUIRE_TIMEOUT)
    except queue.Empty as exc:
        raise TimeoutError(
            f"whisper 模型池忙：{WHISPER_POOL_SIZE} 个槽位等待超过 "
            f"{WHISPER_POOL_ACQUIRE_TIMEOUT:.0f}s"
        ) from exc
    try:
        # 线程本地绑定槽位，并以无参 _get_model() 保持测试 monkeypatch 入口。
        previous = getattr(_POOL_LOCAL, "slot", None)
        _POOL_LOCAL.slot = slot
        try:
            yield _get_model()
        finally:
            if previous is None:
                try:
                    del _POOL_LOCAL.slot
                except AttributeError:
                    pass
            else:
                _POOL_LOCAL.slot = previous
    finally:
        _POOL_FREE_SLOTS.put(slot)


def get_model_pool_status() -> dict:
    """供排障/状态接口查看池大小和已加载槽位数。"""
    return {
        "size": _POOL_SIZE,
        "loaded": sum(1 for m in _POOL_MODELS if m is not None) if _POOL_SIZE > 1 else (1 if _MODEL is not None else 0),
        "cpu_threads": WHISPER_CPU_THREADS,
        "acquire_timeout_sec": WHISPER_POOL_ACQUIRE_TIMEOUT,
    }


def _to_simplified(text: str) -> str:
    """繁体转简体；失败原样返回。"""
    if not text:
        return text
    try:
        from zhconv import convert
        return convert(text, "zh-cn")
    except Exception:
        return text


def _empty_result(reason: str, stats: dict, speech_s: float = 0.0) -> AsrResult:
    logger.info(
        f"ASR(whisper) 拦截: reason={reason} speech={speech_s:.1f}s "
        f"stats={stats} -> text=''"
    )
    return AsrResult(text="", confidence=0.0, raw_text="")


def _decode_once(model, audio: np.ndarray, *, hotwords: str, initial_prompt: str,
                 vad_detected: Optional[bool]):
    """执行一次解码并应用与线上一致的分段防线。"""
    try:
        segs, info = model.transcribe(
            audio,
            language=WHISPER_LANGUAGE,
            beam_size=5,
            temperature=_TEMPERATURE,
            max_new_tokens=_decode_token_limit(audio.size / _SAMPLE_RATE),
            # 预检成功时已在模型外裁剪，避免重复 VAD；预检未运行/异常时保留内置 VAD。
            vad_filter=vad_detected is None,
            vad_parameters=_VAD_PARAMETERS,   # 与预检同一组阈值，避免两条路径行为不一致
            condition_on_previous_text=False,  # 短句不串台、减少幻觉
            initial_prompt=initial_prompt,     # 解码前缀：引导领域用词/标点
            hotwords=hotwords,                 # 领域词加权，beam search 偏向这些词
        )
    except Exception as e:
        # native segfault 跑不到这里（进程直接退），但能接住 PyAV/ffmpeg Python 层异常、
        # 模型 OOM、ONNXRuntime Tensor 尺寸不合法等 Python-level 错误，防止后端硬崩。
        logger.error(f"whisper transcribe 失败: {e} audio_shape={audio.shape} audio_dtype={audio.dtype}")
        raise
    segs = list(segs)
    kept = []
    rejected = []
    for s in segs:
        seg_text = (s.text or "").strip()
        nsp = float(getattr(s, "no_speech_prob", 0.0) or 0.0)
        alp = float(getattr(s, "avg_logprob", 0.0) or 0.0)
        if _is_hallucination(seg_text, nsp, alp):
            rejected.append((seg_text, round(nsp, 2), round(alp, 2), "hallucination"))
        elif _is_prompt_echo(seg_text, initial_prompt, nsp):
            rejected.append((seg_text, round(nsp, 2), round(alp, 2), "prompt_echo"))
        else:
            kept.append(s)
    if rejected:
        logger.info(f"ASR(whisper) 丢弃疑似幻觉分段: {rejected}")
    return kept, info


def _result_from_kept(kept, info, *, speech_s: float) -> AsrResult:
    text = "".join(s.text for s in kept).strip()
    text = _to_simplified(text)
    if _is_repeated_wake_or_short(text) or _is_degenerate_repetition(text):
        logger.info(f"ASR(whisper) 合并结果无有效指令，丢弃: {text!r}")
        return AsrResult(text="", confidence=0.0, raw_text=text)
    avg_logprob = sum(float(s.avg_logprob) for s in kept) / len(kept)
    confidence = float(np.clip(np.exp(avg_logprob), 0.0, 1.0))
    lang_prob = float(getattr(info, "language_probability", 0.0) or 0.0)
    logger.info(
        f"faster-whisper 识别结果：{text!r}  confidence={confidence:.2f}  "
        f"lang_prob={lang_prob:.2f} speech={speech_s:.1f}s"
    )
    return AsrResult(text=text, confidence=confidence, raw_text=text)


def recognize_audio(audio_bytes: bytes) -> AsrResult:
    """本地 whisper 识别：音频字节 → 文本。"""
    pcm = _to_pcm(audio_bytes)
    audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    stats = _pcm_stats(audio)
    logger.info(
        f"ASR(whisper) 诊断: audio={len(audio_bytes)}B pcm={len(pcm)}B {stats}"
    )

    # 防线 1：VAD 预检 + 裁剪。长音频无人声直接返回，不加载模型；
    # 短音频（<0.8s）不拒绝，避免极短指令被 VAD 误杀。
    original_s = audio.size / _SAMPLE_RATE
    original_audio = audio
    audio, speech_s, vad_detected, _ = _trim_by_vad(audio)
    if vad_detected is False and original_s >= _VAD_MIN_AUDIO_S:
        return _empty_result("no_speech_vad", stats)
    if vad_detected:
        logger.info(
            f"ASR(whisper) VAD 裁剪: speech={speech_s:.1f}s "
            f"audio={original_s:.1f}s -> {audio.size / _SAMPLE_RATE:.1f}s"
        )

    # 热词偏置 + 前缀提示：减少专名误听（小伴→小半、北京→武汉）。
    # 留空（WHISPER_HOTWORDS=""）时用内置领域词表，避免每次都传重复内容。
    hotwords = WHISPER_HOTWORDS.strip() or _DEFAULT_HOTWORDS
    initial_prompt = WHISPER_INITIAL_PROMPT.strip() or _DEFAULT_INITIAL_PROMPT
    with _borrow_model() as model:
        kept, info = _decode_once(
            model, audio, hotwords=hotwords, initial_prompt=initial_prompt,
            vad_detected=vad_detected,
        )

        # 首轮全被拦截时，VAD 裁掉的原始头尾可能正好包含短句的关键字。
        # 例如真人「打开微信」在裁剪音频上变成订阅频道幻觉，原音频却能正确识别。
        # 只补做一次原音频解码，不降低 nsp/alp 阈值，也不接受提示词复述。
        trimmed_s = max(0.0, original_s - audio.size / _SAMPLE_RATE)
        if (not kept and _RAW_RESCUE_ENABLED and vad_detected is True
                and original_s <= _RAW_RESCUE_MAX_AUDIO_S
                and trimmed_s >= _RAW_RESCUE_MIN_TRIMMED_S):
            logger.info(
                f"ASR(whisper) 原音频复核: trimmed={trimmed_s:.1f}s "
                f"speech={speech_s:.1f}s"
            )
            raw_kept, raw_info = _decode_once(
                model, original_audio, hotwords=hotwords,
                initial_prompt=initial_prompt, vad_detected=False,
            )
            if raw_kept:
                kept, info = raw_kept, raw_info

    if not kept:
        return _empty_result("all_segments_rejected", stats, speech_s)
    return _result_from_kept(kept, info, speech_s=speech_s)
