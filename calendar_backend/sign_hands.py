"""Phase 6: 手语识别辅助模块 — MediaPipe 关键点提取 + 静态分类器。

架构：
    摄像头帧 (bytes/base64) → cv2 → mediapipe.tasks.vision.HandLandmarker
    → 21 关键点 × 双手 → 可选静态手势分类（欧式距离匹配）

依赖探测（固化唯一分支）：
    - mediapipe 0.10.x（tasks/vision 入口；Windows wheel 已裁掉 solutions）
    - cv2 / numpy / onnxruntime（后端 venv 已装）
    - task 文件 runtime 下载到 <backend>/models/hand_landmarker.task

⚠️ 同一个 HandLandmarker 实例必须串行化调用（参考经验 #2）：
    - Windows 上 HandLandmarker 的 detect_for_video 不支持多线程并发
    - detect 单帧无 timestamp → 直接串行即可
"""
from __future__ import annotations

import base64
import io
import json
import os
import threading
import urllib.request
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
from loguru import logger

# ── 能力探测：固化唯一 API 分支 ──────────────────────────────────

_MP_VERSION: Optional[str] = None
_HANDLANDMARKER_CLASS = None
_HANDLANDMARKER_OPTIONS_CLASS = None
_IMAGE_CLASS = None
_IMAGE_FORMAT_CLASS = None
_BASE_OPTIONS_CLASS = None
_RUNNING_MODE_CLASS = None
_INIT_OK = False
_INIT_ERROR = None

_MODELS_DIR = os.path.join(os.path.dirname(__file__), "models")
_TASK_PATH = os.path.join(_MODELS_DIR, "hand_landmarker.task")
# 官方固定 URL（Google Storage）
_TASK_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)


def _probe() -> None:
    """单点能力探测 + 模块初始化（进程只跑一次，线程安全）。

    注意：mediapipe 0.10.x 在 Windows wheel 下 __init__.py 会 ``del core``，
    不能用 ``from mediapipe.tasks.python.vision import HandLandmarker`` 这种路径。
    必须用 importlib.util 直接加载 .py 文件，绕开被 del 掉的子模块。
    """
    global _MP_VERSION, _HANDLANDMARKER_CLASS, _HANDLANDMARKER_OPTIONS_CLASS, _IMAGE_CLASS, _IMAGE_FORMAT_CLASS, _INIT_OK, _INIT_ERROR, _BASE_OPTIONS_CLASS, _RUNNING_MODE_CLASS
    if _INIT_OK or _INIT_ERROR is not None:
        return
    try:
        import importlib.util as _iu
        import mediapipe as mp
        _MP_VERSION = getattr(mp, "__version__", "unknown")

        mp_root = os.path.dirname(mp.__file__)  # .../site-packages/mediapipe
        python_root = os.path.join(mp_root, "tasks", "python")

        def _load(package: str, filename: str):
            p = os.path.join(python_root, *package.split("."), filename)
            spec = _iu.spec_from_file_location(package + "." + filename[:-3], p)
            m = _iu.module_from_spec(spec)
            spec.loader.exec_module(m)
            return m

        hl_mod = _load("vision", "hand_landmarker.py")
        img_mod = _load("vision.core", "image.py")
        bo_mod = _load("core", "base_options.py")
        # running_mode 需要 VisionTaskRunningMode
        rm_mod = _load("vision.core", "vision_task_running_mode.py")

        _HANDLANDMARKER_CLASS = hl_mod.HandLandmarker
        _HANDLANDMARKER_OPTIONS_CLASS = hl_mod.HandLandmarkerOptions
        _IMAGE_CLASS = img_mod.Image
        _IMAGE_FORMAT_CLASS = img_mod.ImageFormat
        _BASE_OPTIONS_CLASS = bo_mod.BaseOptions
        _RUNNING_MODE_CLASS = rm_mod.VisionTaskRunningMode

        if not os.path.exists(_TASK_PATH):
            _download_task()
        _INIT_OK = True
        logger.info(f"sign_hands init OK, mediapipe={_MP_VERSION}, task={os.path.getsize(_TASK_PATH)} bytes")
    except Exception as e:  # noqa: BLE001
        _INIT_ERROR = f"{type(e).__name__}: {e}"
        logger.error(f"sign_hands init FAILED: {_INIT_ERROR}")


def _download_task() -> None:
    os.makedirs(_MODELS_DIR, exist_ok=True)
    logger.info(f"下载 hand_landmarker.task ({_TASK_URL})")
    tmp = _TASK_PATH + ".part"
    try:
        urllib.request.urlretrieve(_TASK_URL, tmp)
        os.replace(tmp, _TASK_PATH)
        logger.info(f"task 下载完成: {os.path.getsize(_TASK_PATH)} bytes")
    except Exception:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except OSError: pass
        raise


# 模块加载即 probe（FastAPI import 阶段触发一次）
_probe()


# ── 单例 + 串行锁 ────────────────────────────────────────────────

_detector_lock = threading.Lock()
_detector = None


def _get_detector():
    global _detector
    if not _INIT_OK:
        return None
    if _detector is not None:
        return _detector
    with _detector_lock:
        if _detector is not None:
            return _detector
        try:
            bo = _BASE_OPTIONS_CLASS(model_asset_path=_TASK_PATH)
            opts = _HANDLANDMARKER_OPTIONS_CLASS(
                base_options=bo,
                running_mode=_RUNNING_MODE_CLASS.IMAGE,
                num_hands=2,
                min_hand_detection_confidence=0.2,
                min_hand_presence_confidence=0.1,
            )
            _detector = _HANDLANDMARKER_CLASS.create_from_options(opts)
        except Exception as e:  # noqa: BLE001
            logger.error(f"HandLandmarker 初始化失败: {e}")
            return None
        return _detector


# ── 帧预处理 ────────────────────────────────────────────────────

def _decode_frame(frame_input: Any) -> np.ndarray:
    """接受 bytes (JPEG/PNG) / base64 str / np.ndarray → RGB ndarray。"""
    if isinstance(frame_input, str):
        frame_input = base64.b64decode(frame_input)
    if isinstance(frame_input, (bytes, bytearray, memoryview)):
        arr = np.frombuffer(bytes(frame_input), dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("无法解码图像字节（不是 JPEG/PNG）")
        return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    if isinstance(frame_input, np.ndarray):
        if frame_input.ndim == 2:
            return cv2.cvtColor(frame_input, cv2.COLOR_GRAY2RGB)
        if frame_input.shape[2] == 4:
            return cv2.cvtColor(frame_input, cv2.COLOR_BGRA2RGB)
        return frame_input[:, :, ::-1].copy()  # BGR→RGB
    raise TypeError(f"不支持的 frame_input 类型: {type(frame_input)}")


# ── 检测主入口 ───────────────────────────────────────────────────

def detect_hands(frame_input, max_num_hands: int = 2) -> Dict[str, Any]:
    """单帧手部检测。返回结构化 JSON dict。

    注意：之前有个 min_detection_confidence 形参是"假参数"——函数体完全没用它，
    实际阈值在 _get_detector() 里硬编码（0.2 / 0.1）。已删除这个误导性的形参。
    """
    base: Dict[str, Any] = {
        "available": _INIT_OK,
        "mediapipe_version": _MP_VERSION,
        "image_shape": None,
        "num_hands": 0,
        "hands": [],
        "error": None if _INIT_OK else _INIT_ERROR,
    }
    if not _INIT_OK:
        return base

    try:
        rgb = _decode_frame(frame_input)
    except Exception as e:  # noqa: BLE001
        base["error"] = f"帧解码失败: {e}"
        return base

    base["image_shape"] = {"h": int(rgb.shape[0]), "w": int(rgb.shape[1])}

    det = _get_detector()
    if det is None:
        base["error"] = "HandLandmarker 初始化失败"
        return base

    # 串行化调用（经验 #2）
    with _detector_lock:
        try:
            # 0.10.35: Image 直接 __init__(ImageFormat, np.ndarray)
            mp_img = _IMAGE_CLASS(_IMAGE_FORMAT_CLASS.SRGB, rgb)
            result = det.detect(mp_img)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"HandLandmarker.detect 失败: {e}")
            base["error"] = f"detect 失败: {type(e).__name__}: {e}"
            return base

    hands_out: List[Dict[str, Any]] = []
    handedness_list = getattr(result, "handedness", None) or []
    lm_list = getattr(result, "hand_landmarks", None) or []

    for idx, lm_group in enumerate(lm_list):
        # landmarks: 21 个 NormalizedLandmark{x,y,z}
        lms = [{"x": float(l.x), "y": float(l.y), "z": float(l.z)} for l in lm_group]
        handedness = None
        if idx < len(handedness_list):
            try:
                handedness = str(handedness_list[idx][0].category_name)
            except Exception:  # noqa: BLE001
                handedness = None
        hands_out.append({
            "hand_index": idx,
            "handedness": handedness,
            "landmarks": lms,
        })

    base["num_hands"] = len(hands_out)
    base["hands"] = hands_out
    return base


# ── 静态手势分类（极简 MVP） ──────────────────────────────────────

# 关键手部骨架模板（21 个 landmark 的 x,y 相对于 wrist 的归一化向量）
# 目前内置 5 个最容易识别的静态手势，都用 mediapipe 相对坐标空间

_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "open_palm": {
        "label": "open_palm",
        "zh": "手掌展开",
        "points": [0, 4, 8, 12, 16, 20],  # wrist + 各指尖
        # 特征：指尖远离 wrist，拇指接近食指
    },
    "fist": {"label": "fist", "zh": "拳头", "points": [0, 8, 12, 16, 20]},
    "thumbs_up": {"label": "thumbs_up", "zh": "👍 点赞", "points": [0, 4, 8, 12, 16, 20]},
    "peace": {"label": "peace", "zh": "✌️ 剪刀", "points": [0, 8, 12, 16, 20]},
    "rock_on": {"label": "rock_on", "zh": "🤘 摇滚", "points": [0, 8, 12, 16, 20]},
}


def _norm_vec(landmarks: List[Dict[str, float]]) -> np.ndarray:
    """把 21 个 landmarks 转成相对 wrist 的 42 维向量。"""
    wrist = landmarks[0]
    arr = np.array([(l["x"], l["y"]) for l in landmarks], dtype=np.float32)
    # 减去 wrist
    arr = arr - np.array([wrist["x"], wrist["y"]])
    # 归一化（最大距离缩放到 1）
    max_d = float(np.max(np.linalg.norm(arr, axis=1)) + 1e-6)
    arr /= max_d
    return arr.flatten()


def classify_gesture(detect_result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把 detect_hands 的输出做简单启发式静态分类（极轻量零依赖）。

    规则（基于手指伸展）：
      - 手指伸展判定：指尖 y < PIP 关节 y（图像坐标从上到下为正，手掌朝下时指尖更靠上 → y 更小）
      - 拇指单独判定：比较 tip x 与 ip x
    """
    if not detect_result.get("available") or detect_result.get("num_hands", 0) == 0:
        return []
    out: List[Dict[str, Any]] = []
    for h in detect_result["hands"]:
        lm = h["landmarks"]
        # list → numpy array（x,y）做 fancy indexing
        arr = np.array([(l["x"], l["y"]) for l in lm], dtype=np.float32)
        tips = arr[[4, 8, 12, 16, 20]]   # 拇指 tip / 四指 tip
        pips = arr[[3, 6, 10, 14, 18]]   # 拇指 IP / 四指 PIP
        # 图像坐标：y 向下为正 → 伸展时 tip.y < pip.y（tip 更靠上）
        extended = tips[:, 1] < (pips[:, 1] - 0.02)  # 给个容差
        thumb_extended = extended[0]
        idx_ext, mid_ext, ring_ext, pinky_ext = bool(extended[1]), bool(extended[2]), bool(extended[3]), bool(extended[4])

        fingers = sum([idx_ext, mid_ext, ring_ext, pinky_ext])
        label = "unknown"
        zh = "未知手势"
        if not idx_ext and not mid_ext and not ring_ext and not pinky_ext and thumb_extended:
            label, zh = "thumbs_up", "👍 点赞"
        elif idx_ext and mid_ext and not ring_ext and not pinky_ext:
            label, zh = "peace", "✌️ 剪刀"
        elif idx_ext and not mid_ext and not ring_ext and pinky_ext:
            label, zh = "rock_on", "🤘 摇滚"
        elif idx_ext and mid_ext and ring_ext and pinky_ext and thumb_extended:
            label, zh = "open_palm", "手掌展开"
        elif not idx_ext and not mid_ext and not ring_ext and not pinky_ext:
            label, zh = "fist", "拳头"
        elif idx_ext and not mid_ext and not ring_ext and not pinky_ext:
            label, zh = "point", "☝️ 指"

        out.append({
            "handedness": h["handedness"],
            "label": label,
            "zh": zh,
            "finger_extended": {
                "thumb": thumb_extended,
                "index": idx_ext,
                "middle": mid_ext,
                "ring": ring_ext,
                "pinky": pinky_ext,
            },
            "confidence": 0.6,  # 启发式无置信度，给个占位
        })
    return out


def get_status() -> Dict[str, Any]:
    return {
        "available": _INIT_OK,
        "error": _INIT_ERROR,
        "mediapipe_version": _MP_VERSION,
        "task_path": _TASK_PATH if os.path.exists(_TASK_PATH) else None,
        "task_size_bytes": os.path.getsize(_TASK_PATH) if os.path.exists(_TASK_PATH) else 0,
        "templates": list(_TEMPLATES.keys()),
    }
