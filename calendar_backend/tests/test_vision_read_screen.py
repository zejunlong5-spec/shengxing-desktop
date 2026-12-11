"""屏幕读取：模板幻觉检测与重试边界。"""
from __future__ import annotations

import base64

import pytest

from routes import vision


TEMPLATE_TEXT = (
    "这个页面主要在讨论一些技术问题，包括一些代码和编程相关的信息。"
    "页面上有几个标题，如“打开微信这类提示信息”和“打开微信这类提示信息”。"
    "此外，还有一些数据或结论，例如“打开微信这类提示信息”和“打开微信这类提示信息”。"
    "页面底部有一个提醒，写着“打开微信这类提示信息”。"
)


def _req(prompt: str = "") -> vision.ReadScreenReq:
    # 1x1 PNG 即可；路由只校验 base64，真实模型在测试中被替换。
    png = base64.b64encode(b"fake-image-bytes").decode()
    return vision.ReadScreenReq(image=png, prompt=prompt)


def test_detects_repeated_template_hallucination():
    assert vision._looks_unreliable_vision_text(TEMPLATE_TEXT) is True


@pytest.mark.parametrize("text", [
    "Windows 主音量是百分之六十八，声行应用音量是百分之百，没有静音。",
    "页面标题是日程安排，下面有三条今天的会议，下午三点是项目评审。",
    "屏幕上显示明天去北京的高铁，最早一班七点出发，二等座还有票。",
    "没看清屏幕上的文字。",
])
def test_normal_specific_text_is_not_flagged(text):
    assert vision._looks_unreliable_vision_text(text) is False


@pytest.mark.asyncio
async def test_template_output_retried_and_uses_grounded_result(monkeypatch):
    calls = []

    async def fake_chat(image, prompt, **kwargs):
        calls.append((prompt, kwargs))
        return TEMPLATE_TEXT if len(calls) == 1 else "屏幕显示主音量百分之六十八，应用音量百分之百。"

    monkeypatch.setattr(vision, "chat_with_image", fake_chat)
    result = await vision.read_screen(_req())
    assert result["data"]["text"] == "屏幕显示主音量百分之六十八，应用音量百分之百。"
    assert len(calls) == 2
    assert calls[0][1]["temperature"] == 0.1
    assert calls[1][0] == vision.RETRY_PROMPT
    assert calls[1][1]["temperature"] == 0.0


@pytest.mark.asyncio
async def test_persistent_hallucination_returns_honest_fallback(monkeypatch):
    calls = []

    async def fake_chat(image, prompt, **kwargs):
        calls.append(prompt)
        return TEMPLATE_TEXT

    monkeypatch.setattr(vision, "chat_with_image", fake_chat)
    result = await vision.read_screen(_req())
    assert result["data"]["text"] == vision._UNRELIABLE_FALLBACK
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_empty_model_text_returns_fallback(monkeypatch):
    async def fake_chat(image, prompt, **kwargs):
        return "   "

    monkeypatch.setattr(vision, "chat_with_image", fake_chat)
    result = await vision.read_screen(_req())
    assert result["data"]["text"] == vision._UNRELIABLE_FALLBACK


@pytest.mark.asyncio
async def test_custom_prompt_does_not_trigger_default_retry(monkeypatch):
    calls = []

    async def fake_chat(image, prompt, **kwargs):
        calls.append(prompt)
        return TEMPLATE_TEXT

    monkeypatch.setattr(vision, "chat_with_image", fake_chat)
    await vision.read_screen(_req(prompt="只读出验证码"))
    assert len(calls) == 1
    assert calls[0] == "只读出验证码"
