"""安全电脑控制的确定性中文指令解析。

只产出固定 action/appId，不产出命令、路径或 URL。危险请求会明确拒绝；
“删除日程”等日程指令不属于系统危险操作，必须继续交给 Agent。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

APP_ALIASES = {
    "browser": ("浏览器", "网页", "edge", "微软浏览器"),
    "notepad": ("记事本", "文本编辑器"),
    "calculator": ("计算器",),
    "explorer": ("资源管理器", "文件管理器", "我的电脑"),
    "wechat": ("微信",),
}

_VOLUME = (
    ("volume_mute", r"(静音|取消静音|声音关掉|关闭声音|打开声音)"),
    ("volume_up", r"(音量|声音).{0,4}(大|高|升|增|加)|大声点|响一点"),
    ("volume_down", r"(音量|声音).{0,4}(小|低|降|减)|小声点|轻一点"),
)
_MEDIA = (
    ("media_play_pause", r"(播放|暂停|继续播放|放一下音乐|音乐暂停)"),
    ("media_next", r"(下一首|下一首歌|切歌|下一曲)"),
    ("media_previous", r"(上一首|上一首歌|上一曲)"),
)
# 仅拒绝可能影响系统/文件安全的电脑操作；不要拦截“删除日程”。
_DANGEROUS_RE = re.compile(
    r"(关机|重启|重新启动|注销|休眠|睡眠|"
    r"格式化|清空硬盘|删除文件|删除所有|批量删除|格式化磁盘|"
    r"关闭电脑|关掉电脑|执行命令|运行脚本|打开cmd|打开命令提示符|"
    r"打开powershell|注册表|结束所有进程)",
    re.I,
)


def _result(action: str, app_id: str = "") -> Dict[str, Any]:
    payload: Dict[str, Any] = {"action": action}
    if app_id:
        payload["appId"] = app_id
    return {"action": payload, "reply": "", "rejected": False}


def _reject(text: str = "这个操作涉及系统或文件安全，我不能执行。") -> Dict[str, Any]:
    return {"action": None, "reply": text, "rejected": True}


def parse_command(text: str) -> Optional[Dict[str, Any]]:
    """解析电脑控制指令；不是控制指令时返回 None。

    返回：
      {action: {action, appId?}|None, reply: str, rejected: bool}
    """
    t = (text or "").strip()
    if not t:
        return None

    if _DANGEROUS_RE.search(t):
        return _reject()

    # 读屏幕是视觉理解，不是保存截图；优先排除以免“读一下屏幕”误存文件。
    if re.search(r"(读|念|识别|看看|看一下|解释).{0,4}(屏幕|画面|页面)", t) and not re.search(r"保存|截图文件", t):
        return None
    if re.search(r"(截屏|截图|截个屏|截一张图|屏幕快照|保存屏幕图片)", t):
        return _result("screenshot")

    for action, pattern in _VOLUME:
        if re.search(pattern, t, re.I):
            return _result(action)
    for action, pattern in _MEDIA:
        if re.search(pattern, t, re.I):
            return _result(action)

    # 必须带“打开/启动/开一下”等启动动词，避免“微信里说……”被误判。
    if re.search(r"(打开|启动|开启|开一下|运行)", t):
        for app_id, aliases in APP_ALIASES.items():
            for alias in aliases:
                if alias.lower() in t.lower():
                    return _result("open_app", app_id)
        # 明确要求打开未授权应用/网站：拒绝而不是交给云端随意执行。
        if re.search(r"(应用|软件|程序|网站|网页)", t) or re.search(
            r"(打开|启动|开启|开一下|运行)\s*[A-Za-z][A-Za-z0-9 ._-]*$", t, re.I
        ):
            return _reject("这个应用不在安全控制白名单里。目前可以打开浏览器、记事本、计算器、文件资源管理器和微信。")

    return None
