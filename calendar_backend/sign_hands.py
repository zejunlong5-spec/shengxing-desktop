"""Phase 6: 手语识别辅助模块 — MediaPipe 关键点提取 + 静态分类器。

架构：
    摄像头帧 (bytes/base64) → cv2 → mediapipe.tasks.vision.HandLandmarker
    → 21 关键点 × 双手 → 可选静态手势分类（欧式距离匹配）

依赖：
    - mediapipe >= 0.10（本生产环境装的是 1.5.0，Tasks API 路径：
      mediapipe.tasks.vision.HandLandmarker / mediapipe.Image / mediapipe.tasks.BaseOptions）
    - cv2 / numpy（后端 venv 已装）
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

# ── 能力探测：mediapipe 1.5.0+ Tasks API（正确 import 路径）──────────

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

    兼容 mediapipe 0.10.x 和 1.5.x — 两者 import 路径略有差异：
        0.10.x: BaseOptions 在 mediapipe.tasks.python.core.base_options
        1.5.x : BaseOptions 在 mediapipe.tasks (顶层)
        RunningMode 同理（0.10.x 在 vision.RunningMode，1.5.x 在 vision.core）
    """
    global _MP_VERSION, _HANDLANDMARKER_CLASS, _HANDLANDMARKER_OPTIONS_CLASS, _IMAGE_CLASS, _IMAGE_FORMAT_CLASS, _INIT_OK, _INIT_ERROR, _BASE_OPTIONS_CLASS, _RUNNING_MODE_CLASS
    if _INIT_OK or _INIT_ERROR is not None:
        return
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import vision

        _MP_VERSION = getattr(mp, "__version__", "unknown")
        _HANDLANDMARKER_CLASS = vision.HandLandmarker
        _HANDLANDMARKER_OPTIONS_CLASS = vision.HandLandmarkerOptions
        _IMAGE_CLASS = mp.Image
        _IMAGE_FORMAT_CLASS = mp.ImageFormat

        # BaseOptions: 0.10.x → mediapipe.tasks.python.core.base_options
        #             1.5.x  → mediapipe.tasks
        try:
            from mediapipe.tasks import tasks as _mp_tasks
            _BASE_OPTIONS_CLASS = _mp_tasks.BaseOptions
        except ImportError:
            from mediapipe.tasks.python.core import base_options as _bo_mod
            _BASE_OPTIONS_CLASS = _bo_mod.BaseOptions

        # RunningMode: 不同版本位置不同，先试 vision.RunningMode
        try:
            _RUNNING_MODE_CLASS = vision.RunningMode
        except AttributeError:
            from mediapipe.tasks.python.vision.core import vision_task_running_mode as _vrm
            _RUNNING_MODE_CLASS = _vrm.VisionTaskRunningMode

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
                min_hand_detection_confidence=0.1,
                min_hand_presence_confidence=0.05,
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

    # ── 图像预处理增强（关键！OPPO 等 USB 摄像头画面极暗 brightness≈33）──
    # MediaPipe 对暗画面特征检测差，必须在送进去前把画面拉亮。
    # 做两层增强：alpha/beta 拉伸 + CLAHE 自适应直方图均衡（对光照不均更鲁棒）
    try:
        mean_bright = float(rgb.mean())
        if mean_bright < 80:  # ← 从 10 提到 80！OPPO brightness=33 触发增强
            # Layer 1: 简单亮度/对比度拉伸 — 目标拉到 mean≈60
            alpha = min(5.0, 60.0 / max(mean_bright, 0.5))
            beta = 40
            rgb = cv2.convertScaleAbs(rgb, alpha=alpha, beta=beta)

            # Layer 2: CLAHE — 对光照不均更鲁棒
            lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
            l, a, b = cv2.split(lab)
            clahe = cv2.createCLAHE(clipLimit=4.0, tileGridSize=(8, 8))
            l = clahe.apply(l)
            rgb = cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2RGB)

            logger.debug(f"[sign] brightness enhance: {mean_bright:.1f}→{float(rgb.mean()):.1f} alpha={alpha:.2f}")
    except Exception as e:
        logger.debug(f"图像预处理跳过: {e}")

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

    # DEBUG: 打印每次检测的关键指标
    try:
        nh = len(getattr(result, "hand_landmarks", None) or [])
        logger.info(
            f"[sign] detect: rgb_mean={rgb.mean():.1f} shape={rgb.shape[1]}x{rgb.shape[0]} "
            f"num_hands={nh} min_det={0.1} min_presence={0.05}"
        )
    except Exception:
        pass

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


# 静态手势 → 小伴建议对话映射（启发式分类完直接带过去，前端拿来触发对话）
_AGENT_PROMPT = {
    "open_palm": "你好，今天想做什么？",
    "fist":     "加油！我支持你！",
    "thumbs_up": "👍 好的，我马上帮你办。",
    "peace":    "耶！有什么开心事？",
    "rock_on":  "🤘 太棒了！继续加油！",
    "point":    "你是指这个方向吗？",
    "victory":  "✌️ 太棒了，我们胜利啦！",
    "thumbs_down": "看起来你不太高兴，怎么了？",
}


def classify_gesture(detect_result: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把 detect_hands 的输出做启发式静态分类 + 建议对话。

    规则（基于 21 landmarks 的相对位置）：
      - 手指伸展：tip.y < pip.y（图像坐标 y 向下为正，tip 更靠上）
      - 拇指方向：tip.x 与 ip.x 比较 + 手腕方向（判断大拇指向上/向下）
      - 手掌是否正对：wrist 到中指尖向量的 y 分量判断
    """
    if not detect_result.get("available") or detect_result.get("num_hands", 0) == 0:
        return []
    out: List[Dict[str, Any]] = []
    for h in detect_result["hands"]:
        lm = h["landmarks"]
        arr = np.array([(l["x"], l["y"]) for l in lm], dtype=np.float32)
        tips = arr[[4, 8, 12, 16, 20]]
        pips = arr[[3, 6, 10, 14, 18]]
        wrist = arr[0]
        mcp = arr[[1, 5, 9, 13, 17]]

        # 手指伸展（容差 -0.04：手掌正对镜头时 tip/pip y 差小，放宽判定）
        extended = tips[:, 1] < (pips[:, 1] - 0.04)
        thumb_ext = bool(extended[0])
        idx_e, mid_e, ring_e, pinky_e = bool(extended[1]), bool(extended[2]), bool(extended[3]), bool(extended[4])
        fingers = sum([idx_e, mid_e, ring_e, pinky_e])

        # 拇指方向：tip.x - ip.x（右手正值=向右/向上，左手相反 — 用 handedness 校正）
        handed = h["handedness"].lower()
        thumb_tip_x = tips[0][0]
        thumb_ip_x  = pips[0][0]
        # 手腕 → 中指 MCP 向量：判断手掌朝向
        palm_dir = mcp[2] - wrist    # 中指 MCP 相对 wrist 的方向
        palm_up  = palm_dir[1] < -0.05   # y 分量负 = 手掌朝上

        label, zh = "unknown", "未知手势"

        # 1. 全握拳
        if fingers == 0 and not thumb_ext:
            label, zh = "fist", "👊 拳头"
        # 2. 全张开（5 指全伸）
        elif fingers == 4 and thumb_ext:
            label, zh = "open_palm", "🖐️ 手掌展开"
        # 3. 大拇指单独伸出 → 向上/向下
        elif fingers == 0 and thumb_ext:
            thumb_up = tips[0][1] < (pips[0][1] - 0.05)  # tip 更靠上 → 向上
            label, zh = ("thumbs_up", "👍 点赞") if thumb_up else ("thumbs_down", "👎 不好")
        # 4. 食指 + 中指（剪刀/peace）
        elif idx_e and mid_e and not ring_e and not pinky_e:
            label, zh = "peace", "✌️ 剪刀"
        # 5. 食指 + 小指（摇滚 🤘）
        elif idx_e and not mid_e and not ring_e and pinky_e:
            label, zh = "rock_on", "🤘 摇滚"
        # 6. 只有食指伸（指）
        elif idx_e and not mid_e and not ring_e and not pinky_e:
            label, zh = "point", "☝️ 指向"
        # 7. 食指 + 中指 + 小指（victory with thumb in）
        elif idx_e and mid_e and not ring_e and pinky_e:
            label, zh = "victory", "✌️ 胜利"
        # 8. 拇指 + 食指（OK 👌）
        elif thumb_ext and idx_e and not mid_e and not ring_e and not pinky_e:
            # 进一步确认拇指 tip 靠近食指 tip → OK
            dist = np.linalg.norm(tips[0] - tips[1])
            if dist < 0.15:
                label, zh = "ok", "👌 OK"
            else:
                label, zh = "point", "☝️ 指向"

        out.append({
            "handedness": h["handedness"],
            "label": label,
            "zh": zh,
            "finger_extended": {
                "thumb": thumb_ext, "index": idx_e, "middle": mid_e,
                "ring": ring_e, "pinky": pinky_e,
            },
            "confidence": 0.6,
            # ↓ 小伴建议对话 — 前端拿到后触发对话气泡
            "agent_prompt": _AGENT_PROMPT.get(label, None),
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
