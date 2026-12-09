"""agent/session_store.py —— 会话级上下文（如用户实时定位），跨工具共享。

定位由前端 navigator.geolocation 采集，随每条聊天消息传给后端，
后端按 session_id 存内存。地图工具（附近搜索 / 导航起点）从此读取。
"""
from typing import Dict, Any, Optional

_LOCATIONS: Dict[str, Dict[str, Any]] = {}
# 用户语音校正锚定的精确位置（说"我在XX"时设置），优先级高于前端 IP 定位，
# 直到用户重新锚定或清空会话。解决桌面端无 GPS、IP 定位只到区级的问题。
_PINNED: Dict[str, Dict[str, Any]] = {}


def set_session_location(session_id: str, lat: float, lon: float,
                         address: str = "") -> None:
    if session_id:
        _LOCATIONS[session_id] = {"lat": float(lat), "lon": float(lon),
                                  "address": address or ""}


def pin_session_location(session_id: str, lat: float, lon: float,
                         address: str = "", city: str = "") -> None:
    """锚定精确位置：用户说「我在XX」时调用，优先级高于前端定位。"""
    if session_id:
        _PINNED[session_id] = {"lat": float(lat), "lon": float(lon),
                               "address": address or "", "city": city or "",
                               "pinned": True}


def get_session_location(session_id: str) -> Optional[Dict[str, Any]]:
    if not session_id:
        return None
    # 锚定位置优先；没有锚定才用前端传来的定位
    return _PINNED.get(session_id) or _LOCATIONS.get(session_id)


def is_location_pinned(session_id: str) -> bool:
    return bool(session_id and session_id in _PINNED)


def clear_session(session_id: str) -> None:
    _LOCATIONS.pop(session_id, None)
    _PINNED.pop(session_id, None)
