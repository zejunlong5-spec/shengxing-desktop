"""本地离线物体检测 + 场景描述（YOLOX-nano ONNX，Apache-2.0）。

为什么需要：
    「识物」原本只有三条路：本地二维码 → 本地条码 → 云端视觉大模型。断网或没配
    视觉模型密钥时，识物会直接 503，对视障用户等于功能失效。这里补一条**纯本地、
    零密钥、零联网**的兜底：用 YOLOX-nano（约 3.5MB，CPU 约 10ms/帧）说出"面前有什么"，
    并附带画面明暗和主色——这两项对视障/老人判断环境同样有用。

模型来源：
    https://github.com/Megvii-BaseDetection/YOLOX （Apache-2.0）
    权重：yolox_nano.onnx（官方 release 0.1.1rc0，输入 416x416，输出未解码的 3549x85）
    放在 calendar_backend/models/yolox_nano.onnx，随安装包一起分发。

所有函数都是纯本地计算：只依赖 numpy + cv2 + onnxruntime（后两者已随 rapidocr /
手语模块打包），不产生任何网络请求。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from loguru import logger

MODEL_PATH = Path(__file__).resolve().parent / "models" / "yolox_nano.onnx"
INPUT_SIZE = 416
STRIDES = (8, 16, 32)
DEFAULT_CONF = 0.30
DEFAULT_NMS = 0.45
MAX_ITEMS = 8

# COCO 80 类（顺序必须与模型输出一致）
COCO_LABELS_EN: List[str] = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
]

COCO_LABELS_ZH: List[str] = [
    "人", "自行车", "汽车", "摩托车", "飞机", "公交车", "火车", "卡车", "船",
    "红绿灯", "消防栓", "停车让行标志", "停车计时器", "长椅", "鸟", "猫",
    "狗", "马", "羊", "牛", "大象", "熊", "斑马", "长颈鹿", "背包",
    "雨伞", "手提包", "领带", "行李箱", "飞盘", "滑雪板", "单板滑雪板", "球",
    "风筝", "棒球棒", "棒球手套", "滑板", "冲浪板", "网球拍",
    "瓶子", "酒杯", "杯子", "叉子", "刀", "勺子", "碗", "香蕉", "苹果",
    "三明治", "橙子", "西兰花", "胡萝卜", "热狗", "披萨", "甜甜圈", "蛋糕", "椅子",
    "沙发", "盆栽", "床", "餐桌", "马桶", "电视", "笔记本电脑", "鼠标",
    "遥控器", "键盘", "手机", "微波炉", "烤箱", "烤面包机", "水槽",
    "冰箱", "书", "时钟", "花瓶", "剪刀", "玩具熊", "吹风机",
    "牙刷",
]

# 口语量词（没配的用「个」）
_COUNTERS: Dict[str, str] = {
    "人": "个", "自行车": "辆", "汽车": "辆", "摩托车": "辆", "公交车": "辆", "卡车": "辆",
    "火车": "列", "船": "条", "飞机": "架", "狗": "只", "猫": "只", "鸟": "只", "马": "匹",
    "羊": "只", "牛": "头", "大象": "头", "熊": "头", "斑马": "匹", "长颈鹿": "头",
    "背包": "个", "雨伞": "把", "手提包": "个", "行李箱": "个", "瓶子": "个", "酒杯": "个",
    "杯子": "个", "碗": "个", "叉子": "把", "刀": "把", "勺子": "把", "椅子": "把",
    "沙发": "张", "床": "张", "餐桌": "张", "书": "本", "手机": "部", "电视": "台",
    "笔记本电脑": "台", "键盘": "个", "鼠标": "个", "遥控器": "个", "时钟": "个",
    "花瓶": "个", "剪刀": "把", "玩具熊": "个", "牙刷": "支", "吹风机": "个",
    "红绿灯": "个", "长椅": "张", "球": "个", "盆栽": "盆",
}

_session = None
_session_lock = threading.Lock()
_unavailable_reason: Optional[str] = None


def model_path() -> Path:
    return MODEL_PATH


def model_available() -> bool:
    """模型文件是否在位（不加载，秒回）。"""
    return MODEL_PATH.exists()


def _get_session():
    """懒加载 ONNX session；失败返回 None 并记住原因。"""
    global _session, _unavailable_reason
    if _session is not None:
        return _session
    with _session_lock:
        if _session is not None:
            return _session
        if not MODEL_PATH.exists():
            _unavailable_reason = f"模型文件不存在: {MODEL_PATH}"
            logger.warning(f"本地识物模型缺失: {_unavailable_reason}")
            return None
        try:
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.log_severity_level = 3
            so.intra_op_num_threads = 2
            _session = ort.InferenceSession(
                str(MODEL_PATH), so, providers=["CPUExecutionProvider"]
            )
            _unavailable_reason = None
            logger.info(f"本地识物模型加载成功: {MODEL_PATH.name}")
        except Exception as e:  # noqa: BLE001
            _unavailable_reason = f"模型加载失败: {e}"
            logger.warning(_unavailable_reason)
            _session = None
    return _session


def unavailable_reason() -> Optional[str]:
    return _unavailable_reason


def _decode_image(image_bytes: bytes) -> np.ndarray:
    """bytes → BGR ndarray；失败抛 ValueError。"""
    import cv2

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    if arr.size == 0:
        raise ValueError("图片数据为空")
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("图片解码失败")
    return bgr


def _letterbox(bgr: np.ndarray, size: int = INPUT_SIZE):
    """等比缩放 + 左上角贴边填充（YOLOX 训练时的做法，填充值 114）。"""
    import cv2

    h, w = bgr.shape[:2]
    ratio = min(size / max(h, 1), size / max(w, 1))
    nh, nw = max(1, int(round(h * ratio))), max(1, int(round(w * ratio)))
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[:nh, :nw] = resized
    return canvas, ratio


def _build_grids(size: int = INPUT_SIZE, strides=STRIDES) -> np.ndarray:
    """生成 (1, N, 2) 的网格坐标，顺序与模型输出通道一致（stride 由小到大）。"""
    grids = []
    for s in strides:
        n = size // s
        xv, yv = np.meshgrid(np.arange(n), np.arange(n))
        grid = np.stack((xv, yv), axis=2).reshape(1, -1, 2).astype(np.float32)
        grids.append(grid)
    return np.concatenate(grids, axis=1)


def _decode_outputs(raw: np.ndarray, size: int = INPUT_SIZE, strides=STRIDES) -> np.ndarray:
    """把未解码输出 [1,N,85] 还原成 [N,85]（xywh 已在 416 像素空间）。

    YOLOX 官方 demo_postprocess：xy = (raw_xy + grid) * stride，wh = exp(raw_wh) * stride。
    """
    out = np.array(raw, dtype=np.float32)
    if out.ndim == 3:
        out = out[0]
    grids = _build_grids(size, strides)
    expanded = np.concatenate(
        [np.full((1, (size // s) ** 2, 1), s, dtype=np.float32) for s in strides], axis=1
    )
    n = min(out.shape[0], grids.shape[1])
    out = out[:n].copy()
    grids = grids[:, :n]
    expanded = expanded[:, :n]
    out[:, :2] = (out[:, :2] + grids[0]) * expanded[0]
    out[:, 2:4] = np.exp(out[:, 2:4]) * expanded[0]
    return out


def _position_text(cx_ratio: float) -> str:
    if cx_ratio < 0.35:
        return "左侧"
    if cx_ratio > 0.65:
        return "右侧"
    return "正前方"


def _distance_text(area_ratio: float) -> str:
    if area_ratio >= 0.25:
        return "离你很近"
    if area_ratio >= 0.08:
        return "在前面不远处"
    return "离得比较远"


def detect(image_bytes: bytes, conf: float = DEFAULT_CONF,
           nms: float = DEFAULT_NMS, max_items: int = MAX_ITEMS) -> List[Dict[str, Any]]:
    """检测图片里的常见物品。

    Returns:
        [{label, label_en, score, box:[x1,y1,x2,y2], position, distance, area_ratio}]，
        按置信度从高到低；模型不可用或没检出时返回 []。
    """
    import cv2

    session = _get_session()
    if session is None:
        return []
    try:
        bgr = _decode_image(image_bytes)
    except ValueError as e:
        logger.warning(f"本地识物解码失败: {e}")
        return []

    h, w = bgr.shape[:2]
    canvas, ratio = _letterbox(bgr, INPUT_SIZE)
    blob = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None].astype(np.float32)

    try:
        inp = session.get_inputs()[0]
        raw = session.run(None, {inp.name: blob})[0]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"本地识物推理失败: {e}")
        return []

    decoded = _decode_outputs(raw, INPUT_SIZE, STRIDES)
    if decoded.shape[1] < 6:
        return []

    scores = decoded[:, 4:5] * decoded[:, 5:]
    cls_ids = scores.argmax(axis=1)
    confs = scores.max(axis=1)
    keep_mask = confs >= conf
    if not keep_mask.any():
        return []

    decoded = decoded[keep_mask]
    cls_ids = cls_ids[keep_mask]
    confs = confs[keep_mask]

    boxes_xywh = decoded[:, :4].copy()
    boxes_xywh[:, 0] = boxes_xywh[:, 0] - boxes_xywh[:, 2] / 2
    boxes_xywh[:, 1] = boxes_xywh[:, 1] - boxes_xywh[:, 3] / 2
    # NMSBoxes 吃 [x, y, w, h]
    try:
        idxs = cv2.dnn.NMSBoxes(
            boxes_xywh.tolist(), confs.tolist(), float(conf), float(nms)
        )
    except Exception as e:  # noqa: BLE001
        logger.warning(f"本地识物 NMS 失败: {e}")
        return []
    if idxs is None or len(idxs) == 0:
        return []
    idxs = np.array(idxs).reshape(-1)

    items: List[Dict[str, Any]] = []
    for i in idxs:
        x, y, bw, bh = boxes_xywh[i]
        # 回到原图坐标（填充在左上角，无需减偏移）
        x1 = float(max(0.0, x / ratio))
        y1 = float(max(0.0, y / ratio))
        x2 = float(min(float(w), (x + bw) / ratio))
        y2 = float(min(float(h), (y + bh) / ratio))
        cid = int(cls_ids[i])
        if cid < 0 or cid >= len(COCO_LABELS_ZH):
            continue
        area = max(0.0, (x2 - x1)) * max(0.0, (y2 - y1))
        area_ratio = area / float(max(1, w * h))
        cx_ratio = ((x1 + x2) / 2) / float(max(1, w))
        items.append({
            "label": COCO_LABELS_ZH[cid],
            "label_en": COCO_LABELS_EN[cid],
            "score": round(float(confs[i]), 3),
            "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "position": _position_text(cx_ratio),
            "distance": _distance_text(area_ratio),
            "area_ratio": round(area_ratio, 4),
        })

    items.sort(key=lambda it: -it["score"])
    return items[:max_items]


def analyze_brightness(bgr: np.ndarray) -> Dict[str, Any]:
    """画面明暗（灰度均值）：给视障/老人一个"光线够不够"的提示。"""
    import cv2

    small = cv2.resize(bgr, (64, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    mean = float(gray.mean())
    if mean < 60:
        level, text = "dark", "画面偏暗，光线不足"
    elif mean > 185:
        level, text = "bright", "画面偏亮，可能有强光或反光"
    else:
        level, text = "normal", "光线正常"
    return {"level": level, "mean": round(mean, 1), "text": text}


def _color_name(rgb: List[int]) -> str:
    import cv2

    arr = np.uint8([[rgb]])
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)[0][0]
    h, s, v = float(hsv[0]) * 2.0, float(hsv[1]) / 255.0, float(hsv[2]) / 255.0
    if v < 0.18:
        return "黑色"
    if s < 0.15:
        return "白色" if v > 0.82 else "灰色"
    if h < 15 or h >= 345:
        return "红色"
    if h < 40:
        return "橙色"
    if h < 70:
        return "黄色"
    if h < 165:
        return "绿色"
    if h < 195:
        return "青色"
    if h < 255:
        return "蓝色"
    if h < 290:
        return "紫色"
    return "粉色"


def dominant_color(bgr: np.ndarray) -> Dict[str, Any]:
    """主色（k-means 取最大簇），用于"这件衣服是什么颜色"这类问题。"""
    import cv2

    small = cv2.resize(bgr, (48, 48), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).reshape(-1, 3).astype(np.float32)
    try:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
        _compactness, labels, centers = cv2.kmeans(
            rgb, 3, None, criteria, 2, cv2.KMEANS_PP_CENTERS
        )
        counts = np.bincount(labels.reshape(-1), minlength=3)
        center = centers[int(counts.argmax())]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"主色聚类失败，退回均值: {e}")
        center = rgb.mean(axis=0)
    rgb_list = [int(round(float(c))) for c in center]
    return {"rgb": rgb_list, "name": _color_name(rgb_list)}


def _items_text(items: List[Dict[str, Any]]) -> str:
    """把检测结果说成一句人话：合并同类、给出方位和远近。"""
    grouped: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for it in items:
        label = it["label"]
        if label not in grouped:
            grouped[label] = {"count": 0, "position": it["position"], "distance": it["distance"]}
            order.append(label)
        grouped[label]["count"] += 1
    parts = []
    for label in order:
        info = grouped[label]
        counter = _COUNTERS.get(label, "个")
        head = f"{info['count']}{counter}{label}" if info["count"] > 1 else label
        parts.append(f"{head}（{info['position']}，{info['distance']}）")
    return "、".join(parts)


def describe_scene(image_bytes: bytes, conf: float = DEFAULT_CONF) -> Dict[str, Any]:
    """离线场景描述：检出物品 + 明暗 + 主色，并拼好可直接朗读的一句话。

    Returns:
        {
          "available": bool,          # 是否至少给出了物品/明暗/主色之一
          "detect_available": bool,   # 本地检测模型是否可用
          "items": [...],
          "brightness": {...},
          "color": {...},
          "text": "我看到：狗（正前方，离你很近）。光线正常，主色是绿色。",
        }
    """
    result: Dict[str, Any] = {
        "available": False,
        "detect_available": model_available(),
        "items": [],
        "brightness": None,
        "color": None,
        "text": "",
    }
    try:
        bgr = _decode_image(image_bytes)
    except ValueError as e:
        logger.warning(f"场景描述解码失败: {e}")
        return result

    brightness = analyze_brightness(bgr)
    color = dominant_color(bgr)
    result["brightness"] = brightness
    result["color"] = color

    items = detect(image_bytes, conf=conf) if result["detect_available"] else []
    result["items"] = items
    result["available"] = True

    pieces: List[str] = []
    if items:
        pieces.append(f"我看到：{_items_text(items)}。")
    else:
        pieces.append("没认出常见的物品。")
    pieces.append(f"{brightness['text']}，主色是{color['name']}。")
    result["text"] = "".join(pieces)
    return result
