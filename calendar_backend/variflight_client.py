# -*- coding: utf-8 -*-
"""飞常准（VariFlight）Aviation MCP 客户端 —— 声行桌宠后端实时航班状态数据源

直连飞常准官方 Aviation MCP（https://ai.variflight.com/servers/aviation/mcp），
标准 MCP JSON-RPC over HTTP，鉴权用请求头 X-API-Key。新用户注册即送 50 元体验额度
（1 积分 = 0.01 元，共 5000 积分），个人可申请、数据真实合规、不绕风控。

提供能力（对应 Aviation MCP 的 9 个工具中与「实时飞行追踪」相关的三个）：
  - search_flight_by_number  航班号 + 日期 → 航班详情（计划/实际起降时刻、状态、值机柜台、机型、飞机注册号）
  - get_realtime_location    飞机注册号 → 实时位置（经纬度 / 高度 / 航向 / 速度）
  - get_happiness_index      航班号 + 日期 → 准点率与舒适度
  - query_flight_status      一站式聚合：详情 +（可选）准点率 +（可选）实时位置，输出统一结构

Key 来自环境变量 VARIFLIGHT_API_KEY（见 config.py）。未配置时抛 VariflightConfigError，
由路由层转成友好提示，引导用户去 https://ai.variflight.com 注册拿 key（注册送 50 元）。

注意：MCP 工具返回的字段名以服务端为准，本模块做 best-effort 归一化，同时保留 raw
原始返回，确保绝不编造数据——归一化没覆盖到的字段，调用方可从 raw 读取真实值。
"""

from __future__ import annotations

import ast
import json
import threading
from typing import Any, Dict, List, Optional

import requests

try:
    from loguru import logger
except ImportError:  # pragma: no cover
    import logging
    logger = logging.getLogger("variflight")

from config import VARIFLIGHT_API_KEY

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
MCP_URL = "https://ai.variflight.com/servers/aviation/mcp"
_TIMEOUT = 25  # 秒；飞常准单次工具调用上限约 30s，留余量
_HEADERS = {
    "Content-Type": "application/json",
    # 飞常准强制要求 Accept 同时包含 application/json 和 text/event-stream；
    # 即使客户端只想要单次 JSON，也必须声明接受 SSE，否则服务端返回 406。
    # 若服务端真的回 SSE（text/event-stream），call_tool 会自动解析 data 行。
    "Accept": "application/json, text/event-stream",
}

# 积分单价（1 积分 = 0.01 元），用于估算消耗，仅作提示
_CREDIT_COST = {
    "searchFlightsByNumber": 50,
    "flightHappinessIndex": 25,
    "getRealtimeLocationByAnum": 10,
    "getTodayDate": 0,
}


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class VariflightError(Exception):
    """飞常准调用基础异常。"""


class VariflightConfigError(VariflightError):
    """未配置 API Key。"""


class VariflightAuthError(VariflightError):
    """鉴权失败（401 key 无效 / 403 余额不足或账号停用）。"""


class VariflightApiError(VariflightError):
    """工具执行返回错误（如参数错误、上游无数据）。"""


# ---------------------------------------------------------------------------
# 低层：MCP JSON-RPC 调用
# ---------------------------------------------------------------------------
_session = requests.Session()
_rpc_lock = threading.Lock()
_rpc_id = 0


def _next_id() -> int:
    global _rpc_id
    with _rpc_lock:
        _rpc_id += 1
        return _rpc_id


def _ensure_key() -> str:
    key = (VARIFLIGHT_API_KEY or "").strip()
    if not key:
        raise VariflightConfigError(
            "未配置 VARIFLIGHT_API_KEY。请前往 https://ai.variflight.com 注册"
            "（新用户送 50 元体验额度），在控制台「API Keys」创建密钥后写入后端 .env。"
        )
    return key


def _coerce_obj(text: str) -> Any:
    """把飞常准工具返回的文本转成 Python 对象。

    飞常准把结果塞在 MCP text 块里，是**带前缀的 Python repr 字符串**（单引号 / None），
    不是合法 JSON，例如：
      "Flight details: {'code': 200, 'data': [{'FlightNo': 'MU5102', ...}]}"
      "Flight happiness index: {'code': 200, 'data': [...]}"
    处理：去掉已知前缀 → 截取首个 { 或 [ 之后的内容 → 先 json.loads（双引号），
    失败再 ast.literal_eval（兼容单引号 / None / True）。两者都失败才原样返回字符串。
    """
    if not isinstance(text, str):
        return text
    s = text.strip()
    for prefix in (
        "Flight details:",
        "Flight happiness index:",
        "Realtime location:",
        "Today date:",
        "Flight realtime:",
    ):
        if s.startswith(prefix):
            s = s[len(prefix):].strip()
            break
    starts = [i for i in (s.find("{"), s.find("[")) if i >= 0]
    if not starts:
        return text
    s = s[min(starts):]
    for parser in (json.loads, ast.literal_eval):
        try:
            return parser(s)
        except (ValueError, SyntaxError):
            continue
    return text


def _parse_content(result: Dict[str, Any]) -> Any:
    """从 MCP tools/call 的 result 里取出工具真实返回（text 块拼接 → 解析为对象）。"""
    if result.get("isError"):
        # 协议层标记为错误
        text = _content_text(result)
        raise VariflightApiError(text or "飞常准工具返回错误（isError=true）")

    text = _content_text(result)
    if not text:
        return None

    # 工具执行失败时，飞常准返回以 "Error executing tool" 开头的文本（非协议错误）
    if text.startswith("Error executing tool"):
        raise VariflightApiError(text)

    return _coerce_obj(text)


def _content_text(result: Dict[str, Any]) -> str:
    content = result.get("content") or []
    parts: List[str] = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                t = block.get("text")
                if t:
                    parts.append(str(t))
    elif isinstance(content, str):
        parts.append(content)
    return "".join(parts)


def _parse_sse_body(text: str) -> Any:
    """解析 text/event-stream 响应：提取所有 data: 行拼接后当 JSON 解析。

    MCP over SSE 的事件格式为 ``data: <json>\\n\\n``；一次 tools/call 通常只回
    一个结果事件，这里把所有 data 行拼起来取 JSON（兼容多行折行的 data）。
    """
    data_lines: List[str] = []
    for line in text.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].strip())
    if not data_lines:
        raise VariflightError(f"飞常准 SSE 响应无 data 行：{text[:200]}")
    raw = "".join(data_lines)
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        raise VariflightError(f"飞常准 SSE 数据非 JSON：{raw[:200]}")


def call_tool(name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
    """调用一个 MCP 工具，返回解析后的结果（dict / list / str）。失败抛对应异常。"""
    key = _ensure_key()
    payload = {
        "jsonrpc": "2.0",
        "id": _next_id(),
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    }
    headers = dict(_HEADERS)
    headers["X-API-Key"] = key
    try:
        resp = _session.post(MCP_URL, json=payload, headers=headers, timeout=_TIMEOUT)
    except requests.RequestException as e:
        raise VariflightError(f"请求飞常准失败：{e}") from e

    status = resp.status_code
    if status == 401:
        raise VariflightAuthError("飞常准 API Key 无效或未携带（401），请到控制台核对密钥")
    if status == 403:
        detail = ""
        try:
            detail = resp.text[:200]
        except Exception:
            pass
        raise VariflightAuthError(
            f"飞常准余额不足或账号停用（403），请到控制台充值/检查。详情：{detail}"
        )
    if status >= 400:
        raise VariflightError(f"飞常准返回 HTTP {status}：{resp.text[:200]}")

    ctype = resp.headers.get("Content-Type", "")
    try:
        if "text/event-stream" in ctype:
            body = _parse_sse_body(resp.text)
        else:
            body = resp.json()
    except ValueError:
        raise VariflightError(f"飞常准返回非 JSON：{resp.text[:200]}")

    if "error" in body:
        err = body["error"]
        raise VariflightApiError(f"MCP 协议错误：{err}")

    result = body.get("result")
    if not isinstance(result, dict):
        raise VariflightError(f"飞常准返回缺少 result：{body}")

    return _parse_content(result)


# ---------------------------------------------------------------------------
# 工具封装
# ---------------------------------------------------------------------------
def search_flight_by_number(fnum: str, date: str, dep: str = "", arr: str = "") -> Any:
    """按航班号（含航司二字码，如 MU5102）+ 日期查航班详情。"""
    args: Dict[str, Any] = {"fnum": fnum, "date": date}
    if dep:
        args["dep"] = dep
    if arr:
        args["arr"] = arr
    return call_tool("searchFlightsByNumber", args)


def get_realtime_location(anum: str) -> Any:
    """按飞机注册号（机尾号，如 B2021）查实时位置。"""
    return call_tool("getRealtimeLocationByAnum", {"anum": anum})


def get_happiness_index(fnum: str, date: str, dep: str = "", arr: str = "") -> Any:
    """查指定航班的准点率与舒适度。"""
    args: Dict[str, Any] = {"fnum": fnum, "date": date}
    if dep:
        args["dep"] = dep
    if arr:
        args["arr"] = arr
    return call_tool("flightHappinessIndex", args)


# ---------------------------------------------------------------------------
# 归一化辅助：从上游返回里 best-effort 提取常见字段（绝不编造，取不到留空）
# ---------------------------------------------------------------------------
def _pick(d: Any, *keys: str) -> Any:
    """按候选 key 顺序在 dict 里取值，支持一层嵌套。"""
    if not isinstance(d, dict):
        return None
    for k in keys:
        if k in d and d[k] not in (None, "", []):
            return d[k]
    # 嵌套一层兜底
    for v in d.values():
        if isinstance(v, dict):
            got = _pick(v, *keys)
            if got not in (None, "", []):
                return got
    return None


def _as_list(x: Any) -> List[Any]:
    if isinstance(x, list):
        return x
    if x is None:
        return []
    return [x]


def _first_record(detail: Any) -> Optional[Dict[str, Any]]:
    """searchFlightsByNumber 可能返回 list 或 {flights:[...]} 或单条 dict，取第一条。"""
    if isinstance(detail, list) and detail:
        first = detail[0]
        return first if isinstance(first, dict) else None
    if isinstance(detail, dict):
        for k in ("flights", "flightList", "data", "result", "list"):
            v = detail.get(k)
            if isinstance(v, list) and v:
                return v[0] if isinstance(v[0], dict) else None
        return detail
    return None


def _normalize_detail(detail: Any) -> Dict[str, Any]:
    rec = _first_record(detail) or {}
    # 候选 key 同时覆盖通用名与飞常准真实字段名（首字母大写驼峰，如 FlightNo / FlightState）
    return {
        "flight_no": _pick(rec, "flightNo", "FlightNo", "flightNumber", "fnum", "flight_no"),
        "airline": _pick(rec, "airline", "FlightCompany", "airlineName", "airlineCn", "airlineAbbrev"),
        "dep": _pick(rec, "depAirport", "FlightDepcode", "dep", "depCode", "from"),
        "arr": _pick(rec, "arrAirport", "FlightArrcode", "arr", "arrCode", "to"),
        "dep_terminal": _pick(rec, "depTerminal", "FlightHTerminal", "fromTerminal", "depTerm"),
        "arr_terminal": _pick(rec, "arrTerminal", "FlightTerminal", "toTerminal", "arrTerm"),
        "scheduled_dep": _pick(rec, "scheduledDepTime", "FlightDeptimePlanDate", "planDepTime", "depTime"),
        "actual_dep": _pick(rec, "actualDepTime", "FlightDeptimeDate", "realDepTime", "VeryZhunReadyDeptimeDate"),
        "scheduled_arr": _pick(rec, "scheduledArrTime", "FlightArrtimePlanDate", "planArrTime", "arrTime"),
        "actual_arr": _pick(rec, "actualArrTime", "FlightArrtimeDate", "realArrTime", "VeryZhunReadyArrtimeDate"),
        "status": _pick(rec, "flightStatus", "FlightState", "AssistFlightState", "status", "statusText"),
        "checkin_counter": _pick(rec, "checkinCounter", "CheckinTable", "FirstClassCheckinTable", "counter"),
        "gate": _pick(rec, "gate", "BoardGate", "boardingGate", "depGate"),
        "aircraft_type": _pick(rec, "aircraftType", "generic", "ftype", "craft", "planeType", "aircraftModel"),
        "aircraft_number": _pick(
            rec, "aircraftNumber", "AircraftNumber", "anum", "tailNo", "aircraftRegistration", "planeNumber", "regNo"
        ),
    }


def _normalize_location(loc: Any) -> Optional[Dict[str, Any]]:
    rec = _first_record(loc) if not isinstance(loc, dict) else loc
    if not isinstance(rec, dict):
        return None
    out = {
        "latitude": _pick(rec, "latitude", "lat", "Latitude"),
        "longitude": _pick(rec, "longitude", "lon", "lng", "Longitude"),
        "altitude": _pick(rec, "altitude", "alt", "Altitude", "baroAltitude"),
        "heading": _pick(rec, "heading", "track", "Heading"),
        "ground_speed": _pick(rec, "groundSpeed", "speed", "velocity", "GroundSpeed"),
        "on_ground": _pick(rec, "onGround", "isGround", "onground"),
        "timestamp": _pick(rec, "timestamp", "time", "lastSeen", "updatedAt"),
    }
    # 至少要有经纬度才算有效位置
    if out["latitude"] in (None, "") or out["longitude"] in (None, ""):
        return None
    return out


def _normalize_punctuality(hp: Any) -> Dict[str, Any]:
    rec = _first_record(hp) or {}
    rate = _pick(rec, "onTimeRate", "OntimeRate", "ArrOntimeRate", "punctualityRate", "ontimeRate", "onTimePercent")
    return {
        "on_time_rate": rate,
        "aircraft_type": _pick(rec, "aircraftType", "FtypeDetail", "Generic", "planeType"),
        "seat": _pick(rec, "seat", "SeatSpace", "seatInfo"),
        "meal": _pick(rec, "meal", "Food", "mealInfo"),
        "baggage": _pick(rec, "baggage", "Luggage", "baggageInfo"),
        "entertainment": _pick(rec, "entertainment", "Media", "entertainmentInfo"),
    }


def _is_airborne(detail_norm: Dict[str, Any]) -> bool:
    """有实际起飞且无实际到达 → 大概率空中，适合查实时位置。"""
    return bool(detail_norm.get("actual_dep")) and not bool(detail_norm.get("actual_arr"))


# ---------------------------------------------------------------------------
# 一站式聚合
# ---------------------------------------------------------------------------
def query_flight_status(
    flight_no: str,
    date: str,
    dep: str = "",
    arr: str = "",
    include_punctuality: bool = True,
    include_location: bool = True,
) -> Dict[str, Any]:
    """聚合查询某航班某日的实时状态：详情 +（可选）准点率 +（可选）实时位置。

    返回结构（字段缺失留空，绝不编造）：
      {
        "source": "variflight",
        "flight_no", "date",
        "detail": {...},             # 归一化航班详情（计划/实际起降、状态、柜台、机型、注册号）
        "punctuality": {...}|None,   # 准点率
        "realtime_location": {...}|None,  # 实时位置（仅当飞机可能在空中且取到经纬度）
        "raw": {...},                # 上游原始返回，供透传/兜底（真实数据）
        "credits_used": int,         # 本次估算消耗积分
      }
    """
    flight_no = (flight_no or "").strip().upper()
    if not flight_no:
        raise VariflightApiError("缺少航班号 flight_no")
    date = (date or "").strip()
    if not date:
        from datetime import date as _d
        date = _d.today().isoformat()

    credits = 0
    raw: Dict[str, Any] = {}

    # 1) 航班详情（必查）
    detail_up = search_flight_by_number(flight_no, date, dep, arr)
    credits += _CREDIT_COST.get("searchFlightsByNumber", 50)
    detail_norm = _normalize_detail(detail_up)
    raw["detail"] = detail_up

    # 2) 准点率（可选）
    punct_norm: Optional[Dict[str, Any]] = None
    if include_punctuality:
        try:
            hp_up = get_happiness_index(flight_no, date, dep, arr)
            credits += _CREDIT_COST.get("flightHappinessIndex", 25)
            punct_norm = _normalize_punctuality(hp_up)
            raw["punctuality"] = hp_up
        except VariflightApiError as e:
            logger.warning(f"飞常准准点率查询失败（不影响主结果）{flight_no} {date}: {e}")
            raw["punctuality_error"] = str(e)
        except Exception as e:
            logger.warning(f"飞常准准点率查询异常 {flight_no} {date}: {e}")

    # 3) 实时位置（可选，仅当可能在空中且拿到注册号）
    loc_norm: Optional[Dict[str, Any]] = None
    anum = (detail_norm.get("aircraft_number") or "").strip()
    if include_location and anum and _is_airborne(detail_norm):
        try:
            loc_up = get_realtime_location(anum)
            credits += _CREDIT_COST.get("getRealtimeLocationByAnum", 10)
            loc_norm = _normalize_location(loc_up)
            raw["realtime_location"] = loc_up
        except VariflightApiError as e:
            logger.info(f"飞常准实时位置无数据 {flight_no} {anum}: {e}")
            raw["realtime_location_error"] = str(e)
        except Exception as e:
            logger.warning(f"飞常准实时位置查询异常 {flight_no} {anum}: {e}")

    return {
        "source": "variflight",
        "flight_no": flight_no,
        "date": date,
        "detail": detail_norm,
        "punctuality": punct_norm,
        "realtime_location": loc_norm,
        "raw": raw,
        "credits_used": credits,
    }


def is_configured() -> bool:
    return bool((VARIFLIGHT_API_KEY or "").strip())
