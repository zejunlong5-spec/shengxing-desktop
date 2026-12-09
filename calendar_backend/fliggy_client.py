# -*- coding: utf-8 -*-
"""
飞猪（Fliggy）航班查询客户端 —— 声行桌宠后端数据源

直连飞猪官方 AI 开放平台 MCP 接口（https://flyai.open.fliggy.com/mcp），
使用官方开源 CLI @fly-ai/flyai-cli v1.0.6 的默认 Key/Secret 做 HMAC-SHA256 签名，
无需注册、无需浏览器、国内约 1~2 秒返回国内航班的航班号 / 起降时刻 / 机场 / 航站楼 / 价格。

本模块签名与请求逻辑改编自开源项目 FlyClaw（https://github.com/AI4MSE/FlyClaw，Apache-2.0），
遵循其许可证；去除了对 airport_manager 的依赖，修复了 Windows 下 os.sysconf 不存在的兼容问题，
device_id 改为机器稳定值（不落盘，避免打包后只读目录写入失败）。

仅供个人学习与日常出行查询使用，请遵守飞猪相关服务条款。
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import logging
import os
import platform
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger("fliggy")

# ---------------------------------------------------------------------------
# 常量（来自 @fly-ai/flyai-cli v1.0.6 开源 bundle，FlyClaw 反编译整理）
# ---------------------------------------------------------------------------
MCP_URL = "https://flyai.open.fliggy.com/mcp"
DEFAULT_API_KEY = "sk-faRn8Kp2QzXvLm9YtA4EjHcWbS7oUdG5iF3xNqV6rZ"
DEFAULT_SIGN_SECRET = "XSbdYnucPARDc9knhD8+X6hxdD1Nh6ZGI6Hadg25kBw="
X_TTID = "ai2c(sk.clawhub)"
SIGN_VER = "7"

# 舱位英文 → 中文（本地过滤用，飞猪服务端 seatClassName 参数目前失效）
CABIN_CN_MAP = {
    "economy": "经济舱",
    "premium": "超级经济舱",
    "business": "商务舱",
    "first": "头等舱",
}

_device_id_cache: Optional[str] = None


# ---------------------------------------------------------------------------
# 签名辅助
# ---------------------------------------------------------------------------
def _sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _normalize_auth(auth: str) -> str:
    auth = (auth or "").strip()
    if not auth:
        return ""
    return auth if auth.startswith("Bearer ") else f"Bearer {auth}"


def _make_signature(method, pathname, timestamp_ms, nonce, body, auth, sign_secret) -> str:
    body_hash = _sha256_hex(body)
    auth_hash = _sha256_hex(_normalize_auth(auth))
    sign_string = f"{method}\n{pathname}\n{timestamp_ms}\n{nonce}\n{body_hash}\n{auth_hash}"
    sig = hmac.new(sign_secret.encode("utf-8"), sign_string.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).rstrip(b"=").decode()


# ---------------------------------------------------------------------------
# x-ff-ctx 上下文（机器指纹）
# ---------------------------------------------------------------------------
def _get_device_id() -> str:
    """机器稳定 device_id：基于主机名+架构的 SHA-256，不落盘（打包后目录可能只读）。"""
    global _device_id_cache
    if _device_id_cache is not None:
        return _device_id_cache
    raw = f"{platform.node()}|{platform.machine()}|{platform.system()}"
    _device_id_cache = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return _device_id_cache


def _memory_tier_gb() -> int:
    """总内存档位（2/4/8/16/20）。兼容 Windows：os.sysconf 仅 Unix 可用。"""
    try:
        total_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")  # type: ignore[attr-defined]
        total_gb = total_bytes / (1024 ** 3)
    except (AttributeError, ValueError, OSError):
        try:
            import ctypes
            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = _MS()
            ms.dwLength = ctypes.sizeof(ms)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                total_gb = ms.ullTotalPhys / (1024 ** 3)
            else:
                return 8
        except Exception:
            return 8
    for tier in (2, 4, 8, 16, 20):
        if total_gb <= tier * 1.2:
            return tier
    return 20


def _parse_language() -> str:
    raw = os.environ.get("LC_ALL") or os.environ.get("LANG") or "zh-CN"
    m = re.match(r"([a-zA-Z]{2,3}(?:[_-][a-zA-Z]{2})?)", raw)
    return m.group(1).replace("_", "-") if m else "zh-CN"


def _build_context() -> dict:
    mem_tier = _memory_tier_gb()
    cpus = os.cpu_count() or 1
    os_type = platform.system().lower()
    arch = platform.machine()
    os_release_major = (platform.release() or "0").split(".")[0]
    node_version = "v22.22.0"
    lang = _parse_language()
    return {
        "machine": {
            "platform": os_type, "arch": arch, "cpus": cpus, "memoryTierGB": mem_tier,
            "osType": os_type, "nodeVersion": node_version, "osReleaseMajor": os_release_major,
        },
        "fingerprint": {
            "language": lang, "platform": os_type,
            "userAgent": f"flyai-cli/1.0.6 (Node.js {node_version}; {os_type} {arch})",
            "hardwareConcurrency": cpus, "deviceMemory": min(8, max(2, mem_tier)),
            "clientSurface": "cli",
            "timezoneOffset": int(datetime.now(timezone.utc).astimezone().utcoffset().total_seconds() // 60),
            "deviceId": _get_device_id(),
        },
    }


class FliggyClient:
    def __init__(self, timeout: int = 15, api_key: Optional[str] = None, sign_secret: Optional[str] = None):
        self.timeout = timeout
        self.api_key = api_key or os.environ.get("FLIGGY_API_KEY") or DEFAULT_API_KEY
        self.sign_secret = sign_secret or os.environ.get("FLIGGY_SIGN_SECRET") or DEFAULT_SIGN_SECRET

    # ------------------------------------------------------------------
    def _make_ff_ctx(self) -> str:
        ctx_json = json.dumps(_build_context()).encode("utf-8")
        compressed = gzip.compress(ctx_json)
        secret = (self.sign_secret or "").strip()
        if not secret:
            return base64.b64encode(compressed).decode()
        key = hashlib.sha256(secret.encode("utf-8")).digest()
        iv = os.urandom(12)
        encrypted = AESGCM(key).encrypt(iv, compressed, None)
        return base64.b64encode(bytes([0x01]) + iv + encrypted).decode()

    def _call_mcp(self, tool_name: str, arguments: dict, timeout: Optional[int] = None):
        pathname = "/mcp"
        body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        })
        timestamp_ms = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        auth = f"Bearer {self.api_key}"
        sig = _make_signature("POST", pathname, timestamp_ms, nonce, body, auth, self.sign_secret)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": auth,
            "x-ff-ctx": self._make_ff_ctx(),
            "x-ttid": X_TTID,
            "User-Agent": "flyai-cli/1.0.6",
            "x-flyai-ts": timestamp_ms,
            "x-flyai-sign-ver": SIGN_VER,
            "x-flyai-sign-alg": "hmac-sha256",
            "x-flyai-nonce": nonce,
            "x-flyai-sign": sig,
        }
        resp = requests.post(MCP_URL, headers=headers, data=body, timeout=timeout or self.timeout)
        resp.raise_for_status()
        rj = resp.json()
        content = rj.get("result", {}).get("content", [{}])
        if not content:
            return None
        text = content[0].get("text")
        if not text:
            return None
        return json.loads(text)

    # ------------------------------------------------------------------
    @staticmethod
    def _split_dt(dt: str):
        """'2026-12-12 23:40:00' -> (date_str 'YYYY-MM-DD', time_str 'HH:MM')"""
        if not dt:
            return "", ""
        parts = dt.split(" ")
        d = parts[0]
        t = parts[1][:5] if len(parts) > 1 else ""
        return d, t

    @staticmethod
    def _day_diff(dep_date: str, arr_date: str) -> str:
        try:
            dd = datetime.strptime(dep_date, "%Y-%m-%d").date()
            ad = datetime.strptime(arr_date, "%Y-%m-%d").date()
            return str(max(0, (ad - dd).days))
        except Exception:
            return "0"

    @staticmethod
    def _fmt_duration(minutes) -> str:
        try:
            m = int(float(minutes))
        except (TypeError, ValueError):
            return ""
        if m <= 0:
            return ""
        h, mm = divmod(m, 60)
        return f"{h}时{mm}分" if h else f"{mm}分"

    def _parse_item(self, item: dict) -> Optional[dict]:
        journeys = item.get("journeys") or []
        if not journeys or not (journeys[0].get("segments")):
            return None
        outbound = journeys[0]
        segs = outbound["segments"]
        first = segs[0]
        last = segs[-1]

        flightno = first.get("marketingTransportNo") or ""
        airline = first.get("marketingTransportName") or ""
        from_code = first.get("depStationCode") or ""
        to_code = last.get("arrStationCode") or ""
        from_airport = first.get("depStationShortName") or first.get("depStationName") or ""
        to_airport = last.get("arrStationShortName") or last.get("arrStationName") or ""
        from_term = first.get("depTerm") or ""
        to_term = last.get("arrTerm") or ""

        dep_date, dep_time = self._split_dt(first.get("depDateTime") or "")
        arr_date, arr_time = self._split_dt(last.get("arrDateTime") or "")
        arrive_date_add = self._day_diff(dep_date, arr_date) if dep_date and arr_date else "0"

        try:
            price = float(item.get("ticketPrice") or 0)
        except (TypeError, ValueError):
            price = 0.0

        duration = outbound.get("totalDuration") or first.get("duration") or 0

        return {
            "flightno": flightno,
            "airline": airline,
            "from_code": from_code,
            "to_code": to_code,
            "from_airport": from_airport,
            "to_airport": to_airport,
            "from_terminal": from_term,
            "to_terminal": to_term,
            "depart_date": dep_date,
            "arrive_date": arr_date,
            "depart_time": dep_time,
            "arrive_time": arr_time,
            "depart_date_add": "0",
            "arrive_date_add": arrive_date_add,
            "price": price,
            "cabin": first.get("seatClassName") or "",
            "duration_minutes": int(float(duration)) if str(duration).replace(".", "", 1).isdigit() else 0,
            "costtime": self._fmt_duration(duration),
            "stopnum": max(0, len(segs) - 1),
            "craft": "",
            "jump_url": item.get("jumpUrl") or "",
        }

    def search(self, origin: str, destination: str, date: str,
               cabin: str = "economy", stops="any", limit: Optional[int] = None) -> list:
        """按航线 + 日期查询国内航班。

        origin/destination：机场三字码（如 WUH）或中文城市名（如 武汉）；date：YYYY-MM-DD。
        返回解析后的航班字典列表（已按出发时间排序）。
        网络/HTTP 异常向上抛出（由调用方决定提示）；无结果返回空列表。
        """
        data = self._call_mcp("search_flight", {
            "origin": origin, "destination": destination, "depDate": date,
        })
        if not data:
            return []
        items = (data.get("data") or {}).get("itemList") or []
        if not items:
            msg = data.get("message")
            if msg:
                logger.info(f"飞猪无结果 {origin}->{destination} {date}: {msg}")
            return []

        records = []
        for item in items:
            if not isinstance(item, dict):
                continue
            rec = self._parse_item(item)
            if not rec or not rec.get("flightno"):
                continue
            # 本地经停过滤
            if stops != "any":
                try:
                    if rec["stopnum"] > int(stops):
                        continue
                except (TypeError, ValueError):
                    pass
            # 本地舱位过滤（服务端参数失效）
            if cabin and cabin != "economy":
                expected = CABIN_CN_MAP.get(cabin, "")
                if expected and rec.get("cabin") and expected != rec["cabin"]:
                    continue
            records.append(rec)

        records.sort(key=lambda r: (r.get("depart_date") or "", r.get("depart_time") or ""))
        if limit:
            records = records[:limit]
        return records


# 模块级单例（后端路由复用）
_client: Optional[FliggyClient] = None


def get_client() -> FliggyClient:
    global _client
    if _client is None:
        _client = FliggyClient()
    return _client


def search_flights(origin: str, destination: str, date: str, **kwargs) -> list:
    return get_client().search(origin, destination, date, **kwargs)
