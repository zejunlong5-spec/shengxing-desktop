"""参赛成果量化统计。

- record_voice_metric：语音识别全链路埋点（供 /api/stats/overview 汇总）
- get_overview_stats：日程数据、语音能力、系统规模三类指标

统计失败不影响主业务，所有写入均做异常兜底。
"""

import os
import time
from datetime import date, datetime, timedelta

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("metrics")

from db import DB_PATH, get_db

try:
    # 在模块加载时完成 agent.llm 的可选导入（其内部可能加载 .env），
    # 避免首次查询状态时才发生配置加载副作用。运行时仍调用同一注册表函数。
    from agent import llm as _agent_llm
except Exception:
    _agent_llm = None

_START_TS = time.time()

# 与 agent.llm 注册表对应的直接环境变量兜底；不要把未接入的
# ANTHROPIC_API_KEY / OPENAI_API_KEY 当成当前 Agent 可用的供应商。
_LLM_KEY_ENVS = (
    "ZHIPU_API_KEY",
    "DEEPSEEK_API_KEY",
    "QWEN_API_KEY",
    "DASHSCOPE_API_KEY",
)
_ALIYUN_ASR_KEY_ENVS = (
    "ALI_NLS_APP_KEY",
    "ALIBABA_ACCESS_KEY_ID",
    "ALIBABA_ACCESS_KEY_SECRET",
)


def _env_has_value(name: str) -> bool:
    return bool((os.getenv(name) or "").strip())


def _llm_configured() -> bool:
    """任一受支持的云端 LLM 是否有非空凭据；只查配置，不访问网络。"""
    if _agent_llm is not None:
        try:
            if _agent_llm.list_available_providers():
                return True
        except Exception:
            # 注册表异常不应让状态接口失败；下面继续直接检查凭据。
            pass
    return any(_env_has_value(name) for name in _LLM_KEY_ENVS)


def _asr_backend() -> str:
    """返回 asr_service 实际会选择的主后端名称。"""
    try:
        import config

        default_backend = getattr(config, "ASR_BACKEND", "funasr")
    except Exception:
        default_backend = "funasr"
    backend = (os.getenv("ASR_BACKEND") or default_backend or "funasr").strip()
    # asr_service 对 funasr/whisper/aliyun 特判，其余值都走 local_asr(vosk)。
    return backend if backend in {"funasr", "whisper", "vosk", "aliyun"} else "vosk"


def _asr_model_paths() -> tuple[str, str, str]:
    """读取当前 Vosk/Whisper 路径；环境变量优先于 config 的导入期常量。"""
    import config

    vosk_path = (
        (os.getenv("VOSK_MODEL_PATH") or "").strip()
        or getattr(config, "VOSK_MODEL_PATH", "")
    )
    whisper_path = (
        (os.getenv("WHISPER_MODEL_PATH") or "").strip()
        or getattr(config, "WHISPER_MODEL_PATH", "")
    )
    models_dir = getattr(config, "MODELS_DIR", "")
    medium_path = os.path.join(models_dir, "faster-whisper-medium") if models_dir else ""
    return vosk_path, whisper_path, medium_path


def _vosk_configured(vosk_path: str) -> bool:
    return bool(vosk_path and os.path.isdir(vosk_path))


def _whisper_configured(whisper_path: str, medium_path: str) -> bool:
    """本地 Whisper 模型目录是否完整（与 whisper_asr 一样要求 model.bin）。"""
    for path in (medium_path, whisper_path):
        if path and os.path.isdir(path) and os.path.isfile(os.path.join(path, "model.bin")):
            return True
    return False


def _aliyun_configured() -> bool:
    return all(_env_has_value(name) for name in _ALIYUN_ASR_KEY_ENVS)


def _funasr_configured() -> bool:
    """SenseVoice 可执行文件与 GGUF 模型/ VAD 是否齐全（与 funasr_asr 路径一致）。"""
    base = os.path.dirname(os.path.abspath(__file__))
    rt = os.path.join(base, "funasr_runtime")
    return all(os.path.isfile(p) for p in (
        os.path.join(rt, "bin", "llama-funasr-sensevoice.exe"),
        os.path.join(rt, "models", "sensevoice-small-q8.gguf"),
        os.path.join(rt, "models", "fsmn-vad.gguf"),
    ))


def _asr_status() -> tuple[str, bool]:
    """返回主后端及统一识别入口是否有可用后端（含 Whisper/Vosk 自动回退）。"""
    backend = _asr_backend()
    try:
        vosk_path, whisper_path, medium_path = _asr_model_paths()
        vosk_ok = _vosk_configured(vosk_path)
        whisper_ok = _whisper_configured(whisper_path, medium_path)
    except Exception:
        vosk_ok = whisper_ok = False

    if backend == "funasr":
        primary_ok = _funasr_configured()
        fallback_ok = whisper_ok or vosk_ok
    elif backend == "whisper":
        primary_ok = whisper_ok
        fallback_ok = vosk_ok
    elif backend == "aliyun":
        primary_ok = _aliyun_configured()
        fallback_ok = vosk_ok
    else:
        primary_ok = vosk_ok
        fallback_ok = False

    return backend, bool(primary_ok or fallback_ok)


def _asr_configured() -> bool:
    """保留旧辅助函数入口：当前主后端或其 Vosk 回退是否已配置。"""
    return _asr_status()[1]


def record_voice_metric(
    kind: str,
    *,
    intent: str = None,
    action: str = None,
    method: str = None,
    confidence: float = None,
    latency_ms: float = 0,
    success: bool = True,
) -> None:
    """写入一条语音请求指标。"""
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO voice_metrics "
                "(kind, intent, action, method, confidence, latency_ms, success) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (kind, intent, action, method, confidence,
                 int(latency_ms or 0), 1 if success else 0),
            )
    except Exception as e:
        logger.warning(f"记录语音指标失败（不影响业务）: {e}")


def _scalar(conn, sql: str, args=()) -> float:
    row = conn.execute(sql, args).fetchone()
    return (row[0] if row and row[0] is not None else 0)


def get_overview_stats() -> dict:
    """汇总参赛展示页所需的实时指标。"""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    month_prefix = today.strftime("%Y-%m")

    with get_db() as conn:
        events_total = _scalar(conn, "SELECT COUNT(*) FROM events")
        events_today = _scalar(conn, "SELECT COUNT(*) FROM events WHERE event_date=?", (today.isoformat(),))
        events_week = _scalar(conn, "SELECT COUNT(*) FROM events WHERE event_date>=?", (week_start.isoformat(),))
        events_month = _scalar(conn, "SELECT COUNT(*) FROM events WHERE event_date LIKE ?", (f"{month_prefix}%",))

        voice_total = _scalar(conn, "SELECT COUNT(*) FROM voice_metrics")
        voice_success = _scalar(conn, "SELECT COUNT(*) FROM voice_metrics WHERE success=1")
        avg_latency = _scalar(conn, "SELECT AVG(latency_ms) FROM voice_metrics WHERE success=1")
        avg_confidence = _scalar(
            conn,
            "SELECT AVG(confidence) FROM voice_metrics WHERE success=1 AND confidence IS NOT NULL",
        )
        llm_count = _scalar(conn, "SELECT COUNT(*) FROM voice_metrics WHERE success=1 AND method='llm'")
        rule_count = _scalar(conn, "SELECT COUNT(*) FROM voice_metrics WHERE success=1 AND method='rule'")

        intent_rows = conn.execute(
            "SELECT COALESCE(intent, 'unknown') AS intent, COUNT(*) AS count "
            "FROM voice_metrics WHERE success=1 GROUP BY intent ORDER BY count DESC"
        ).fetchall()
        by_intent = [{"intent": r["intent"], "count": r["count"]} for r in intent_rows]

        daily = []
        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)
            count = _scalar(
                conn,
                "SELECT COUNT(*) FROM voice_metrics WHERE success=1 AND date(created_at)=?",
                (day.isoformat(),),
            )
            daily.append({"date": day.strftime("%m-%d"), "count": count})

        stations_total = _scalar(conn, "SELECT COUNT(*) FROM stations")

    db_size_kb = round(os.path.getsize(DB_PATH) / 1024, 1) if os.path.exists(DB_PATH) else 0
    success_rate = round(voice_success / voice_total * 100, 1) if voice_total else 0.0
    asr_backend, asr_configured = _asr_status()

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "events": {
            "total": events_total,
            "today": events_today,
            "this_week": events_week,
            "this_month": events_month,
        },
        "voice": {
            "total": voice_total,
            "success": voice_success,
            "success_rate": success_rate,
            "avg_latency_ms": round(avg_latency),
            "avg_confidence": round(avg_confidence, 2),
            "llm_count": llm_count,
            "rule_count": rule_count,
            "by_intent": by_intent,
            "daily": daily,
        },
        "system": {
            "stations": stations_total,
            "db_size_kb": db_size_kb,
            "uptime_seconds": int(time.time() - _START_TS),
            "llm_configured": _llm_configured(),
            "asr_backend": asr_backend,
            "asr_configured": asr_configured,
        },
    }
