"""屏幕描述工具（VLM）的注册与降级（2026-12-29 新增）

真实调用需要视觉模型密钥与联网，故这里只测：注册、label、截屏失败时降级不抛异常。
"""

import PIL.ImageGrab as IG

import agent.tools as T


def test_describe_screen_registered():
    names = [t["function"]["name"] for t in T.get_tools()]
    assert "describe_screen" in names
    assert T.get_tool_label("describe_screen")


def test_describe_screen_grab_failure_degrades(monkeypatch):
    def boom():
        raise OSError("no display available")

    monkeypatch.setattr(IG, "grab", boom)
    out = T._describe_screen({}, "")
    assert '"ok": false' in out
    assert "屏幕" in out


def test_describe_screen_with_question_key_absent(monkeypatch):
    def boom():
        raise OSError("x")

    monkeypatch.setattr(IG, "grab", boom)
    # args 里没有 question 也不能炸
    out = T._describe_screen({}, "")
    assert '"ok": false' in out
