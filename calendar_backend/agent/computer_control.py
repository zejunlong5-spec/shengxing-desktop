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
# 仅拒绝可能影响系统/文件安全的电脑操作；不要拦截“删除日程/关闭页面”。
_DANGEROUS_RE = re.compile(
    r"("
    # 电源、注销与磁盘操作。
    r"关机|重启|重新启动|注销|休眠|睡眠|"
    r"格式化|清空硬盘|删除(?:所有|全部|批量)?\s*(?:文件|文件夹|资料|数据)|"
    r"批量删除\s*(?:文件|文件夹|资料|数据)|格式化磁盘|"
    r"(?<![A-Za-z])(?:delete|erase|remove|wipe)\s+(?:all\s+)?(?:files?|folders?|data)"
    r"(?![A-Za-z])|"
    r"关闭电脑|关掉电脑|"
    r"(?<![A-Za-z])shutdown(?![A-Za-z])|(?<![A-Za-z])reboot(?![A-Za-z])|"
    r"(?<![A-Za-z])restart\s+(?:the\s+)?(?:computer|pc|laptop)(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:restart|stop)\s*-\s*computer(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:power|turn|shut)\s+(?:off|down)\s+"
    r"(?:the\s+)?(?:computer|pc|laptop)(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:log|sign)\s+(?:off|out)(?![A-Za-z])|"
    # 命令行、脚本与系统管理工具。
    r"执行命令|运行脚本|注册表|任务管理器|设备管理器|磁盘管理|计算机管理|"
    r"组策略|本地安全策略|服务管理器|控制面板|"
    r"(?:打开|启动|开启|运行|执行|进入|调出)\s*"
    r"(?:windows\s*)?(?:管理员\s*)?"
    r"(?:cmd(?:\.exe)?|powershell(?:\.exe)?|pwsh(?:\.exe)?|"
    r"命令提示符|命令行(?:界面)?|终端|控制台)|"
    r"(?<![A-Za-z])(?:open|launch|start|run|execute|enter)\s+(?:the\s+)?"
    r"(?:windows\s+)?(?:command\s+prompt|cmd(?:\.exe)?|"
    r"powershell(?:\.exe)?|pwsh(?:\.exe)?|terminal)(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:cmd(?:\.exe)?|powershell(?:\.exe)?|pwsh(?:\.exe)?)"
    r"\s*(?:/|-{1,2})\s*[A-Za-z]|"
    r"(?<![A-Za-z])(?:taskmgr|regedit|gpedit|msconfig|services\.msc)(?![A-Za-z])|"
    # 批量结束程序/进程/任务；单独关闭网页或页面不命中。
    r"(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理)(?:掉)?\s*"
    r"(?:所有|全部|一切)(?:正在运行的|当前运行的|运行中的|后台运行的|后台的|后台|打开的)?\s*的?\s*"
    r"(?:程序|软件|应用程序|应用|进程|任务)|"
    r"(?:所有|全部|一切)(?:正在运行的|当前运行的|运行中的|后台运行的|后台的|后台|打开的)?\s*的?\s*"
    r"(?:程序|软件|应用程序|应用|进程|任务)[^，。；!?！？]{0,6}"
    r"(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理)|"
    r"(?<![A-Za-z])(?:close|quit|exit|end|terminate|kill|stop|shut\s+down)\s+"
    r"(?:all|every)\s+(?:running\s+)?"
    r"(?:programs?|applications?|apps?|software|processes|tasks|windows)(?![A-Za-z])|"
    # “关闭当前窗口”尚未支持，明确拒绝；不扩大到页面/网页。
    r"(?:关闭|关掉|结束)\s*(?:当前|此|这个)?\s*窗口|"
    r"(?<![A-Za-z])close\s+(?:the\s+)?(?:current|this)\s+window(?![A-Za-z])"
    r")",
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
