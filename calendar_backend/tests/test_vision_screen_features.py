"""读屏完整模式（mode=full）与识屏（/recognize-screen）路由测试。

视觉模型、本地 OCR、本地检测均用 monkeypatch 替身，不联网、不花额度。
"""
from __future__ import annotations

import base64

import pytest
from fastapi import HTTPException

from routes import vision


def _b64(data: bytes = b"fake-image-bytes") -> str:
    return base64.b64encode(data).decode()


# ── 完整读屏（mode="full"） ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_full_read_uses_ocr_verbatim_without_polish(monkeypatch):
    ocr_text = "课程表\n→\n高等数学 周三 第一节\n大学英语 周四 第三节\n·\n点击查看详情"
    polish_calls = []

    async def fake_ocr(_image_bytes):
        return ocr_text

    async def fail_polish(*args, **kwargs):
        polish_calls.append(1)
        raise AssertionError("完整读屏不应调用摘要润色")

    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)
    monkeypatch.setattr(vision, "_ocr_polish", fail_polish)

    resp = await vision.read_screen(vision.ReadScreenReq(image=_b64(), mode="full"))
    assert resp["data"]["source"] == "ocr_local_full"
    assert resp["data"]["truncated"] is False
    assert resp["data"]["text"] == "课程表，高等数学 周三 第一节，大学英语 周四 第三节，点击查看详情"
    assert polish_calls == []


@pytest.mark.asyncio
async def test_full_read_truncates_long_screen_with_honest_note(monkeypatch):
    ocr_text = "\n".join(f"这是屏幕上第{i}行真实的文字内容" for i in range(300))

    async def fake_ocr(_image_bytes):
        return ocr_text

    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)
    resp = await vision.read_screen(vision.ReadScreenReq(image=_b64(), mode="full"))
    data = resp["data"]
    assert data["source"] == "ocr_local_full"
    assert data["truncated"] is True
    assert data["text"].endswith("。屏幕上内容比较多，先读到这里。")
    assert len(data["text"]) <= vision._FULL_READ_LIMIT + 20


@pytest.mark.asyncio
async def test_full_read_falls_back_to_vlm_verbatim_when_ocr_empty(monkeypatch):
    calls = []

    async def no_ocr(_image_bytes):
        return ""

    async def fake_vision(image, prompt, **kwargs):
        calls.append((image, prompt, kwargs))
        return "登录页面，用户名输入框，密码输入框，登录按钮"

    monkeypatch.setattr(vision, "_try_ocr_local", no_ocr)
    monkeypatch.setattr(vision, "chat_with_image", fake_vision)

    img = _b64()
    resp = await vision.read_screen(vision.ReadScreenReq(image=img, mode="full"))
    assert resp["data"]["source"] == "vlm_cloud_full"
    assert resp["data"]["text"] == "登录页面，用户名输入框，密码输入框，登录按钮"
    assert len(calls) == 1
    assert calls[0][1] == vision.FULL_READ_PROMPT
    assert calls[0][2]["max_tokens"] == 900


@pytest.mark.asyncio
async def test_summary_mode_remains_default(monkeypatch):
    """不传 mode 时保持旧行为：走 OCR + LLM 润色摘要，避免破坏已有调用方。"""
    polish_calls = []

    async def fake_ocr(_image_bytes):
        return "屏幕上的第一行真实文字内容写得长一些\n屏幕上的第二行真实文字内容也写得长一些"

    async def fake_polish(text, prompt):
        polish_calls.append(text)
        return "这是默认摘要模式的结果。"

    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)
    monkeypatch.setattr(vision, "_ocr_polish", fake_polish)
    resp = await vision.read_screen(vision.ReadScreenReq(image=_b64()))
    assert resp["data"]["source"] == "ocr_local"
    assert resp["data"]["text"] == "这是默认摘要模式的结果。"
    assert len(polish_calls) == 1


# ── 识屏（/recognize-screen） ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_recognize_screen_uses_vlm_with_screen_prompt(monkeypatch):
    calls = []

    async def fake_vision(image, prompt, **kwargs):
        calls.append((prompt, kwargs))
        return "这是微信的聊天窗口，正在和老同学聊天，中间是一张猫的照片。"

    monkeypatch.setattr(vision, "chat_with_image", fake_vision)
    resp = await vision.recognize_screen(vision.RecognizeScreenReq(image=_b64()))
    assert resp["data"]["kind"] == "screen"
    assert resp["data"]["source"] == "vlm_cloud"
    assert "微信" in resp["data"]["text"]
    assert calls[0][0] == vision.SCREEN_RECOGNIZE_PROMPT
    assert calls[0][1]["provider"] == "zhipu"


@pytest.mark.asyncio
async def test_recognize_screen_falls_back_to_local_scene_and_ocr(monkeypatch):
    async def fail_vision(*args, **kwargs):
        raise RuntimeError("offline")

    def fake_scene(_image_bytes):
        return {"available": True, "text": "画面里有一个杯子。", "items": ["cup"], "brightness": 0.5, "color": "白色"}

    async def fake_ocr(_image_bytes):
        return "杯子 保温杯\n耐高温"

    monkeypatch.setattr(vision, "chat_with_image", fail_vision)
    monkeypatch.setattr(vision, "_describe_scene_local", fake_scene)
    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)

    resp = await vision.recognize_screen(vision.RecognizeScreenReq(image=_b64()))
    data = resp["data"]
    assert data["source"] == "local_detect+ocr"
    assert "杯子" in data["text"]
    assert "耐高温" in data["text"]
    assert data["items"] == ["cup"]


@pytest.mark.asyncio
async def test_recognize_screen_treats_template_output_as_unreliable_and_falls_back(monkeypatch):
    template = (
        "页面主要有几个标题，如“打开微信这类提示信息”和“打开微信这类提示信息”。"
        "还有一些数据或结论，例如“打开微信这类提示信息”，页面底部有一个提醒。"
    )

    async def fake_vision(*args, **kwargs):
        return template

    def fake_scene(_image_bytes):
        return {"available": False}

    async def fake_ocr(_image_bytes):
        return "会议纪要\n周五下午三点"

    monkeypatch.setattr(vision, "chat_with_image", fake_vision)
    monkeypatch.setattr(vision, "_describe_scene_local", fake_scene)
    monkeypatch.setattr(vision, "_try_ocr_local", fake_ocr)

    resp = await vision.recognize_screen(vision.RecognizeScreenReq(image=_b64()))
    assert resp["data"]["source"] == "ocr_local_fallback"
    assert "周五下午三点" in resp["data"]["text"]


@pytest.mark.asyncio
async def test_recognize_screen_rejects_invalid_base64():
    with pytest.raises(HTTPException) as exc:
        await vision.recognize_screen(vision.RecognizeScreenReq(image="@@@not-base64@@@"))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_recognize_screen_503_when_everything_unavailable(monkeypatch):
    async def fail_vision(*args, **kwargs):
        raise RuntimeError("offline")

    def fake_scene(_image_bytes):
        return None

    async def no_ocr(_image_bytes):
        return ""

    monkeypatch.setattr(vision, "chat_with_image", fail_vision)
    monkeypatch.setattr(vision, "_describe_scene_local", fake_scene)
    monkeypatch.setattr(vision, "_try_ocr_local", no_ocr)

    with pytest.raises(HTTPException) as exc:
        await vision.recognize_screen(vision.RecognizeScreenReq(image=_b64()))
    assert exc.value.status_code == 503