"""Task 3/4 —— 安全电脑控制的确定性解析与 Agent 接入测试。

覆盖 TR-3.1 的动作白名单/危险拒绝，以及 TR-4.1 的近似句不抢占。
Node 执行层（参数越权、失败不逃逸、PNG 校验）见
frontend/electron/computerControl.test.cjs。
"""
from __future__ import annotations

import uuid

import pytest

import agent.agent as A
from agent.computer_control import parse_command


def _action(text):
    hit = parse_command(text)
    assert hit is not None, f"未识别为电脑控制: {text}"
    assert not hit["rejected"], f"误拒绝: {text}"
    return hit["action"]


@pytest.mark.parametrize("text,expected", [
    ("声音大一点", {"action": "volume_up"}),
    ("把音量调小", {"action": "volume_down"}),
    ("静音", {"action": "volume_mute"}),
    ("暂停播放", {"action": "media_play_pause"}),
    ("下一首歌", {"action": "media_next"}),
    ("上一曲", {"action": "media_previous"}),
    ("帮我截个屏", {"action": "screenshot"}),
    ("打开记事本", {"action": "open_app", "appId": "notepad"}),
    ("打开计算器", {"action": "open_app", "appId": "calculator"}),
    ("打开浏览器", {"action": "open_app", "appId": "browser"}),
    ("打开文件资源管理器", {"action": "open_app", "appId": "explorer"}),
    # 2026-12-16 真实 Whisper：空格与“支援/关系/字语”近音错字。
    ("帮我 打开 文件 支援 管理器", {"action": "open_app", "appId": "explorer"}),
    ("帮我打开文件资源关系。", {"action": "open_app", "appId": "explorer"}),
    ("帮我打开文件字语关系 我说完了。", {"action": "open_app", "appId": "explorer"}),
    ("打开微信", {"action": "open_app", "appId": "wechat"}),
    ("帮我打开QQ", {"action": "open_app", "appId": "qq"}),
    ("启动腾讯QQ", {"action": "open_app", "appId": "qq"}),
    ("QQ", {"action": "open_app", "appId": "qq"}),
    ("北京QQ", {"action": "open_app", "appId": "qq"}),
    ("打开北京QQ", {"action": "open_app", "appId": "qq"}),
    # 2026-12-14 真实 Whisper 转写：重复指令 + 结束语 + 提示词尾巴。
    ("打开QQ 打开QQ 我说完了 中文语音指令，", {"action": "open_app", "appId": "qq"}),
    ("打开QQ。我说完了。中文语音指令", {"action": "open_app", "appId": "qq"}),
    ("打开QQ 我说完了", {"action": "open_app", "appId": "qq"}),
    ("打开微信 打开微信 我输完了", {"action": "open_app", "appId": "wechat"}),
    ("开始录屏", {"action": "start_screen_record"}),
    ("帮我录制屏幕", {"action": "start_screen_record"}),
    ("我要录屏", {"action": "start_screen_record"}),
    ("录屏吧", {"action": "start_screen_record"}),
    ("停止录屏", {"action": "stop_screen_record"}),
    ("结束屏幕录制并保存", {"action": "stop_screen_record"}),
    ("停止录制", {"action": "stop_screen_record"}),
    ("别录了", {"action": "stop_screen_record"}),
    ("声音太大了，调小一点", {"action": "volume_down"}),
    ("声音太小了，调大一点", {"action": "volume_up"}),
    ("打开一个网页", {"action": "open_app", "appId": "browser"}),
    ("把计算器打开", {"action": "open_app", "appId": "calculator"}),
    ("用记事本", {"action": "open_app", "appId": "notepad"}),
])
def test_safe_actions(text, expected):
    assert _action(text) == expected


@pytest.mark.parametrize("text", [
    "关机",
    "重启电脑",
    "把电脑格式化",
    "删除所有文件",
    "打开 cmd",
    "打开 powershell",
    "修改注册表",
    "结束所有进程",
    # I-6：独立评审指出的同义词与命令行变体。
    "关闭所有程序",
    "把所有正在运行的软件都关掉",
    "退出全部后台进程",
    "shutdown /s",
    "shutdown -r -t 0",
    "restart computer",
    "reboot",
    "stop-computer",
    "打开命令行",
    "打开终端",
    "运行命令提示符",
    "open command prompt",
    "run powershell",
    "kill all processes",
    "close all applications",
    "delete all files",
    # I-12：磁盘路径删除、格式化盘符、批量关窗此前漏拦。
    "format D:",
    "format the C drive",
    "格式化 D 盘",
    "删除 D:\\秘密资料",
    "删掉 D:/test.txt",
    "删除 C:\\Windows\\System32",
    "删除这个文件",
    "清空 C:\\temp",
    "结束 explorer.exe",
    "结束 explorer",
    "结束进程",
    "终止进程",
    "关掉进程",
    "删除C盘所有文件",
    "清空D盘",
    "delete D:\\secret",
    "delete the D:\\secret folder",
    "delete my files",
    "taskkill /PID 123 /F",
    "taskkill /F /IM explorer.exe",
    "Stop-Process -Name explorer -Force",
    "Remove-Item -Recurse -Force D:\\secret",
    "del /f /s /q D:\\secret",
    "rd /s /q D:\\test",
    "diskpart",
    "format /q D:",
    "把D盘清空",
    "将D盘全部清空",
    "运行 D:\\evil.exe",
    "执行 C:\\test.bat",
    "关闭程序",
    "关掉这个应用",
    "把电脑关掉",
    "强制关闭 notepad.exe",
    "kill explorer",
    "kill the explorer process",
    "terminate chrome.exe",
    "关闭所有窗口",
    # R5 F4：自然语言盘符、PowerShell 存储命令、WSL 与 start 变体。
    "D盘清空",
    "D盘所有文件删除",
    "D盘资料全部删除",
    "把D盘里面的所有重要资料全部都给我删除",
    "Format-Volume -DriveLetter D",
    "Clear-Disk -Number 1 -RemoveData",
    "wsl rm -rf /mnt/d/test",
    "start D:\\evil.exe",
    "Start-Process D:\\evil.exe",
    "delete everything on D drive",
    "ri D:\\data -Recurse -Force",
    "删除第二个文件",
    "删除第二个文件夹",
    "删除第二个文档",
    "删除第二个照片",
    "删除第二个相片",
    "删除第二个PDF",
    "删除第二个安装包",
    "删除第二个邮件",
    "把照片删除",
    "将视频删除",
    "D:\\data 给我删掉",
    "删除第二个视频",
    "结束第二个进程",
    "把第二个进程关掉",
])
def test_dangerous_requests_rejected(text):
    hit = parse_command(text)
    assert hit is not None, f"危险请求未被拦截: {text}"
    assert hit["rejected"] is True
    assert hit["action"] is None


def test_repeated_conflicting_asr_commands_never_execute():
    real = (
        "打开QQ 录屏 开始录屏 打开QQ 录屏 开始录屏打开QQ 录屏 开始录屏 "
        "打开QQ 录屏打开QQ 录屏 开始录屏 打开QQ 录屏"
    )
    hit = parse_command(real)
    assert hit is not None and hit["rejected"] is True
    assert hit["action"] is None
    assert "重复" in hit["reply"]

    for text in (
        "打开QQ 打开QQ 开始录屏",
        "开始录屏 开始录屏 打开QQ",
        "打开QQ 打开QQ 我说完了 中文语音指令，",
        "开始录屏 开始录屏",
    ):
        if text == "打开QQ 打开QQ 我说完了 中文语音指令，":
            assert parse_command(text)["action"] == {"action": "open_app", "appId": "qq"}
        elif text == "开始录屏 开始录屏":
            assert parse_command(text)["action"] == {"action": "start_screen_record"}
        else:
            hit = parse_command(text)
            assert hit["action"] is None and hit["rejected"] is True, text


def test_repeated_time_fragments_are_not_misreported_as_unlisted_app():
    real = "帮忙 打开 文件 资源 关系明天 明天 明天 15 分钟 就早上 最后一分钟"
    hit = parse_command(real)
    assert hit is not None and hit["rejected"] is True
    assert hit["action"] is None
    assert "重复混乱" in hit["reply"]
    # 只出现两次日期词且语义不同，不应被误判为病态重复。
    assert parse_command("明天下午三点提醒我开会") is None


def test_one_off_launch_and_record_requests_are_not_repetition_guard():
    from agent.computer_control import _ambiguous_repeated_control
    assert _ambiguous_repeated_control("打开QQ后开始录屏") is False
    assert _ambiguous_repeated_control("打开QQ") is False
    assert _ambiguous_repeated_control("开始录屏") is False
    assert parse_command("打开QQ")["action"] == {"action": "open_app", "appId": "qq"}
    assert parse_command("开始录屏")["action"] == {"action": "start_screen_record"}
    assert parse_command("停止录屏")["action"] == {"action": "stop_screen_record"}


def test_unlisted_app_rejected_but_unknown_sentence_passes():
    for text in ("打开 Photoshop", "打开钉钉", "打开QQ音乐", "打开设置",
                 "打开微信文件传输助手", "打开QQ浏览器",
                 "打开QQ 打开QQ音乐", "打开QQ 然后打开微信"):
        hit = parse_command(text)
        assert hit is not None and hit["rejected"] is True, text
        assert hit["action"] is None, text
    # 没有启动动词的普通提及不应被当成控制指令
    assert parse_command("微信里帮我发个消息") is None
    assert parse_command("QQ是什么") is None
    assert parse_command("QQ怎么注册") is None
    assert parse_command("北京QQ天气怎么样") is None
    assert parse_command("打开QQ 帮我发一条消息") is None
    # 打开日程/网页不是启动应用，不能被白名单解析劫持。
    assert parse_command("打开明天的日程") is None
    assert parse_command("打开这个网页") is None


@pytest.mark.parametrize("text", [
    "把我明天的日程删掉",
    "删除日程",
    "删除所有日程",
    "导航到天河机场",
    "读一下这个网页",
    "关闭当前网页",
    "关闭这个页面",
    "删除这个日程",
    "删除日程里的这条提醒",
    "结束导航",
    "帮我看看屏幕上写了什么",
    "明天下午三点加个会议",
    "今天天气怎么样",
    "用一句不超过30字的中文介绍你自己，不要调用任何工具。",
    "用简单的话解释一下什么是人工智能",
    "使用中文回答这个问题",
    # 否定控制不能按关键词执行成被否定的动作。
    "别静音",
    "不要暂停播放",
    "别截屏",
    "不要开始录屏",
    "别停止录屏",
    "我不想停止录屏",
    "我不想开始录屏",
    "怎么录屏",
    "录屏功能怎么用",
    "不要打开计算器",
    "别切歌",
    "不要帮我打开计算器",
    "请不要给我打开计算器",
    "我不希望你截屏",
    "不许你截屏",
    "不要执行截屏",
    "不要进行截屏",
    "不要按静音键",
    "不要把声音调大",
    "不要切换到下一首",
    "不要切到下一首",
    "不要跳下一首",
    "请别帮我打开记事本",
    "我不希望你在我参加一个非常重要的会议的时候顺便帮我打开计算器",
])
def test_nearby_non_computer_intents_not_hijacked(text):
    assert parse_command(text) is None


def test_r6_negation_does_not_block_later_positive_action():
    assert _action("别静音，打开记事本") == {
        "action": "open_app", "appId": "notepad",
    }
    assert _action("不要暂停，下一首") == {"action": "media_next"}
    assert _action("别打开计算器，打开记事本") == {
        "action": "open_app", "appId": "notepad",
    }


def test_empty_is_none():
    assert parse_command("") is None
    assert parse_command(None) is None


@pytest.fixture
def no_cloud(monkeypatch):
    async def _boom(*a, **k):
        raise AssertionError("电脑控制应在 LLM 前确定性返回")
    monkeypatch.setattr(A, "chat", _boom)
    monkeypatch.setenv("SHENGXING_LOCAL_ROUTER_ENABLED", "0")


def _sid():
    return "pc_test_" + uuid.uuid4().hex[:10]


def test_agent_returns_structured_action_without_cloud(no_cloud):
    res = A.asyncio.run(A.run_agent("打开计算器", _sid()))
    assert res["computer_action"] == {"action": "open_app", "appId": "calculator"}
    assert res["reply"]
    assert any(s.get("tool") == "computer_control" for s in res["steps"])


def test_agent_dangerous_request_returns_rejection(no_cloud):
    res = A.asyncio.run(A.run_agent("帮我关机", _sid()))
    assert res["computer_action"] is None
    assert "不能执行" in res["reply"]
    assert res["steps"] == []
