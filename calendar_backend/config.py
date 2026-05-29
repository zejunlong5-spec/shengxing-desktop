"""
Centralized configuration constants.

Import from this module instead of hardcoding values across files.
All values can be overridden via environment variables for deployment flexibility.
"""

import os


# ── Whisper 模型降级链 ────────────────────────────────────────────
# (模型尺寸, 最低可接受置信度)
WHISPER_MODEL_CHAIN = [
    ("small", 0.65),
    ("base",  0.50),
    ("tiny",  0.0),      # 兜底，不设下限
]

# ── 置信度阈值 ────────────────────────────────────────────────────
HIGH_CONFIDENCE   = 0.65   # Proceed without user confirmation
MEDIUM_CONFIDENCE = 0.40   # Show confirmation dialog

# ── 音频预校验 ────────────────────────────────────────────────────
MIN_DURATION_MS   = int(os.getenv("AUDIO_MIN_DURATION_MS", "300"))
MAX_DURATION_MS   = int(os.getenv("AUDIO_MAX_DURATION_MS", "60000"))
SILENCE_THRESH_DB = int(os.getenv("AUDIO_SILENCE_THRESH_DB", "-50"))
MIN_NONSILENT_MS  = int(os.getenv("AUDIO_MIN_NONSILENT_MS", "250"))
MIN_SILENCE_LEN   = int(os.getenv("AUDIO_MIN_SILENCE_LEN", "100"))

# ── 提醒扫描 ──────────────────────────────────────────────────────
REMINDER_SCAN_INTERVAL = int(os.getenv("REMINDER_SCAN_INTERVAL", "30"))
REMINDER_SCAN_WINDOW   = int(os.getenv("REMINDER_SCAN_WINDOW", "90"))

# ── LLM ───────────────────────────────────────────────────────────
LLM_MODEL      = os.getenv("LLM_MODEL", "claude-sonnet-4-20250514")
LLM_TIMEOUT    = float(os.getenv("LLM_TIMEOUT", "30.0"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "512"))

# ── TTS ───────────────────────────────────────────────────────────
TTS_RATE = int(os.getenv("TTS_RATE", "150"))
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "sk-14d7d08875664813ac9316db03740724")
TTS_MODEL = os.getenv("TTS_MODEL", "qwen3-tts-flash")
TTS_VOICE = os.getenv("TTS_VOICE", "longxiaochun")      # 默认女声
TTS_FORMAT = os.getenv("TTS_FORMAT", "mp3")

# ── DB ────────────────────────────────────────────────────────────
DB_TIMEOUT = float(os.getenv("DB_TIMEOUT", "5.0"))

# ── CORS ──────────────────────────────────────────────────────────
_CORS_DEFAULT = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
CORS_ORIGINS = os.getenv("CORS_ORIGINS", _CORS_DEFAULT).split(",")
