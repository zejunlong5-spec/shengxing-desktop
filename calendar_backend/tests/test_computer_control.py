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
    ("打开微信", {"action": "open_app", "appId": "wechat"}),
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
])
def test_dangerous_requests_rejected(text):
    hit = parse_command(text)
    assert hit is not None, f"危险请求未被拦截: {text}"
    assert hit["rejected"] is True
    assert hit["action"] is None


def test_unlisted_app_rejected_but_unknown_sentence_passes():
    hit = parse_command("打开 Photoshop")
    assert hit is not None and hit["rejected"] is True
    # 没有启动动词的普通提及不应被当成控制指令
    assert parse_command("微信里帮我发个消息") is None


@pytest.mark.parametrize("text", [
    "把我明天的日程删掉",
    "删除日程",
    "删除所有日程",
    "导航到天河机场",
    "读一下这个网页",
    "关闭当前网页",
    "关闭这个页面",
    "结束导航",
    "帮我看看屏幕上写了什么",
    "明天下午三点加个会议",
    "今天天气怎么样",
])
def test_nearby_non_computer_intents_not_hijacked(text):
    assert parse_command(text) is None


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
