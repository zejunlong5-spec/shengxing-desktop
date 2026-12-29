"""Phase 7: 表情/人脸识别辅助模块 — MediaPipe Face Landmarker.

架构：
    摄像头帧 → cv2 → mediapipe.tasks.vision.FaceLandmarker
    → 478 关键点 × 1~2 张脸 + 52 个 blendshape 表情系数
    → classify_expression() 启发式表情分类

表情分类：
    微笑(smile) / 皱眉(frown) / 惊讶(surprise) / 眨眼(blink) / 张嘴(mouth_open)
    / 中性(neutral)

依赖：mediapipe >= 0.10, cv2, numpy
task 文件: models/face_landmarker_v2_with_blendshapes.task (~7MB)

⚠️ FaceLandmarker.detect() 同样必须串行化（和 HandLandmarker 一样）
"""
from __future__ import annotations
import base64, io, json, os, threading, urllib.request
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from loguru import logger

# ── 模块级探测 ──────────────────────────────────────────────────────
_FACELANDMARKER_CLASS = None
_FACELANDMARKER_OPTIONS_CLASS = None
_IMAGE_CLASS = None
_IMAGE_FORMAT_CLASS = None
_BASE_OPTIONS_CLASS = None
_RUNNING_MODE_CLASS = None
_INIT_OK = False
_INIT_ERROR = None

_MODELS_DIR = os.path.join(os.path.dirname(__file__), "models")
_TASK_PATH = os.path.join(_MODELS_DIR, "face_landmarker_v2_with_blendshapes.task")
_TASK_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task"
)

# 串行锁
_detector_lock = threading.Lock()
_detector = None


def _probe() -> None:
    """加载 MediaPipe Face Landmarker（兼容 0.10.x 和 1.x）。"""
    global _FACELANDMARKER_CLASS, _FACELANDMARKER_OPTIONS_CLASS
    global _IMAGE_CLASS, _IMAGE_FORMAT_CLASS, _BASE_OPTIONS_CLASS, _RUNNING_MODE_CLASS
    global _INIT_OK, _INIT_ERROR, _detector
    if _INIT_OK or _INIT_ERROR is not None:
        return
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import vision

        # 0.10.35 起 ImageFormat 在顶层 mediapipe.ImageFormat（mp.Image 上没有 ImageFormat 属性，
        # 旧写法 _IMAGE_CLASS.ImageFormat.SRGB 会让每次 /api/face/detect 直接抛 AttributeError → 500）
        _IMAGE_CLASS = mp.Image
        _IMAGE_FORMAT_CLASS = mp.ImageFormat
        _FACELANDMARKER_CLASS = vision.FaceLandmarker
        _FACELANDMARKER_OPTIONS_CLASS = vision.FaceLandmarkerOptions

        try:
            from mediapipe.tasks import tasks as _mp_tasks
            _BASE_OPTIONS_CLASS = _mp_tasks.BaseOptions
        except ImportError:
            from mediapipe.tasks.python.core import base_options as _bo_mod
            _BASE_OPTIONS_CLASS = _bo_mod.BaseOptions

        try:
            _RUNNING_MODE_CLASS = vision.RunningMode
        except AttributeError:
            from mediapipe.tasks.python.vision.core import vision_task_running_mode as _vrm
            _RUNNING_MODE_CLASS = _vrm.VisionTaskRunningMode

        # 自动下载 task
        if not os.path.exists(_TASK_PATH):
            os.makedirs(_MODELS_DIR, exist_ok=True)
            logger.info(f"下载 face_landmarker task...")
            urllib.request.urlretrieve(_TASK_URL, _TASK_PATH)

        # 创建 detector（串行调用）
        bo = _BASE_OPTIONS_CLASS(model_asset_path=_TASK_PATH)
        opts = _FACELANDMARKER_OPTIONS_CLASS(
            base_options=bo,
            running_mode=_RUNNING_MODE_CLASS.IMAGE,
            num_faces=2,
            min_face_detection_confidence=0.3,
            min_face_presence_confidence=0.2,
            output_face_blendshapes=True,  # 默认 False：不开的话 52 个表情系数全是空，表情永远只能判成 neutral
        )
        _detector = _FACELANDMARKER_CLASS.create_from_options(opts)
        _INIT_OK = True
        logger.info(f"sign_face init OK, task={os.path.getsize(_TASK_PATH)} bytes")
    except Exception as e:
        _INIT_ERROR = f"{type(e).__name__}: {e}"
        logger.error(f"sign_face init FAILED: {_INIT_ERROR}")


def _decode_base64_jpeg(b64: str) -> Optional[np.ndarray]:
    """把 data:image/jpeg;base64,xxx 转成 numpy BGR。"""
    try:
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        raw = base64.b64decode(b64)
        buf = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        return img
    except Exception:
        return None


def detect_faces(b64_jpeg: str) -> Dict[str, Any]:
    """检测人脸 + 表情。

    Args: b64_jpeg: base64 JPEG 字符串（可带 data:image/jpeg;base64, 前缀）
    Returns: {
        "available": bool, "error": str|None,
        "num_faces": int,
        "faces": [{
            "landmarks": [[x,y,z], ...] 478点,
            "blendshapes": {"smileLeft": 0.9, ...} 52个,
            "expression": "smile" | "frown" | ...,
            "bbox": [x,y,w,h]
        }]
    }
    """
    _probe()
    result: Dict[str, Any] = {
        "available": _INIT_OK,
        "error": _INIT_ERROR,
        "num_faces": 0,
        "faces": [],
    }
    if not _INIT_OK:
        return result

    img = _decode_base64_jpeg(b64_jpeg)
    if img is None:
        result["error"] = "base64 解码失败"
        return result

    h, w = img.shape[:2]
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    try:
        mp_image = _IMAGE_CLASS(image_format=_IMAGE_FORMAT_CLASS.SRGB, data=rgb)
        with _detector_lock:
            detection = _detector.detect(mp_image)
    except Exception as e:  # noqa: BLE001
        # 不让异常变成 HTTP 500 让前端静默吞掉：把错误写进返回体，面板上能直接看到
        result["error"] = f"{type(e).__name__}: {e}"
        logger.error(f"detect_faces 异常: {result['error']}")
        return result

    if detection is None or not getattr(detection, "face_landmarks", None):
        return result

    # MediaPipe 返回的是 NormalizedLandmark 列表（每个 face 一个）
    for i, lm_list in enumerate(detection.face_landmarks):
        lms = [[lm.x * w, lm.y * h, lm.z * w] for lm in lm_list]

        # blendshapes — 有些版本存 face_blendshapes
        blendshapes: Dict[str, float] = {}
        bsl = None
        if hasattr(detection, "face_blendshapes"):
            try:
                bsl = detection.face_blendshapes[i] if i < len(detection.face_blendshapes) else None
            except Exception:
                bsl = None
        if bsl is not None:
            for cat in bsl:
                name = getattr(cat, "category_name", None) or getattr(cat, "name", None)
                score = getattr(cat, "score", 0.0)
                if name:
                    blendshapes[name] = round(score, 4)

        # bbox（从 landmarks 算）
        xs = [p[0] for p in lms]
        ys = [p[1] for p in lms]
        bbox = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]

        expr = classify_expression(blendshapes)

        result["faces"].append({
            "landmarks": lms,
            "blendshapes": blendshapes,
            "expression": expr,
            "bbox": [round(v, 1) for v in bbox],
        })

    result["num_faces"] = len(result["faces"])
    return result


def classify_expression(bs: Dict[str, float]) -> str:
    """从 blendshapes 启发式分类表情。

    blendshape 键名以 MediaPipe 官方 52 个为准：
      mouthSmileLeft/mouthSmileRight（微笑，旧代码写成 smileLeft/smileRight 永远取不到值）、
      browDownLeft/browDownRight（皱眉）、browInnerUp/browOuterUpLeft/browOuterUpRight（抬眉）、
      eyeBlinkLeft/eyeBlinkRight（闭眼）、jawOpen（张嘴）。

    阈值用真实照片的 blendshape 实测校准过：微笑 0.84~0.85、惊讶 抬眉 0.75~0.87 + 张嘴 0.90、
    皱眉 0.68~0.70，中性证件照 browDown ≤0.43 / browOuterUp ≤0.36 仍归 neutral。
    """
    if not bs:
        return "neutral"

    def _max(*names: str) -> float:
        vals = []
        for n in names:
            try:
                vals.append(float(bs.get(n, 0.0) or 0.0))
            except (TypeError, ValueError):
                pass
        return max(vals) if vals else 0.0

    smile = _max("mouthSmileLeft", "mouthSmileRight", "smileLeft", "smileRight")
    frown = _max("browDownLeft", "browDownRight", "mouthFrownLeft", "mouthFrownRight")
    brow_up = _max("browInnerUp", "browOuterUpLeft", "browOuterUpRight")
    blink = _max("eyeBlinkLeft", "eyeBlinkRight")
    mouth_open = _max("jawOpen")

    if brow_up > 0.6 and mouth_open > 0.35:
        return "surprise"
    if smile > 0.45:
        return "smile"
    if frown > 0.55:
        return "frown"
    if blink > 0.7:
        return "blink"
    if mouth_open > 0.45:
        return "mouth_open"
    return "neutral"


def face_status() -> Dict[str, Any]:
    """健康检查（给 /api/face/status）。"""
    _probe()
    try:
        import mediapipe as _mp
        _mp_version = getattr(_mp, "__version__", None)
    except Exception:  # noqa: BLE001
        _mp_version = None
    return {
        "available": _INIT_OK,
        "error": _INIT_ERROR,
        "mediapipe_version": _mp_version,
        "task_path": _TASK_PATH,
        "task_exists": os.path.exists(_TASK_PATH),
        "task_size_bytes": os.path.getsize(_TASK_PATH) if os.path.exists(_TASK_PATH) else 0,
        "expressions": ["smile", "frown", "surprise", "blink", "mouth_open", "neutral"],
    }
