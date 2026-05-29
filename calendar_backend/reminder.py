"""
后台提醒线程。

设计决策：
- broadcast 函数通过 set_broadcast() 由 main.py 注入，
  避免与 routes/sse.py 之间产生循环导入。
- pyttsx3 引擎单例化，只初始化一次，减少开销。
- mark_reminded 在 broadcast 之前执行，防止广播失败时重复提醒。
"""

import threading
import time as time_module
from typing import Callable, Optional
from loguru import logger
from crud import get_pending_reminders, mark_reminded

_broadcast_fn: Optional[Callable] = None
_tts_engine = None


def set_broadcast(fn: Callable):
    global _broadcast_fn
    _broadcast_fn = fn


def _get_tts():
    global _tts_engine
    if _tts_engine is None:
        try:
            import pyttsx3
            _tts_engine = pyttsx3.init()
            _tts_engine.setProperty("rate", 150)
        except Exception as e:
            logger.warning(f"TTS 初始化失败（语音提醒不可用）: {e}")
    return _tts_engine


def _notify_tts(title: str):
    engine = _get_tts()
    if not engine:
        return
    try:
        engine.say(f"提醒您：{title}")
        engine.runAndWait()
    except Exception as e:
        logger.warning(f"TTS 播报失败: {e}")


def _tick():
    events = get_pending_reminders()
    for event in events:
        eid = event["id"]
        try:
            mark_reminded(eid)                      # 先标记，防重复
            if _broadcast_fn:
                _broadcast_fn({"type": "reminder", "event": event})
            _notify_tts(event["title"])
            logger.info(f"提醒已触发 [{eid}] {event['title']}")
        except Exception as e:
            logger.error(f"处理提醒 [{eid}] 失败: {e}")


def start_reminder_loop(interval: int = 30):
    def loop():
        logger.info(f"提醒线程启动，扫描间隔 {interval}s")
        while True:
            try:
                _tick()
            except Exception as e:
                logger.error(f"提醒扫描异常: {e}")
            time_module.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="reminder").start()
