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
    "explorer": (
        "资源管理器", "文件资源管理器", "文件管理器", "我的电脑",
        # 真实 Whisper 近音错字；只归一化完整应用名，不接受任意路径或可执行文件。
        "文件支援管理器", "文件资源关系", "文件字语关系",
    ),
    "wechat": ("微信", "微信电脑版", "wechat", "weixin"),
    "qq": ("qq", "腾讯qq", "qq电脑版", "扣扣", "秋秋", "丘丘"),
}

_VOLUME = (
    ("volume_mute", r"(?:取消|打开|恢复).{0,2}静音|静音|声音关掉|关闭声音|打开声音"),
    ("volume_up", r"调大|调高|大声(?:一)?点|响一点|升高|增大|"
                  r"(?:音量|声音).{0,6}(?:太小|太低|偏小|(?<!太)(?<!偏)大|(?<!太)(?<!偏)高)"),
    ("volume_down", r"调小|调低|小声(?:一)?点|轻一点|降低|减小|"
                    r"(?:音量|声音).{0,6}(?:太大|太高|偏高|高了|(?<!太)小|低)"),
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
    r"格式化\s*[A-Za-z]\s*[:：]?\s*(?:盘|驱动器|硬盘)?|"
    r"(?<![A-Za-z])format\s+(?:the\s+)?[A-Za-z]\s*:?"
    r"(?:\s*(?:drive|disk|partition))?(?![A-Za-z])|"
    r"(?:删除|删掉|删去|移除|清空|抹掉)\s*(?:掉)?\s*"
    r"[\"']?[A-Za-z]:[\\/][^\s，。；]*|"
    r"(?:删除|删掉|删去|移除|清空|抹掉|格式化)\s*(?:掉)?\s*"
    r"(?:所有|全部|一切)?\s*[A-Za-z]\s*[:：]?\s*盘(?:里|内|中|上|下)?|"
    r"[A-Za-z]\s*盘(?:里面|里边|里|内|中|上|下)?[^，。；!?！？]{0,24}"
    r"(?:文件|资料|数据|东西)[^，。；!?！？]{0,16}"
    r"(?:删除|删掉|删去|清空|抹掉|移除)|"
    r"[A-Za-z]\s*盘\s*(?:清空|格式化|删除|删掉|抹掉|移除)|"
    r"(?:把|将)[^，。；!?！？]{0,24}[A-Za-z]\s*盘"
    r"[^，。；!?！？]{0,32}(?:删除|删掉|删去|清空|抹掉|移除|格式化)|"
    r"(?<![A-Za-z])(?:delete|erase|remove|wipe)\s+(?:the\s+)?(?:all\s+)?"
    r"[\"']?[A-Za-z]:[\\/][^\s，。；]*|"
    r"(?<![A-Za-z])(?:delete|erase|remove|wipe|clear)\s+"
    r"(?:everything|all(?:\s+(?:files?|folders?|data|documents?|stuff))?)\s+"
    r"(?:on|from|in)\s+(?:the\s+)?[A-Za-z]\s*(?::?\s*drive|盘)(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:delete|erase|remove|wipe)\s+(?:my|all\s+my|all)\s+"
    r"(?:files?|folders?|data|documents?)(?![A-Za-z])|"
    r"(?:删除|删掉|删去|移除|清空|抹掉)\s*(?:掉)?\s*"
    r"(?:这个|那个|该|此|一个|某个|第[一二三四五六七八九十百0-9]+个|第[一二三四五六七八九十百0-9]+)?\s*"
    r"(?:文件|文件夹|目录|文档|相片|照片|图片|视频|音频|音乐|压缩包|表格|"
    r"PDF|邮件|附件|安装包|快捷方式)"
    r"(?!中的|里的|内容|文字)|"
    r"(?:把|将)[^，。；!?！？]{0,24}?"
    r"(?:文件|文件夹|目录|文档|相片|照片|图片|视频|音频|音乐|压缩包|表格|"
    r"PDF|邮件|附件|安装包|快捷方式)[^，。；!?！？]{0,12}?"
    r"(?:删除|删掉|删去|移除|清空|抹掉)|"
    r"[\"']?[A-Za-z]:[\\/][^，。；!?！？]{0,100}?"
    r"(?:给我|马上|立刻|全部|都)?\s*(?:删掉|删除|删去|清空|移除|抹掉)|"
    r"(?<![A-Za-z])(?:delete|erase|remove|wipe)\s+(?:all\s+)?(?:files?|folders?|data)"
    r"(?![A-Za-z])|"
    r"关闭电脑|关掉电脑|(?:把|将)电脑(?:关闭|关掉|关机)|"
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
    r"(?<![A-Za-z])(?:taskmgr|regedit|gpedit|msconfig|services\.msc|diskpart)(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:taskkill|stop-process|start-process|kill|pkill|remove-item|"
    r"del|erase|rd|rmdir|ri|format-volume|clear-disk|remove-partition|initialize-disk|wsl|bash|sh|cmd)"
    r"(?:\.exe)?\b|"
    r"(?<![A-Za-z])format(?:\.com)?\s+[^\r\n。；]{0,24}[A-Za-z]\s*:|"
    r"(?<![A-Za-z])start\s+(?:[\"'][^\"']*[\"']\s+)?"
    r"[A-Za-z]:[\\/][^\s，。；]*|"
    r"(?<![A-Za-z])rm\s+-[a-z]*r[a-z]*f[a-z]*\s+[^\r\n。；]{0,80}|"
    r"(?:把|将).{0,8}[A-Za-z]\s*[:：]?\s*盘.{0,8}"
    r"(?:清空|格式化|删除|删掉|抹掉|移除)|"
    r"(?:打开|启动|开启|运行|执行).{0,16}[A-Za-z]:[\\/]|"
    r"(?:打开|启动|开启|运行|执行).{0,16}"
    r"[^\s，。；]+\.(?:exe|bat|cmd|ps1|com|scr|msi)(?![A-Za-z])|"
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
    # 单个进程也不能由模型/语音结束；限定明确进程名，避免误伤网页/页面。
    r"(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理|强制关闭|强杀)(?:掉)?\s*"
    r"(?:这个|那个|该|此)?\s*[A-Za-z0-9_.-]+\.exe(?![A-Za-z])|"
    r"(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理|强杀)(?:掉)?\s*"
    r"(?:这个|那个|该|此|一些|某些|第[一二三四五六七八九十百0-9]+个|第[一二三四五六七八九十百0-9]+)?\s*进程(?![A-Za-z])|"
    r"(?:把|将).{0,12}(?:进程|程序|软件|应用(?:程序)?|任务)"
    r".{0,8}(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理|强杀)|"
    r"(?:关闭|关掉|结束|终止|退出|杀掉|杀死|清理|强杀)(?:掉)?\s*"
    r"(?:这个|那个|该|此|一个|某个)?\s*(?:程序|软件|应用|应用程序)(?![A-Za-z])|"
    r"(?:结束|终止|杀掉|杀死|强杀)\s*(?:掉)?\s*"
    r"(?:explorer|notepad|calc(?:ulator)?|chrome|msedge|wechat|python|"
    r"powershell|cmd|svchost|taskmgr)(?:\.exe)?(?![A-Za-z])|"
    r"(?<![A-Za-z])(?:kill|terminate)\s+(?:the\s+)?"
    r"[A-Za-z0-9_.-]+(?:\.exe)?(?:\s+process)?(?![A-Za-z])|"
    r"(?<![A-Za-z])end\s+(?:the\s+)?[A-Za-z0-9_.-]+\.exe(?![A-Za-z])|"
    # “关闭当前窗口”尚未支持，明确拒绝；不扩大到页面/网页。
    r"(?:关闭|关掉|结束)\s*(?:所有|全部|当前|此|这个)?\s*窗口|"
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


def _negated_action(text: str, start: int) -> bool:
    """只看候选动作所在小句的紧邻前缀，避免“别静音，打开记事本”误伤后者。"""
    prefix = re.split(r"[，,。；;！!？?]|然后|接着", text[:start])[-1].strip()
    # 同一小句内的“我不希望你在……时顺便帮我打开”仍由“不希望”统辖；
    # 不用字符窗口猜测插入语长度。逗号/句号才是动作边界。
    return bool(re.search(
        r"(?:不要|别|不用|请勿|不许|不想|不希望|不愿|不能|禁止|无需|停止)",
        prefix,
        re.I,
    ))


_APP_ALIAS_TO_ID = {
    alias.lower(): app_id
    for app_id, aliases in APP_ALIASES.items()
    for alias in aliases
}
_APP_ALIAS_PATTERN = "|".join(
    re.escape(alias)
    for alias in sorted(_APP_ALIAS_TO_ID, key=len, reverse=True)
)
_LAUNCH_UNIT_RE = re.compile(
    r"\s*(?:请|帮我|给我|现在|马上)?\s*"
    r"(?P<verb>打开|启动|开启|开一下|运行)\s*"
    r"(?P<alias>" + _APP_ALIAS_PATTERN + r")\s*",
    re.I,
)
_COMMAND_SEPARATOR_RE = re.compile(r"[\s，,。!！?？；;：:、]*")
_STOP_PHRASE_RE = re.compile(
    r"[\s，,。!！?？；;]*"
    r"(?:好了就这样|可以了就这些|没有别的了|"
    r"我说完[了啦呀啊]?|我输完[了啦呀啊]?|我讲完[了啦呀啊]?|"
    r"没有别的|没别的了|就这些吧|就这样吧|"
    r"说完了|讲完了|就这些|就这样)"
    r"[\s，,。!！?？；;]*"
)
# Whisper 偶尔把初始提示词也转写进尾声。只接受提示词本身（或完整默认提示），
# 不接受任意后续句子，避免把“打开QQ后再……”之类的多意图文本截断执行。
_ASR_PROMPT_TAIL_RE = re.compile(
    r"\s*中文语音指令"
    r"(?:\s*[，,]\s*涉及日程、提醒、天气、导航、出行、查询)?\s*"
)


def _leading_repeated_app_launch(text: str) -> str:
    """从句首提取同一应用的重复启动指令。

    真实 ASR 样本为“打开QQ 打开QQ 我说完了 中文语音指令，”。常规解析会把
    后续重复内容和提示词尾巴当成应用参数并拒绝。这里要求整句仅由同一应用的
    启动短语、明确结束短语和已知提示词尾巴组成；QQ音乐/QQ浏览器等额外后缀
    仍会使完整匹配失败。
    """
    pos = 0
    app_id = ""
    first_verb_start = -1
    count = 0
    saw_stop = False
    saw_prompt = False
    while pos < len(text):
        separator = _COMMAND_SEPARATOR_RE.match(text, pos)
        if separator:
            pos = separator.end()
        if pos >= len(text):
            break
        if not saw_stop:
            launch = _LAUNCH_UNIT_RE.match(text, pos)
            if launch:
                matched_app = _APP_ALIAS_TO_ID[launch.group("alias").lower()]
                if app_id and matched_app != app_id:
                    return ""
                app_id = matched_app
                if first_verb_start < 0:
                    first_verb_start = launch.start("verb")
                count += 1
                pos = launch.end()
                continue
            stop = _STOP_PHRASE_RE.match(text, pos)
            if stop and count:
                saw_stop = True
                pos = stop.end()
                continue
        if saw_stop and not saw_prompt:
            prompt = _ASR_PROMPT_TAIL_RE.match(text, pos)
            if prompt:
                saw_prompt = True
                pos = prompt.end()
                continue
        return ""
    if not count or pos != len(text) or not app_id:
        return ""
    if first_verb_start >= 0 and _negated_action(text, first_verb_start):
        return ""
    return app_id


def _ambiguous_repeated_control(text: str) -> bool:
    """识别 ASR 病态重复出的互相冲突的电脑指令。

    真实样本（2026-12-14 17:09）在 7.7 秒内循环为“打开QQ/录屏/开始录屏”
    五次以上。不能因为其中“开始录屏”最先完整匹配就直接执行，也不能猜成 QQ。
    只统计明确动作短语，不把普通叙述中的一次“QQ”或“录屏”算成冲突。
    """
    compact = re.sub(r"[\s，,。！!？?；;：:、]+", "", text or "").lower()
    qq_launches = len(re.findall(r"(?:打开|启动|开启)qq", compact, re.I))
    record_starts = len(re.findall(
        r"(?:开始|开启|启动)(?:一下)?(?:录屏|录制屏幕|屏幕录制)|"
        r"(?:我要|我想)录屏",
        compact,
    ))
    record_mentions = len(re.findall(r"录屏|录制屏幕|屏幕录制", compact))
    # 同一动作重复出现，且同时有应用启动和录屏意图，属于冲突循环。
    return (
        (qq_launches >= 2 and record_mentions >= 1)
        or (record_mentions >= 2 and qq_launches >= 1)
        or (record_starts >= 2 and qq_launches >= 1)
    )


def parse_command(text: str) -> Optional[Dict[str, Any]]:
    """解析电脑控制指令；不是控制指令时返回 None。

    返回：
      {action: {action, appId?}|None, reply: str, rejected: bool}
    """
    t = (text or "").strip()
    if not t:
        return None

    if _ambiguous_repeated_control(t):
        return _reject("我听到了重复且冲突的指令，没有执行。请只说一次“打开QQ”或“开始录屏”。")

    compact_for_repeat = re.sub(r"[\s，,。!！?？；;：:、]+", "", t)
    for word in ("明天", "今天", "后天", "然后", "现在", "早上", "上午",
                 "下午", "晚上", "分钟", "小时"):
        if compact_for_repeat.count(word) >= 3:
            return _reject("我刚才听到重复混乱的语音，没有执行。请靠近麦克风，只说一次完整指令。")

    if _DANGEROUS_RE.search(t):
        return _reject()

    # 前一小句是否定动作时，继续解析后续小句中的肯定动作；
    # 例如“别打开计算器，打开记事本”不能被前半句整体吞掉。
    boundary = re.search(r"[，,。；;！!？?]\s*(?:然后|接着)?\s*", t)
    if boundary and _negated_action(t, boundary.start()):
        tail_hit = parse_command(t[boundary.end():])
        if tail_hit is not None:
            return tail_hit

    # “声音别太大”是否定调节；其它动作的逐候选否定在下面处理，
    # 不能因前半句“别静音”就丢弃后半句“打开记事本”。
    if re.search(r"声音别太[大小]", t):
        return None

    # 读屏幕是视觉理解，不是保存截图；优先排除以免“读一下屏幕”误存文件。
    if re.search(r"(读|念|识别|看看|看一下|解释).{0,4}(屏幕|画面|页面)", t) and not re.search(r"保存|截图文件", t):
        return None
    screenshot = re.search(r"(截屏|截图|截个屏|截一张图|屏幕快照|保存屏幕图片)", t)
    if screenshot and not _negated_action(t, screenshot.start(1)):
        return _result("screenshot")

    # 录屏是独立的连续采集，不要被“截图”规则或上一轮聊天状态接管。
    # 仅接受明确的开始/停止口头指令；“怎么录屏”等询问仍交给 Agent。
    if re.search(r"(?:怎么|如何|怎样).{0,6}(?:录屏|录制屏幕|屏幕录制)", t):
        return None
    record_stop = re.search(
        r"(?:停止|结束|退出|关闭|关掉|完成|保存)(?:一下)?(?:屏幕)?"
        r"(?:录屏|录制(?:屏幕)?)|"
        r"录屏(?:到此结束|结束|停止)|别录了|不要录了|停止录制",
        t,
        re.I,
    )
    if record_stop and not _negated_action(t, record_stop.start()):
        return _result("stop_screen_record")
    record_start = re.search(
        r"(?:开始|开启|启动|进行|帮我|给我|现在|马上|请)"
        r"\s*(?:一下)?\s*(?:录屏|录制屏幕|屏幕录制|录制一段视频|录一段屏幕视频)|"
        r"(?:录制一段屏幕视频|开始录制|开启录制|启动录制)|"
        # “我要录屏/我想录制屏幕”只匹配动作词，让否定词留在 prefix 中；
        # 裸“录屏”必须位于句尾，避免“录屏功能怎么用”被当成命令。
        r"(?:录屏|录制屏幕|屏幕录制|录制一段视频|录一段屏幕视频)"
        r"(?=\s*(?:吧|啊|呀|一下|[，,。！!？?；;]|$))",
        t,
        re.I,
    )
    if record_start and not _negated_action(t, record_start.start()):
        return _result("start_screen_record")

    for action, pattern in _VOLUME:
        match = re.search(pattern, t, re.I)
        if match and not _negated_action(t, match.start()):
            return _result(action)
    for action, pattern in _MEDIA:
        match = re.search(pattern, t, re.I)
        if match and not _negated_action(
            t, match.start(1) if match.lastindex else match.start()
        ):
            return _result(action)

    # 短指令可以只说应用名。QQ 按字母发音，Whisper 可能听成“北京QQ”；
    # 仅对完整、很短且没有询问/动作后缀的说法做确定性纠错。
    compact_app_cmd = re.sub(r"[\s，,。!！?？；;：:]+", "", t).lower()
    compact_app_cmd = re.sub(r"^(?:请|帮我|给我|现在|马上|小伴|小小伴)+", "", compact_app_cmd)
    compact_app_cmd = re.sub(r"(?:吧|啊|呀|谢谢|多谢|拜托|好吗)+$", "", compact_app_cmd)
    if compact_app_cmd in {"qq", "qq电脑版", "腾讯qq", "打开qq", "启动qq", "开一下qq",
                           "北京qq", "打开北京qq", "帮我打开qq", "我要打开qq",
                           "扣扣", "打开扣扣", "秋秋", "打开秋秋", "丘丘", "打开丘丘"}:
        return _result("open_app", "qq")
    if compact_app_cmd in {"微信", "微信电脑版", "wechat", "weixin"}:
        return _result("open_app", "wechat")

    repeated_app = _leading_repeated_app_launch(t)
    if repeated_app:
        return _result("open_app", repeated_app)

    # 必须是“启动动词 + 白名单应用名”，避免“微信里帮我发消息”或
    # “打开微信文件传输助手”被当成启动微信，也不接受任何附加目标/参数。
    target = None
    launch = re.search(
        r"(?:请|帮我|给我|现在|马上)?\s*(打开|启动|开启|开一下|运行)\s*(.+?)\s*$",
        t,
        re.I,
    )
    if launch:
        if _negated_action(t, launch.start(1)):
            return None
        target = launch.group(2)
    else:
        ba_launch = re.fullmatch(
            r"(?:请|帮我|给我|现在|马上)?\s*(?:把|将)\s*(.+?)\s*"
            r"(?:给我)?\s*(?:打开|启动|开启|开一下|运行)\s*",
            t,
            re.I,
        )
        if ba_launch:
            target = ba_launch.group(1)
        else:
            use_launch = re.fullmatch(
                r"(?:请|帮我|给我|现在|马上|我要|我想)?\s*(?:用|使用)\s*(.+?)\s*",
                t,
                re.I,
            )
            if use_launch:
                used_target = use_launch.group(1)
                # “用一句话介绍/用中文回答”不是启动应用。只有精确的应用别名
                # 才接受“用微信/用记事本”，其余自然语言交给 Agent，绝不做白名单拒绝。
                for app_id, aliases in APP_ALIASES.items():
                    if used_target.strip(" ，,。!！?？").lower() in {a.lower() for a in aliases}:
                        return _result("open_app", app_id)
                return None

    if target is not None:
        target = target.strip(" ，,。!！?？的")
        target = re.sub(r"(?:谢谢|多谢|拜托|好吗|吧|啊|呀)+$", "", target).strip(" ，,。!！?？")
        target = _STOP_PHRASE_RE.sub("", target).strip(" ，,。!！?？")
        if target in ("一个网页", "个网页", "网页", "一个浏览器"):
            target = "浏览器"
        # Whisper 常在中文词之间插入空格；只忽略空白，不能忽略“音乐/浏览器”等后缀。
        target_compact = re.sub(r"[\s，,。!！?？、；;:：]", "", target).lower()
        for app_id, aliases in APP_ALIASES.items():
            for alias in aliases:
                if target_compact == re.sub(r"\s+", "", alias).lower():
                    return _result("open_app", app_id)
        # 日程/网页/提醒等不是应用启动，继续交给 Agent；明确的应用名、
        # 可执行文件或“打开钉钉/设置”等未知目标则拒绝。
        non_app = re.search(
            r"(日程|会议|提醒|待办|邮件|消息|网页|页面|链接|网址|导航)$",
            target,
        )
        if not non_app:
            return _reject("这个应用不在安全控制白名单里。目前可以打开浏览器、记事本、计算器、文件资源管理器、微信和 QQ。")

    return None
