"""
定时提醒（Day3 改进版）。

Day1 原版隐患：
  1. 进程休眠超过 90 秒窗口 → 事件【永久漏报】
  2. 重启后库里大量过期 reminded=0 事件 → 【一次性全炸历史通知】

Day3 修正（select_due 为纯函数，可脱离线程/数据库单测）：
  - "到点" = now >= 事件时间 - LEAD_SECONDS（允许略提前，避免轮询误差）
  - 到点且未提醒：
      · 迟到 ≤ STALE_SECONDS → 正常播报 + SSE 推送
      · 迟到 > STALE_SECONDS → 陈旧，静默标记 reminded=1，不打扰用户
  → "不漏报 + 不重复 + 不炸历史"同时满足

与 Day1 的衔接：
  - 保留 set_broadcast(fn) 注入风格（main.py 注入处零改动）
  - 新增 stop_reminder_loop() 供 FastAPI shutdown 优雅退出
  - 服务端 pyttsx3 降为本机演示可选项；web 端让用户真正听到靠前端 useSpeech
"""

import threading
from datetime import datetime
from typing import Callable, Optional, List, Dict, Any, Tuple

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("reminder")

# ── 常量 ──────────────────────────────────────────────────────────────────────
CHECK_INTERVAL = 30          # 轮询间隔（秒）
LEAD_SECONDS   = 30          # 允许提前触发的余量（弥补轮询误差）
STALE_SECONDS  = 5 * 60      # 迟到超过 5 分钟视为陈旧，静默处理

_FMT = "%Y-%m-%d %H:%M"

_broadcast_fn: Optional[Callable] = None
_tts_engine                       = None
_stop                             = threading.Event()


# ── 注入点（main.py 调用，零改动）────────────────────────────────────────────
def set_broadcast(fn: Callable):
    """由 main.py 注入 routes.sse.broadcast，解除循环导入。"""
    global _broadcast_fn
    _broadcast_fn = fn


# ── 核心纯函数：select_due ────────────────────────────────────────────────────
def select_due(
    rows: List[Dict[str, Any]],
    now: datetime,
    lead_seconds:  int = LEAD_SECONDS,
    stale_seconds: int = STALE_SECONDS,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    从候选事件（reminder=1 AND reminded=0）中挑出该处理的。

    返回 (to_notify, to_silence)：
        to_notify  : 到点且未过期 → 正常播报 + SSE 推送
        to_silence : 到点但已过期 → 仅静默标记，不打扰用户

    两者都要调用 mark_reminded(id)，只是 to_notify 额外推送。

    纯函数设计意义：
        - 逻辑可脱离线程/数据库，直接用假数据单测
        - 测试 select_due 无需启动 FastAPI 或真实数据库
    """
    to_notify: List[Dict[str, Any]] = []
    to_silence: List[Dict[str, Any]] = []

    for ev in rows:
        # 防御性过滤（上游应已过滤，这里再确认一次）
        if not ev.get("reminder", 1) or ev.get("reminded", 0):
            continue
        try:
            event_dt = datetime.strptime(
                f"{ev['event_date']} {ev['event_time']}", _FMT
            )
        except (ValueError, KeyError, TypeError):
            continue

        delta = (now - event_dt).total_seconds()   # > 0 表示已过点
        if delta < -lead_seconds:
            continue                                # 还没到（含提前余量），跳过
        if delta <= stale_seconds:
            to_notify.append(ev)
        else:
            to_silence.append(ev)                  # 过期太久，静默

    return to_notify, to_silence


# ── 可选的服务端 TTS（本机演示用，web 端以前端 useSpeech 为准）──────────────
def _get_tts():
    global _tts_engine
    if _tts_engine is None:
        try:
            import pyttsx3
            _tts_engine = pyttsx3.init()
            _tts_engine.setProperty("rate", 150)
        except Exception as e:
            logger.warning(f"服务端 TTS 不可用（web 端用浏览器播报）: {e}")
    return _tts_engine


def _notify_tts(title: str):
    engine = _get_tts()
    if not engine:
        return
    try:
        engine.say(f"提醒您：{title}")
        engine.runAndWait()
    except Exception as e:
        logger.warning(f"服务端 TTS 播报失败: {e}")


# ── 单轮扫描 ──────────────────────────────────────────────────────────────────
def _tick(now_fn: Callable[[], datetime] = datetime.now):
    """
    单次扫描：取全量候选 → select_due 决策 → 播报/静默。
    now_fn 可注入，便于单测时控制"当前时间"。
    """
    from crud import get_remindable_events, mark_reminded   # 惰性导入，单测不触发 db

    now  = now_fn()
    rows = get_remindable_events()
    to_notify, to_silence = select_due(rows, now)

    for ev in to_notify:
        eid = ev["id"]
        try:
            mark_reminded(eid)                        # 先标记，防重复推送
            if _broadcast_fn:
                _broadcast_fn({"type": "reminder", "event": ev})
            # 播报统一由前端 useSpeech 负责（edge-TTS，音色一致且与桌宠气泡联动）。
            # 不再调用服务端 pyttsx3——它会与前端形成两条声音重叠，影响体验。
            logger.info(
                f"提醒已触发 [{eid}] {ev['title']} "
                f"@ {ev['event_date']} {ev['event_time']}"
            )
        except Exception as e:
            logger.error(f"处理提醒 [{eid}] 失败: {e}")

    for ev in to_silence:
        try:
            mark_reminded(ev["id"])                   # 陈旧事件：仅静默标记
            logger.debug(
                f"陈旧事件静默标记 [{ev['id']}] {ev['title']} "
                f"@ {ev['event_date']} {ev['event_time']}"
            )
        except Exception as e:
            logger.error(f"静默标记 [{ev['id']}] 失败: {e}")


# ── 启停 ──────────────────────────────────────────────────────────────────────
def start_reminder_loop(interval: int = CHECK_INTERVAL,
                        now_fn: Callable[[], datetime] = datetime.now):
    """启动后台守护线程，每 interval 秒扫描一次。"""
    _stop.clear()

    def loop():
        logger.info(f"提醒线程启动，扫描间隔 {interval}s")
        while not _stop.is_set():
            try:
                _tick(now_fn)
            except Exception as e:
                logger.error(f"提醒扫描异常: {e}")
            _stop.wait(interval)          # 可被 stop 立即唤醒，不用等满 interval
        logger.info("提醒线程已退出")

    threading.Thread(target=loop, daemon=True, name="reminder").start()


def stop_reminder_loop():
    """供 FastAPI lifespan shutdown 调用，优雅退出后台线程。"""
    _stop.set()
