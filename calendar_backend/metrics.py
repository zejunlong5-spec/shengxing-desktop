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

_START_TS = time.time()


def _asr_configured() -> bool:
    """当前语音后端是否可用（本地模型存在 / 云端密钥齐全）。"""
    if os.getenv("ASR_BACKEND", "vosk") == "aliyun":
        return bool(
            os.getenv("ALI_NLS_APP_KEY")
            and os.getenv("ALIBABA_ACCESS_KEY_ID")
            and os.getenv("ALIBABA_ACCESS_KEY_SECRET")
        )
    try:
        from config import VOSK_MODEL_PATH
        return os.path.isdir(VOSK_MODEL_PATH)
    except Exception:
        return False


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
            "llm_configured": bool(os.getenv("ANTHROPIC_API_KEY")),
            "asr_backend": os.getenv("ASR_BACKEND", "vosk"),
            "asr_configured": _asr_configured(),
        },
    }
