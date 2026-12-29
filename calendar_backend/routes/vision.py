"""屏幕读取：前端截一张屏幕图 → 本地 RapidOCR 离线识别 → LLM 口语化润色 → 朗读。

省钱策略：
1. 先走 RapidOCR 本地（零成本，< 1s）
2. 识别出文字 → 走 LLM 轻量润色（glm-5.3-flash，token 极少）
3. 识别失败（图表/复杂布局/空白）→ fallback 到云端 VLM（默认 glm-4v-flash，免费额度可用；可用 ZHIPU_VISION_MODEL 覆盖）

用户说「读一下屏幕 / 现在屏幕上有什么 / 念一下这个页面」时触发：
    渲染进程截主屏 → POST 本接口 → 拿到文本 → 走 TTS 朗读。
"""
import base64
import binascii
import io
import re
import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from loguru import logger

from agent.llm import chat_with_image, chat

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

# 完整读屏（mode="full"）：把 OCR 按阅读顺序重排后的全部文字读出来，不概括、不省略。
# 上限避免一张密密麻麻的代码/表格读上十分钟；超出时在结尾如实提示先读到这里。
_FULL_READ_LIMIT = 1500
FULL_READ_PROMPT = (
    "这是一张电脑屏幕截图。请把画面上所有能看清的文字按从上到下、从左到右的顺序逐字读出来，"
    "不要概括、不要省略、不要改写、不要补充不存在的内容。保留数字和关键标点。"
    "忽略桌宠、悬浮球等悬浮图标。看不清的字就说“看不清”，不要猜。不要念网址。"
)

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

def _compact_ocr_text(ocr_text: str, limit: int = 300) -> str:
    """把 OCR 原文压成一段可直接朗读的文字（润色超时时的降级用）。

    丢掉单字符图标（"→"、"α"、"8" 这类）和纯符号碎片——它们在屏幕上是有意义的
    控件符号，念出来只是噪音；保留有实际内容的行，用逗号连成一段。
    """
    parts: list[str] = []
    for line in (ocr_text or "").splitlines():
        s = line.strip()
        if len(s) < 2:
            continue
        if not re.search(r"[\w\u4e00-\u9fff]", s):
            continue
        parts.append(s)
    return "，".join(parts)[:limit]


# LLM 润色的等待上限。实测该 provider 单次调用可达 16s，而读屏是"用户按一下就等"
# 的交互，等太久体验崩坏。超时就直接播报 OCR 原文（已按阅读顺序重排、已过滤图标）。
_POLISH_TIMEOUT_S = 6.0

# 图片体积上限（base64 后约 8MB，对应 JPEG 约 6MB，足够一张 1080p 截图）
_MAX_IMAGE_B64 = 8 * 1024 * 1024

# RapidOCR 全局单例（懒加载，避免 import 时就占内存）
_ocr_instance = None
# 最近一次加载失败的原因（None 表示没失败过 / 已成功）。
# 工具层靠它区分「组件没装好」和「这次识别出错」，避免把缺依赖说成「稍后再试」。
_ocr_error: str | None = None


def _get_ocr():
    global _ocr_instance, _ocr_error
    if _ocr_instance is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_instance = RapidOCR()
            _ocr_error = None
            logger.info("RapidOCR 加载成功")
        except Exception as e:  # noqa: BLE001
            _ocr_error = f"{type(e).__name__}: {e}"
            logger.warning(f"RapidOCR 加载失败: {e}")
    return _ocr_instance


def ocr_missing_reason() -> str | None:
    """OCR 组件没装好时返回原因（给工具层/巡检如实播报用），装好了返回 None。"""
    if _get_ocr() is not None:
        return None
    return _ocr_error or "RapidOCR 未安装"


def _rows_of(blocks: list[dict]) -> list[dict]:
    """把一组块排成阅读顺序：先按 y 聚行，行内按 x 从左到右。"""
    if not blocks:
        return []
    avg_h = sum(b["h"] for b in blocks) / len(blocks)
    tol = max(avg_h * 0.6, 4.0)  # 中心点相距不足 0.6 行高 → 视为同一行
    blocks = sorted(blocks, key=lambda b: (b["cy"], b["cx"]))
    rows: list[list] = []
    for b in blocks:
        if rows and abs(b["cy"] - rows[-1][0]) <= tol:
            rows[-1][1].append(b)
        else:
            rows.append([b["cy"], [b]])
    out: list[dict] = []
    for _, row in rows:
        row.sort(key=lambda b: b["cx"])
        out.extend(row)
    return out


def _sort_ocr_by_reading_order(result, image_width: float | None = None) -> list[str]:
    """把 RapidOCR 的检测结果按人眼阅读顺序重排。

    RapidOCR 输出的顺序取决于检测框生成顺序，不是阅读顺序。直接拼接会让朗读
    内容在屏幕上乱跳。更麻烦的是电脑屏幕普遍是多栏布局（左侧导航 + 主内容 +
    右侧栏），只按"从上到下"排会把三栏文字串着念。

    这里用三层启发式，零额外依赖：
    1. 全宽块（顶部标题栏、通栏横幅）单独提前念；
    2. 其余窄块按垂直空白带切列，块最多的列（主内容）先念，其余按左→右；
    3. 每列内部按 y 聚行、行内按 x 排。

    切不出列（单栏文档、聊天窗口）时自动退回纯 y 主序，与旧行为一致。
    拿不到坐标的条目不会丢，追加在最后。
    """
    blocks: list[dict] = []
    unknown: list[str] = []
    for item in result or []:
        if len(item) < 2:
            continue
        text = str(item[1]).strip()
        if not text:
            continue
        try:
            xs = [float(p[0]) for p in item[0]]
            ys = [float(p[1]) for p in item[0]]
            if not xs or not ys:
                raise ValueError
        except (TypeError, ValueError, IndexError, KeyError):
            unknown.append(text)  # 无坐标 → 末尾追加，不丢字
            continue
        blocks.append(
            {
                "text": text,
                "x0": min(xs),
                "x3": max(xs),
                "cy": sum(ys) / len(ys),
                "cx": sum(xs) / len(xs),
                "h": max(ys) - min(ys),
            }
        )

    if not blocks:
        return unknown
    if len(blocks) == 1:
        return [blocks[0]["text"]] + unknown

    total_w = float(image_width or 0) or max(b["x3"] for b in blocks)
    if total_w <= 0:
        total_w = 1.0

    # ── 1) 全宽块单独前置（标题栏、搜索框、通栏横幅） ──
    wide = [b for b in blocks if b["x3"] - b["x0"] >= total_w * 0.5]
    narrow = [b for b in blocks if b["x3"] - b["x0"] < total_w * 0.5]

    # ── 2) 窄块按垂直空白带切列 ──
    columns: list[list[dict]] = [narrow] if narrow else []
    if len(narrow) >= 4:
        spans = sorted((b["x0"], b["x3"]) for b in narrow)
        cuts: list[float] = []
        reach = spans[0][1]
        for x0, x3 in spans[1:]:
            if x0 - reach > total_w * 0.06:  # 超过 6% 屏宽的空隙 → 视为栏边界
                cuts.append((reach + x0) / 2)
            reach = max(reach, x3)
        if cuts:
            buckets: list[list[dict]] = [[] for _ in range(len(cuts) + 1)]
            for b in narrow:
                idx = 0
                while idx < len(cuts) and b["cx"] > cuts[idx]:
                    idx += 1
                buckets[idx].append(b)
            buckets = [bk for bk in buckets if bk]
            if len(buckets) > 1:
                # 主列＝"跨度最宽且块最多"的那列（主内容区通常又宽又密；
                # 只按块数会把密集的左导航误当成主内容，先念一串菜单）
                def _weight(bk: list[dict]) -> float:
                    span = max(b["x3"] for b in bk) - min(b["x0"] for b in bk)
                    return span * len(bk)

                main = max(buckets, key=_weight)
                rest = sorted(
                    [bk for bk in buckets if bk is not main],
                    key=lambda bk: min(b["cx"] for b in bk),
                )
                columns = [main] + rest

    # ── 3) 逐段复位 ──
    ordered: list[dict] = []
    if wide:
        ordered.extend(_rows_of(wide))
    for col in columns:
        ordered.extend(_rows_of(col))

    return [b["text"] for b in ordered] + unknown


async def _try_ocr_local(image_bytes: bytes) -> str | None:
    """本地 RapidOCR 识别屏幕截图文字。

    Returns:
        拼接后的文本（≥ 30 字符才算命中），None 表示识别失败/文字太少。
    """
    ocr = _get_ocr()
    if ocr is None:
        return None
    try:
        # RapidOCR 吃 PIL Image 或 numpy array 或 bytes
        import numpy as np
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes))
        arr = np.array(img)
        result, _ = await asyncio.to_thread(ocr, arr)
        if not result:
            return None
        # 按坐标重排成阅读顺序，再拼接（否则多栏界面会串着念）
        lines = _sort_ocr_by_reading_order(result, image_width=arr.shape[1])
        text = "\n".join(lines).strip()
        logger.info(f"RapidOCR: {len(lines)} 行, {len(text)} chars（已按阅读顺序重排）")
        return text if text else None
    except Exception as e:  # noqa: BLE001
        logger.warning(f"RapidOCR 执行异常: {e}")
        return None


def _describe_scene_local(image_bytes: bytes) -> dict | None:
    """本地离线场景描述（YOLOX 物体检测 + 明暗 + 主色）。

    单独包一层是为了让单测可以 monkeypatch，不必依赖模型文件是否在位。
    任何异常都吞掉并返回 None——识物还有 OCR 和 503 两条退路。
    """
    try:
        from object_detect import describe_scene

        return describe_scene(image_bytes)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"本地离线识物异常: {e}")
        return None


async def _ocr_polish(ocr_text: str, original_prompt: str) -> str:
    """用 LLM 把 OCR 原文润色成口语化文本（glm-5.3-flash，token 极少）。

    OCR 原文是一堆按行拼接的文字，可能有乱码、残缺、换行很乱。
    让 LLM 整理成自然口语播报，不重新"看"图。
    """
    polish_prompt = (
        f"以下是本地 OCR 识别一张电脑屏幕截图得到的文字（可能有乱码、换行错乱）：\n"
        f"```\n{ocr_text[:1500]}\n```\n\n"
        f"请把这些文字整理成自然的中文口语播报。{original_prompt}\n"
        f"只依据上面 OCR 原文，不要猜测没识别到的内容。120 字以内。"
    )
    msgs = [{"role": "user", "content": polish_prompt}]
    result = await chat(msgs, temperature=0.1, max_tokens=200, tools=None)
    # chat() 返回 LLMResponse，正常回答在 .content；关掉 thinking 后推理模型也能正常返回
    text = getattr(result, "content", "") or str(result)
    if text.startswith("LLMResponse("):
        # fallback：实在拿不到 content，尝试 raw.choices[0].message.reasoning_content
        try:
            raw = getattr(result, "raw", None)
            if raw and raw.choices:
                text = (raw.choices[0].message.reasoning_content or "").strip() or text
        except Exception:
            pass
    return text.strip()


class ReadScreenReq(BaseModel):
    image: str = Field(..., description="屏幕截图的 base64（可带 data: 前缀）")
    prompt: str = Field("", description="可选，自定义提取要求；为空用默认提示词")
    provider: str = Field("zhipu", description="视觉模型供应商，默认 zhipu（用 ZHIPU_API_KEY）")
    # summary：概括要点（默认，兼容旧调用）；full：把屏幕上能看清的文字完整读一遍（不概括、不省略）
    mode: str = Field("summary", description="summary=概括要点；full=完整读出屏幕文字")


@router.post("/read-screen")
async def read_screen(req: ReadScreenReq):
    img = (req.image or "").strip()
    if img.startswith("data:"):
        img = img.split(",", 1)[-1]
    # 校验是合法 base64，避免把脏数据传给模型
    try:
        image_bytes = base64.b64decode(img, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="图片数据不合法")
    if len(img) > _MAX_IMAGE_B64:
        raise HTTPException(status_code=400, detail="图片过大，请缩小后再试")
    prompt = (req.prompt or "").strip() or DEFAULT_PROMPT
    provider = (req.provider or "zhipu").strip().lower()
    mode = (req.mode or "summary").strip().lower()

    # ── Phase 1: 本地 RapidOCR（零成本） ──
    ocr_text = await _try_ocr_local(image_bytes)

    # ── 完整读屏：把 OCR 全文直接读出来（零额外成本、零 LLM 幻觉、不概括不省略） ──
    if mode == "full":
        if ocr_text and re.search(r"[\w\u4e00-\u9fff]", ocr_text):
            joined = _compact_ocr_text(ocr_text, limit=100000)
            truncated = len(joined) > _FULL_READ_LIMIT
            text = joined[:_FULL_READ_LIMIT].rstrip("，,、 ")
            if truncated:
                text = (text or joined[:10]) + "。屏幕上内容比较多，先读到这里。"
            logger.info(f"完整读屏: RapidOCR 全文 {len(joined)} chars → 读取 {len(text)} chars")
            return {"status": "ok", "data": {
                "text": text, "source": "ocr_local_full", "truncated": truncated,
            }}
        # OCR 没认出字（图片型页面/纯图像）：让视觉模型逐字读一遍
        logger.info(f"完整读屏: OCR 未命中 → fallback VLM 逐字读 (provider={provider})")
        try:
            text = await chat_with_image(
                img, FULL_READ_PROMPT, provider=provider, temperature=0.0, max_tokens=900
            )
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e))
        except Exception:
            logger.exception("完整读屏：视觉模型调用失败")
            raise HTTPException(status_code=502, detail="没能看清屏幕内容，换个页面再试试")
        text = _clean_tech_words((text or "").strip())
        if not text:
            text = _UNRELIABLE_FALLBACK
        return {"status": "ok", "data": {"text": text, "source": "vlm_cloud_full", "truncated": False}}

    if ocr_text and len(ocr_text.strip()) >= 30:
        # OCR 识别出足够文字 → 用 LLM 轻量润色（glm-5.3-flash token 极少）
        logger.info(f"屏幕读取: RapidOCR 命中 ({len(ocr_text)} chars) → LLM 润色")
        try:
            polished = await asyncio.wait_for(
                _ocr_polish(ocr_text, prompt), timeout=_POLISH_TIMEOUT_S
            )
            text = polished or _compact_ocr_text(ocr_text)
        except asyncio.TimeoutError:
            # 润色太慢不等了：读屏是交互动作，宁可播报毛坯也不能让人干等
            logger.warning(
                f"屏幕读取: LLM 润色超过 {_POLISH_TIMEOUT_S}s，降级播报 OCR 原文"
            )
            text = _compact_ocr_text(ocr_text)
        except Exception as _pe:  # noqa: BLE001
            logger.warning(f"OCR 润色失败，用原文: {_pe}")
            text = _compact_ocr_text(ocr_text)
        text = _clean_tech_words(text)
        return {"status": "ok", "data": {"text": text, "source": "ocr_local"}}

    # ── Phase 2: fallback 到云端 VLM ──
    logger.info(f"屏幕读取: OCR 未命中 → fallback VLM (provider={provider})")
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
    return {"status": "ok", "data": {"text": text, "source": "vlm_cloud"}}


# ── 二维码解码（扫码读出）：独立窗口「扫码」页签调用 ────────────────────
# 纯本地 OpenCV QRCodeDetector，零成本、离线可用，不调大模型。
class DecodeQrReq(BaseModel):
    image: str = Field(..., description="含二维码的图片 base64（可带 data: 前缀）")


def _norm_barcode_format(raw: str) -> str:
    """把 zxingcpp 的格式枚举（BarcodeFormat.EAN13 / EAN-13）归一成 EAN-13 这种写法。"""
    fmt = str(raw or "").rsplit(".", 1)[-1].strip()
    aliases = {
        "EAN13": "EAN-13", "EAN8": "EAN-8", "UPCA": "UPC-A", "UPCE": "UPC-E",
        "CODE128": "Code128", "CODE39": "Code39", "CODE93": "Code93",
        "ITF": "ITF", "CODABAR": "Codabar", "PDF417": "PDF417",
        "DATAMATRIX": "DataMatrix", "AZTEC": "Aztec", "QRCODE": "QR",
    }
    up = fmt.upper().replace("-", "").replace("_", "")
    return aliases.get(up, fmt or "未知")


def _barcode_format_label(fmt: str) -> str:
    """给盲人/老人念的条码类型说明。"""
    f = _norm_barcode_format(fmt)
    if f in ("EAN-13", "EAN-8", "UPC-A", "UPC-E"):
        return f"商品条码 {f}"
    if f in ("Code128", "Code39", "Code93", "ITF", "Codabar"):
        return f"一维条码 {f}"
    return f"条码 {f}"


def _decode_barcodes(image_bytes: bytes) -> list[dict]:
    """离线识别一维条码 / 常见二维码（ZXing-C++，零成本；不可用时返回空列表）。

    返回 [{"text": 内容, "format": "EAN-13" ...}]，按识别顺序去重。
    优先用 zxingcpp（EAN-13/Code128/UPC/Code39/ITF 都支持），cv2.barcode 在该
    OpenCV 构建上实测对标准 EAN-13 返回 False，只作兜底。
    """
    out: list[dict] = []
    seen: set[str] = set()
    try:
        import zxingcpp
        from PIL import Image

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        for r in zxingcpp.read_barcodes(img):
            txt = (getattr(r, "text", "") or "").strip()
            if not txt or txt in seen:
                continue
            seen.add(txt)
            out.append({"text": txt, "format": _norm_barcode_format(getattr(r, "format", ""))})
        if out:
            return out
    except Exception as e:  # noqa: BLE001
        logger.debug(f"zxing 条码识别不可用/未命中: {e}")
    try:
        import cv2
        import numpy as np
        from PIL import Image

        arr = np.array(Image.open(io.BytesIO(image_bytes)).convert("RGB"))
        bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        det = cv2.barcode.BarcodeDetector()
        ok, decoded, types = det.detectAndDecodeWithType(bgr)
        if ok:
            for txt, typ in zip(decoded or (), types or ()):
                txt = (txt or "").strip()
                if txt and txt not in seen:
                    seen.add(txt)
                    out.append({"text": txt, "format": _norm_barcode_format(typ)})
    except Exception:  # noqa: BLE001
        pass
    return out


def _decode_qr_bytes(image_bytes: bytes) -> str | None:
    """解一张图里的二维码，返回内容；没有/解不出返回 None。

    先原图直解，失败再试灰度 + 大津二值（摄像头逆光、屏幕翻拍时对比度低）；
    OpenCV 没解出时再用 zxingcpp 兜底（更抗畸变）。
    """
    try:
        import cv2
        import numpy as np
        from PIL import Image

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        arr = np.array(img)
        bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        det = cv2.QRCodeDetector()
        data, _pts, _straight = det.detectAndDecode(bgr)
        if data and data.strip():
            return data.strip()
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        data, _pts, _straight = det.detectAndDecode(gray)
        if data and data.strip():
            return data.strip()
        _ret, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        data, _pts, _straight = det.detectAndDecode(binary)
        if data and data.strip():
            return data.strip()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"二维码解码异常: {e}")
    # 兜底：zxingcpp 读二维码
    for code in _decode_barcodes(image_bytes):
        if "QR" in code["format"].upper():
            return code["text"]
    return None


@router.post("/decode-qr")
async def decode_qr(req: DecodeQrReq):
    img = (req.image or "").strip()
    if img.startswith("data:"):
        img = img.split(",", 1)[-1]
    try:
        image_bytes = base64.b64decode(img, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="图片数据不合法")
    if len(img) > _MAX_IMAGE_B64:
        raise HTTPException(status_code=400, detail="图片过大，请缩小后再试")
    text = await asyncio.to_thread(_decode_qr_bytes, image_bytes)
    if not text:
        codes = await asyncio.to_thread(_decode_barcodes, image_bytes)
        if codes:
            code = codes[0]
            return {
                "status": "ok",
                "data": {
                    "found": True, "text": code["text"][:1000],
                    "kind": "barcode", "format": code["format"],
                },
            }
        return {"status": "ok", "data": {"found": False, "text": "", "kind": "none"}}
    kind = "link" if re.match(r"^https?://", text, re.I) else "text"
    return {"status": "ok", "data": {"found": True, "text": text[:1000], "kind": kind}}


# ── 识物（任意物品/标签/场景识别；二维码仍走本地解码） ─────────────────
# 视觉识别独立窗口「🔍 识物」页签调用：
#   1) 先本地 OpenCV 解二维码（保留扫码读出能力，不联网、零成本）
#   2) 不是二维码 → 调智谱视觉大模型（默认 glm-4v-flash；用户 key 实测 glm-4v-plus 余额不足 429）用口语说出是什么
#   3) 视觉模型不可用（断网/没 key）→ 本地 YOLOX 离线识物（object_detect.py）+ 画面明暗/主色，
#      同时用本地 OCR 读出包装/标签上的文字；全部不可用才如实报错
class RecognizeObjectReq(BaseModel):
    image: str = Field(..., description="要识别的图片 base64（可带 data: 前缀）")


OBJECT_PROMPT = (
    "你是给视障人士和老年人用的识物助手。请用简短自然的中文口语说清这张图片里是什么东西。"
    "先直接说物品或场景的名称，再说最明显的特征（颜色、牌子、数量、状态）和可能的用途；"
    "如果是药品、食品、电器或日用品，读出包装上能看清的关键信息（品名、规格、用法用量、保质期、警告）；"
    "如果是文字、告示或菜单，读出关键内容；看不清或不确定就说不确定，不要编造。"
    "80字以内，不要分点，不要念网址，不要出现英文单词或缩写。"
)

BARCODE_PROMPT = (
    "这张图上的条形码已识别为 {code}（{label}）。请只根据包装上能看清的文字，用80字以内中文口语"
    "说出商品名称、品牌、规格等关键信息；如果图里只有条形码、没有可读的包装文字，就只回答“只看到条形码”，"
    "绝对不要猜测或编造商品信息。不要念网址，不要出现英文单词或缩写。"
)


@router.post("/recognize-object")
async def recognize_object(req: RecognizeObjectReq):
    img = (req.image or "").strip()
    data_url = None
    if img.startswith("data:"):
        data_url = img
        img = img.split(",", 1)[-1]
    try:
        image_bytes = base64.b64decode(img, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="图片数据不合法")
    if len(img) > _MAX_IMAGE_B64:
        raise HTTPException(status_code=400, detail="图片过大，请缩小后再试")

    # 1) 二维码优先（本地解码，离线可用）
    qr = await asyncio.to_thread(_decode_qr_bytes, image_bytes)
    if qr:
        qr_kind = "link" if re.match(r"^https?://", qr, re.I) else "text"
        return {
            "status": "ok",
            "data": {
                "found": True, "kind": "qr", "qr_kind": qr_kind,
                "text": qr[:1000], "source": "local_qr",
            },
        }

    # 1.5) 商品条码 / 一维条码（离线解码；读出数字后再尝试视觉模型读包装文字）
    codes = await asyncio.to_thread(_decode_barcodes, image_bytes)
    if codes:
        code = codes[0]
        code_text = code["text"][:120]
        fmt = code["format"]
        if "QR" in fmt.upper():
            qr_kind = "link" if re.match(r"^https?://", code_text, re.I) else "text"
            return {
                "status": "ok",
                "data": {
                    "found": True, "kind": "qr", "qr_kind": qr_kind,
                    "text": code_text, "source": "local_qr",
                },
            }
        label = _barcode_format_label(fmt)
        base = f"条形码 {code_text}（{label}）"
        summary = ""
        try:
            b64_for_model = data_url or ("data:image/jpeg;base64," + img)
            vtext = await chat_with_image(
                b64_for_model,
                BARCODE_PROMPT.format(code=code_text, label=label),
                provider="zhipu", temperature=0.1, max_tokens=140,
            )
            vtext = _clean_tech_words((vtext or "").strip())
            if vtext and "只看到条形码" not in vtext and not _looks_unreliable_vision_text(vtext):
                summary = vtext
        except Exception as e:  # noqa: BLE001
            logger.info(f"条码已识别，但视觉模型读包装文字失败（忽略）: {e}")
        if summary:
            text = f"{base}。{summary}"
        else:
            text = f"{base}。只认出了条码数字，没看到包装上的商品名称，可以靠近拍包装正面再识物。"
        return {
            "status": "ok",
            "data": {
                "found": True, "kind": "barcode",
                "barcode": code_text, "barcode_format": label,
                "text": text[:500],
                "source": "local_barcode+vlm_cloud" if summary else "local_barcode",
            },
        }

    # 2) 云端视觉大模型识物
    try:
        b64_for_model = data_url or ("data:image/jpeg;base64," + img)
        text = await chat_with_image(
            b64_for_model, OBJECT_PROMPT, provider="zhipu", temperature=0.1, max_tokens=240
        )
        text = _clean_tech_words((text or "").strip())
        if not text or _looks_unreliable_vision_text(text):
            text = "我没看清这张图片里是什么，换个角度或者靠近一点再拍一张试试。"
        return {
            "status": "ok",
            "data": {"found": True, "kind": "object", "text": text[:500], "source": "vlm_cloud"},
        }
    except Exception as e:  # noqa: BLE001
        logger.warning(f"识物视觉模型调用失败，改走本地离线识物: {e}")

    # 3) 本地离线兜底：YOLOX 物体检测 + 明暗/主色（零密钥、零联网），再叠本地 OCR 读包装文字
    scene = await asyncio.to_thread(_describe_scene_local, image_bytes)
    ocr_text = await _try_ocr_local(image_bytes)
    ocr_part = ""
    if ocr_text and len(ocr_text.strip()) >= 4:
        ocr_part = _compact_ocr_text(ocr_text)

    if scene and scene.get("available"):
        text = scene.get("text") or ""
        if ocr_part:
            text = f"{text}图片上的文字：{ocr_part}"
        items = scene.get("items") or []
        source = "local_detect" if items else "local_scene"
        if ocr_part:
            source += "+ocr"
        return {
            "status": "ok",
            "data": {
                "found": True, "kind": "object", "text": text[:500],
                "source": source,
                "items": items,
                "brightness": scene.get("brightness"),
                "color": scene.get("color"),
            },
        }

    # 4) 图片解不开但 OCR 有字（如截图格式异常）：仍把文字读出来
    if ocr_part:
        return {
            "status": "ok",
            "data": {
                "found": True, "kind": "object",
                "text": "识物需要联网，先读出图片上的文字：" + ocr_part,
                "source": "ocr_local_fallback",
            },
        }
    raise HTTPException(
        status_code=503,
        detail="识物需要联网调用视觉大模型，现在连不上，请检查网络后再试",
    )


# ── 识屏（识别屏幕上是什么：软件/界面/图片/物体，不是逐字念屏上文字） ──────────
# 与「读屏」分工：读屏 = 把屏幕上的字读出来（/read-screen）；
# 识屏 = 用一句话说清屏幕上是哪个软件、什么界面/画面、有什么东西（/recognize-screen）。
class RecognizeScreenReq(BaseModel):
    image: str = Field(..., description="屏幕截图的 base64（可带 data: 前缀）")


SCREEN_RECOGNIZE_PROMPT = (
    "你是给视障人士和老年人用的识屏助手。请用简短自然的中文口语说清这张电脑屏幕截图里是什么东西。"
    "先说这是哪个软件或什么类型的界面（例如聊天窗口、网页、文档、表格、图片、视频、设置页面、桌面）；"
    "再说屏幕上最主要的区域、画面或东西是什么（例如正在和一个朋友聊天、页面中间是一张猫的图片、"
    "表格里是一份课程表、弹出了一个提示框）；如果屏幕上有具体的物品、人物或场景，也说出来是什么。"
    "只依据画面实际能看到的内容，看不清或不确定就说不确定，不要编造。不要逐字念整屏文字，不要分点，"
    "不要念网址，不要出现英文单词或缩写。100字以内。"
)


@router.post("/recognize-screen")
async def recognize_screen(req: RecognizeScreenReq):
    img = (req.image or "").strip()
    data_url = None
    if img.startswith("data:"):
        data_url = img
        img = img.split(",", 1)[-1]
    try:
        image_bytes = base64.b64decode(img, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="图片数据不合法")
    if len(img) > _MAX_IMAGE_B64:
        raise HTTPException(status_code=400, detail="图片过大，请缩小后再试")

    # 1) 云端视觉大模型识屏（默认 glm-4v-flash 免费额度）
    try:
        b64_for_model = data_url or ("data:image/jpeg;base64," + img)
        vtext = await chat_with_image(
            b64_for_model, SCREEN_RECOGNIZE_PROMPT, provider="zhipu", temperature=0.1, max_tokens=260
        )
        vtext = _clean_tech_words((vtext or "").strip())
        if vtext and not _looks_unreliable_vision_text(vtext):
            return {
                "status": "ok",
                "data": {"kind": "screen", "text": vtext[:500], "source": "vlm_cloud"},
            }
        logger.warning("识屏视觉模型输出为空或疑似套模板，改走本地离线兜底")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"识屏视觉模型调用失败，改走本地离线兜底: {e}")

    # 2) 本地离线兜底：YOLOX 物品/场景 + OCR 摘要线索
    scene = await asyncio.to_thread(_describe_scene_local, image_bytes)
    ocr_text = await _try_ocr_local(image_bytes)
    ocr_part = _compact_ocr_text(ocr_text, limit=140) if ocr_text else ""
    if scene and scene.get("available"):
        text = scene.get("text") or ""
        if ocr_part:
            text = f"{text}屏幕上能看清的文字有：{ocr_part}"
        items = scene.get("items") or []
        source = "local_detect" if items else "local_scene"
        if ocr_part:
            source += "+ocr"
        return {
            "status": "ok",
            "data": {
                "kind": "screen", "text": text[:500], "source": source,
                "items": items, "brightness": scene.get("brightness"), "color": scene.get("color"),
            },
        }
    if ocr_part:
        return {
            "status": "ok",
            "data": {
                "kind": "screen",
                "text": "识屏需要联网，先读出屏幕上能看清的文字：" + ocr_part,
                "source": "ocr_local_fallback",
            },
        }
    raise HTTPException(
        status_code=503,
        detail="识屏需要联网调用视觉大模型，现在连不上，请检查网络后再试",
    )
