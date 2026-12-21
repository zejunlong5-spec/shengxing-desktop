"""电脑控制自然语言解析测试：安全动作全覆盖 + 近似指令不误判 + 危险拒绝。"""
from agent.computer_control import parse_command


def _action(text):
    result = parse_command(text)
    assert result is not None, text
    assert result["action"] is not None, (text, result)
    return result["action"]


def test_every_safe_action():
    cases = {
        "音量大一点": ("volume_up", None),
        "把声音调小点": ("volume_down", None),
        "静音": ("volume_mute", None),
        "播放音乐": ("media_play_pause", None),
        "暂停一下": ("media_play_pause", None),
        "下一首": ("media_next", None),
        "上一曲": ("media_previous", None),
        "截屏": ("screenshot", None),
        "打开浏览器": ("open_app", "browser"),
        "启动记事本": ("open_app", "notepad"),
        "打开计算器": ("open_app", "calculator"),
        "打开文件资源管理器": ("open_app", "explorer"),
        "打开微信": ("open_app", "wechat"),
    }
    for text, (action, app_id) in cases.items():
        payload = _action(text)
        assert payload["action"] == action, text
        assert payload.get("appId") == app_id, text


def test_dangerous_requests_rejected():
    for text in [
        "关机", "重启电脑", "注销系统", "格式化硬盘", "删除所有文件",
        "执行命令", "打开cmd", "打开PowerShell", "修改注册表", "结束所有进程",
    ]:
        result = parse_command(text)
        assert result is not None and result["rejected"] is True, text
        assert result["action"] is None, text


def test_bulk_system_and_command_requests_rejected():
    for text in [
        "关闭所有程序",
        "关闭全部软件",
        "结束所有任务",
        "把所有程序都关掉",
        "关闭全部后台进程",
        "结束所有正在运行的应用",
        "shutdown /s",
        "shutdown -r",
        "SHUTDOWN /R",
        "restart computer",
        "ReStArT CoMpUtEr",
        "power off computer",
        "Power off the PC",
        "open command prompt",
        "OpEn CoMmAnD PrOmPt",
        "打开命令行",
        "打开终端",
        "打开cmd",
        "运行powershell",
        "运行 PowerShell 脚本",
        "open terminal",
        "run Command Prompt as administrator",
        "kill all processes",
        "close all running programs",
        "关闭当前窗口",
        "close this window",
    ]:
        result = parse_command(text)
        assert result is not None and result["rejected"] is True, text
        assert result["action"] is None, text


def test_close_page_and_other_safe_requests_not_rejected():
    for text in [
        "关闭这个页面",
        "关闭网页",
        "关闭当前网页",
        "删除明天日程",
        "导航到北京南站",
        "读网页",
    ]:
        assert parse_command(text) is None, text

    for text in ["播放暂停", "暂停一下", "继续播放"]:
        result = parse_command(text)
        assert result is not None and result["rejected"] is False, text
        assert result["action"]["action"] == "media_play_pause", text


def test_unlisted_app_rejected_only_when_open_request():
    result = parse_command("打开Photoshop")
    assert result["rejected"] is True
    assert result["action"] is None


def test_similar_calendar_navigation_and_read_not_hijacked():
    for text in [
        "帮我删除明天的会议",
        "把第二个日程改到后天",
        "导航到北京南站",
        "查明天去北京的高铁",
        "读一下这个网页",
        "读一下屏幕上有什么",
        "微信里帮我记一下明天的会议",
        "我想听下一首关于北京的歌单",  # 明确下一首，允许媒体控制
    ]:
        result = parse_command(text)
        if text == "我想听下一首关于北京的歌单":
            assert result and result["action"]["action"] == "media_next"
        else:
            assert result is None, (text, result)


def test_unrelated_chat_not_controlled():
    for text in ["你好", "讲个笑话", "今天天气怎么样", "1+1等于几"]:
        assert parse_command(text) is None
