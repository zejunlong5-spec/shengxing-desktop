"""屏幕读取：前端截一张屏幕图 → 视觉模型提取页面关键信息 → 口语化文本，供前端朗读。

用户说「读一下屏幕 / 现在屏幕上有什么 / 念一下这个页面」时触发：
    渲染进程截主屏 → POST 本接口 → 拿到文本 → 走 TTS 朗读。
"""
import base64
import binascii
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from loguru import logger

from agent.llm import chat_with_image

router = APIRouter(prefix="/api/vision", tags=["视觉"])

# 默认提取要求：让视觉模型聚焦「占据大部分屏幕的主内容」，口语化输出。
DEFAULT_PROMPT = (
    "这是一张电脑屏幕截图。请找出画面里占据大部分屏幕、最主要的那个页面或窗口，"
    "提取它最关键、最值得听的信息：这个页面在讲什么、最重要的标题、数据、结论、待办或提醒。"
    "用口语化中文说出来，像跟人聊天一样，不要分点罗列，不要念字段名，不要出现英文或代码。"
    "控制在 120 字以内，关键数据用【】标注。"
    "绝对不要出现任何英文单词、缩写或字母（UI、API、URL、App、ID 这类都要换成中文），"
    "不要念网址，不要念标点符号。"
    "如果屏幕主要内容是空白、桌面或看不懂，就说「这个页面好像没有什么重要内容」。"
)

# 英文技术缩写 → 中文（模型偶尔不听话蹦英文，这里兜底替换；普通人听不懂这些词）
_TECH_WORD_MAP = {
    "ui": "界面", "api": "接口", "url": "网址", "html": "网页",
    "css": "样式", "json": "数据", "cpu": "处理器", "gpu": "显卡",
    "ram": "内存", "pdf": "文档", "gps": "定位", "usb": "接口",
    "wifi": "无线网", "app": "应用", "id": "编号", "ai": "人工智能",
}


def _clean_tech_words(text: str) -> str:
    """把视觉模型返回里的英文技术缩写替换成中文，并去掉网址，让朗读内容普通人能听懂。"""
    if not text:
        return text
    # 去掉 http(s) 链接，避免念一长串字母
    text = re.sub(r"https?://\S+", "", text)
    # 替换技术缩写：前后不是字母，避免误伤 GUI / MAIL 等包含关系
    for en, zh in _TECH_WORD_MAP.items():
        text = re.sub(
            rf"(?<![A-Za-z]){re.escape(en)}(?![A-Za-z])", zh, text, flags=re.IGNORECASE
        )
    # 清理替换后可能出现的多余空格
    text = re.sub(r"\s+", " ", text).strip()
    return text

# 图片体积上限（base64 后约 8MB，对应 JPEG 约 6MB，足够一张 1080p 截图）
_MAX_IMAGE_B64 = 8 * 1024 * 1024


class ReadScreenReq(BaseModel):
    image: str = Field(..., description="屏幕截图的 base64（可带 data: 前缀）")
    prompt: str = Field("", description="可选，自定义提取要求；为空用默认提示词")
    provider: str = Field("zhipu", description="视觉模型供应商，默认 zhipu（用 ZHIPU_API_KEY）")


@router.post("/read-screen")
async def read_screen(req: ReadScreenReq):
    img = (req.image or "").strip()
    if img.startswith("data:"):
        img = img.split(",", 1)[-1]
    # 校验是合法 base64，避免把脏数据传给模型
    try:
        base64.b64decode(img, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="图片数据不合法")
    if len(img) > _MAX_IMAGE_B64:
        raise HTTPException(status_code=400, detail="图片过大，请缩小后再试")
    prompt = (req.prompt or "").strip() or DEFAULT_PROMPT
    provider = (req.provider or "zhipu").strip().lower()
    try:
        text = await chat_with_image(img, prompt, provider=provider)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("屏幕读取：视觉模型调用失败")
        raise HTTPException(status_code=502, detail="没能看清屏幕内容，换个页面再试试")
    text = _clean_tech_words(text)   # 兜底：去掉英文技术词/网址，让朗读内容普通人能听懂
    return {"status": "ok", "data": {"text": text}}
