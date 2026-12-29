"""
Centralized configuration constants.

Import from this module instead of hardcoding values across files.
All values can be overridden via environment variables for deployment flexibility.
"""

import os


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

# ── 语音识别 ──────────────────────────────────────────────────────
# 后端可选：funasr（SenseVoice 本地非自回归，默认：短句 0.7~1.9s、抗噪好）/
# whisper（高精度但 CPU 上 3s 语音要 6~7s，现作为回退）/ vosk（离线小模型，最后兜底）/ aliyun（在线）
# funasr 失败时 asr_service 先回退 whisper 再回退 vosk；设 ASR_BACKEND=whisper/vosk 可切回旧链路
ASR_BACKEND = os.getenv("ASR_BACKEND", "funasr")
MODELS_DIR = os.path.join(os.path.dirname(__file__), "models")
VOSK_MODEL_PATH = os.getenv(
    "VOSK_MODEL_PATH",
    os.path.join(MODELS_DIR, "vosk-model-small-cn-0.22"),
)
# faster-whisper：优先读本地打包模型（离线即用），目录不存在则回退 HF 自动下载（dev）
WHISPER_MODEL_PATH = os.getenv(
    "WHISPER_MODEL_PATH", os.path.join(MODELS_DIR, "faster-whisper-small")
)
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "zh")
# 模型池：每个槽位持有独立 WhisperModel，断网回退时可并行识别。
# 0/1 表示单例（兼容旧行为）；medium int8 每份额外占约 1.5GB 内存，按机器内存设置。
WHISPER_POOL_SIZE = max(1, int(os.getenv("WHISPER_POOL_SIZE", "2")))
# 单实例内部 CPU 线程数；0 表示 faster-whisper 默认（4）。
# 多槽位时适当调小，避免 N 个实例 × 4 线程过度争抢。
WHISPER_CPU_THREADS = max(0, int(os.getenv("WHISPER_CPU_THREADS", "0")))
# 池耗尽时最长等待秒数；超时抛错让上层回退 vosk，而不是无限排队。
WHISPER_POOL_ACQUIRE_TIMEOUT = float(os.getenv("WHISPER_POOL_ACQUIRE_TIMEOUT", "120"))
# 热词偏置：把领域词（唤醒词/城市名/日程词）喂给 beam search，减少专名误听
# （如「小伴→小半」「北京→武汉」）。空格分隔；留空则用 whisper_asr 内置默认词表。
WHISPER_HOTWORDS = os.getenv("WHISPER_HOTWORDS", "")
# 解码前缀提示：种子一段符合领域风格的文本，进一步引导用词与标点；留空用内置默认。
# 注意：超过 ~150 token 效果会下降，保持精简。
WHISPER_INITIAL_PROMPT = os.getenv("WHISPER_INITIAL_PROMPT", "")
# 在线 ASR（智谱）熔断器：连续失败达阈值后进入冷却，冷却期内跳过云通道直接走本地，
# 避免断网/云服务故障时每次识别都先等云超时。冷却到期放一个探测请求，成功即恢复，
# 失败则冷却加倍（封顶），联网恢复后自动切回。
ASR_CLOUD_CIRCUIT_BREAKER = os.getenv("ASR_CLOUD_CIRCUIT_BREAKER", "1") not in ("0", "false", "False", "no", "No")
ASR_CLOUD_FAILURE_THRESHOLD = int(os.getenv("ASR_CLOUD_FAILURE_THRESHOLD", "3"))
ASR_CLOUD_COOLDOWN_SEC = float(os.getenv("ASR_CLOUD_COOLDOWN_SEC", "60"))
ASR_CLOUD_MAX_COOLDOWN_SEC = float(os.getenv("ASR_CLOUD_MAX_COOLDOWN_SEC", "300"))

# ── 音频前端预处理 ────────────────────────────────────────────────
# WebRTC 降噪(NS)+自动增益(AGC)，ASR 前清洗 PCM；设 AUDIO_PREPROCESS=0 关闭
AUDIO_PREPROCESS = os.getenv("AUDIO_PREPROCESS", "1") == "1"

# ── TTS ───────────────────────────────────────────────────────────
TTS_RATE = int(os.getenv("TTS_RATE", "150"))
DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
TTS_MODEL = os.getenv("TTS_MODEL", "qwen3-tts-flash")
TTS_VOICE = os.getenv("TTS_VOICE", "Cherry")      # 默认女声（qwen3-tts 音色）
TTS_FORMAT = os.getenv("TTS_FORMAT", "mp3")   # edge-tts 输出 mp3

# ── DB ────────────────────────────────────────────────────────────
DB_TIMEOUT = float(os.getenv("DB_TIMEOUT", "5.0"))

# ── 机票查询（聚合数据 航班订票查询）─────────────────────────────
JUHE_FLIGHT_KEY = os.getenv("JUHE_FLIGHT_KEY", "")
# 机票查询结果缓存时长（秒），同航线同日期内复用，减少聚合 API 调用次数。
# 默认 10 分钟：票价和余票是会变的，评委现场查不能看到半天前的数据；
# 需要省钱可在 .env 用 FLIGHT_CACHE_TTL 调大。
FLIGHT_CACHE_TTL = int(os.getenv("FLIGHT_CACHE_TTL", "600"))

# ── 实时航班状态（飞常准 Aviation MCP）─────────────────────────────
# 申请：https://ai.variflight.com 注册（新用户送 50 元体验额度，5000 积分）→ 控制台「API Keys」创建密钥
# 不配置时 /api/flights/status 返回 configured=false 引导用户配置，不影响时刻表（飞猪）查询
VARIFLIGHT_API_KEY = os.getenv("VARIFLIGHT_API_KEY", "")
# 实时航班状态缓存时长（秒）。状态会变动（延误/登机口会更新），默认 10 分钟，兼顾新鲜度与积分消耗
FLIGHT_STATUS_CACHE_TTL = int(os.getenv("FLIGHT_STATUS_CACHE_TTL", "600"))

# ── 地图（高德 Web 服务 API）──────────────────────────────────────
# 免费申请：https://lbs.amap.com/ → 控制台 → 应用管理 → 创建 Key（服务平台选「Web服务」）
# 不配也能用：会自动降级到 OpenStreetMap Nominatim（免 key，但中国 POI 覆盖较弱）
AMAP_KEY = os.getenv("AMAP_KEY", "")

# ── CORS ──────────────────────────────────────────────────────────
_CORS_DEFAULT = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://[::1]:5173"
CORS_ORIGINS = os.getenv("CORS_ORIGINS", _CORS_DEFAULT).split(",")
