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

# 默认提取要求：先忠于屏幕上真实可见的文字，再做简短口语概括。
# 旧提示词强制寻找“标题、数据、结论、提醒”，模型在普通聊天页会用界面按钮
# 填充这些结构，甚至反复生成“打开微信这类提示信息”。不要再要求必须凑齐结构。
DEFAULT_PROMPT = (
    "这是一张电脑屏幕截图。请用自然的中文口语播报主窗口当前最重要的内容。"
    "先辨认占据大部分屏幕的主窗口，忽略桌宠、悬浮球、输入法候选栏和角落小头像。"
    "如果是聊天界面，概括最新一两条消息；如果是设置、数据或查询结果，读出关键项目和数字；"
    "如果是文章或网页，概括真实标题和要点。"
    "只依据实际可见文字，不要猜测或补全，不要重复同一句式，"
    "不要把快捷按钮、输入框或菜单里的文字当成文章标题，也不要编造屏幕上不存在的示例。"
    "如果屏幕没有可辨认的文字，才回答「没看清屏幕上的文字」。"
    "120字以内，不要分点，不要念网址，不要出现英文单词、缩写或代码。"
)

# 首次输出疑似套模板时，用更严格的转录要求重试一次。
RETRY_PROMPT = (
    "重新检查这张截图。不要概括成“页面主要讨论什么”，也不要使用“几个标题、数据或结论、"
    "这类提示信息、页面底部有一个提醒”等固定句式。只逐字读出主窗口中实际能看清的关键文字和数字；"
    "看不到就明确说没看清。不得重复同一句短语来凑长度，不得猜测任何不存在的内容。"
    "用不超过 100 字的中文回答。"
)

_UNRELIABLE_FALLBACK = "我没看清屏幕上的具体文字，可以把要读的窗口放大或停留在那个页面，再让我读一次。"

# 这些是旧模板幻觉里的典型片段；只有重复出现时才判定，避免误伤正常描述。
_TEMPLATE_MARKERS = (
    "这类提示信息", "数据或结论", "几个标题", "页面底部有一个提醒",
    "主要在讨论一些技术问题", "包括一些代码和编程",
)


def _looks_unreliable_vision_text(text: str) -> bool:
    """识别“反复引用同一短语/套模板”的低质量视觉输出。

    只拦截强信号，不因为回复短或含有“标题/提醒”等正常词就误杀。
    """
    compact = re.sub(r"\s+", "", text or "")
    if len(compact) < 20:
        return False

    # 同一引号片段出现 3 次及以上，基本是模型在循环填空。
    quoted = re.findall(r"[“\"「『]([^”\"」』]{2,40})[”\"」』]", text or "")
    counts: dict[str, int] = {}
    for phrase in quoted:
        key = re.sub(r"[，。；、\s]", "", phrase)
        if len(key) < 2:
            continue
        counts[key] = counts.get(key, 0) + 1
    if any(n >= 3 for n in counts.values()):
        return True

    marker_hits = sum(compact.count(marker) for marker in _TEMPLATE_MARKERS)
    return marker_hits >= 3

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
        text = await chat_with_image(img, prompt, provider=provider, temperature=0.1)
        # 自定义提示词可能用于特定识别任务，不套用默认读屏的模板重试策略。
        if not (req.prompt or "").strip() and _looks_unreliable_vision_text(text):
            logger.warning("屏幕读取：首次输出疑似模板幻觉，使用严格转录提示重试")
            retry = await chat_with_image(
                img, RETRY_PROMPT, provider=provider, temperature=0.0
            )
            if retry and not _looks_unreliable_vision_text(retry):
                text = retry
            else:
                text = _UNRELIABLE_FALLBACK
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception:
        logger.exception("屏幕读取：视觉模型调用失败")
        raise HTTPException(status_code=502, detail="没能看清屏幕内容，换个页面再试试")
    text = _clean_tech_words(text)   # 兜底：去掉英文技术词/网址，让朗读内容普通人能听懂
    if not text:
        text = _UNRELIABLE_FALLBACK
    return {"status": "ok", "data": {"text": text}}
