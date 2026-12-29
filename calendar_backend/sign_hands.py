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

# GestureRecognizer 单例（可选，初始化失败就跳过）
_GESTURE_RECOGNIZER = None
_GESTURE_TASK_PATH = os.path.join(os.path.dirname(__file__), "models", "gesture_recognizer.task")
# 官方 7 类手势神经网络（float16，约 8MB）。2026-12-29 之前这个文件不存在，
# 导致识别一直走启发式 → 用户反馈"根本识别不了多少"。现在缺失就自动下载。
_GESTURE_TASK_URL = (
    "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
    "gesture_recognizer/float16/latest/gesture_recognizer.task"
)
# 神经网络判定的最低置信度，可用环境变量微调（越低越灵敏、越容易误报）
_GESTURE_MIN_SCORE = float(os.environ.get("SIGN_MP_MIN_SCORE", "0.4"))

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

        # 尝试初始化 GestureRecognizer（可选，失败不阻塞主功能）
        _init_gesture_recognizer()
    except Exception as e:  # noqa: BLE001
        _INIT_ERROR = f"{type(e).__name__}: {e}"
        logger.error(f"sign_hands init FAILED: {_INIT_ERROR}")


def _init_gesture_recognizer() -> None:
    """懒加载 GestureRecognizer 单例（官方 7 类神经网络分类）。

    前置条件：_INIT_OK 已 True，_GESTURE_TASK_PATH 存在。
    初始化失败 → 启发式 fallback，不影响主流程。
    """
    global _GESTURE_RECOGNIZER
    if _GESTURE_RECOGNIZER is not None:
        return
    if not os.path.exists(_GESTURE_TASK_PATH):
        # 缺文件时先尝试下载，失败再退启发式（离线机器也不会崩）
        try:
            os.makedirs(_MODELS_DIR, exist_ok=True)
            logger.info(f"下载 gesture_recognizer.task ({_GESTURE_TASK_URL})")
            tmp = _GESTURE_TASK_PATH + ".part"
            urllib.request.urlretrieve(_GESTURE_TASK_URL, tmp)
            os.replace(tmp, _GESTURE_TASK_PATH)
            logger.info(f"gesture task 下载完成: {os.path.getsize(_GESTURE_TASK_PATH)} bytes")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"gesture task 下载失败，先用启发式: {e}")
            return
    if not os.path.exists(_GESTURE_TASK_PATH):
        logger.debug("GestureRecognizer task 文件不存在，跳过（启发式 fallback）")
        return
    try:
        from mediapipe.tasks.python import vision
        gr = vision.GestureRecognizer.create_from_options(
            vision.GestureRecognizerOptions(
                base_options=_BASE_OPTIONS_CLASS(model_asset_path=_GESTURE_TASK_PATH),
                running_mode=_RUNNING_MODE_CLASS.IMAGE
                if hasattr(_RUNNING_MODE_CLASS, "IMAGE")
                else _RUNNING_MODE_CLASS.VISION_IMAGE_MODE,
                num_hands=2,
                min_hand_detection_confidence=0.05,
                min_hand_presence_confidence=0.05,
            )
        )
        _GESTURE_RECOGNIZER = gr
        logger.info(f"GestureRecognizer init OK (task={os.path.getsize(_GESTURE_TASK_PATH)} bytes)")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"GestureRecognizer init failed (启发式 fallback): {e}")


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


# ── landmarks 工具 ───────────────────────────────────────────────

def landmarks_to_vector(landmarks: Dict[int, Dict[str, float]]) -> np.ndarray:
    """21 landmarks dict → 63D flat array。sign_collect / sign_sequence 都用。"""
    vec = []
    for i in range(21):
        lm = landmarks.get(i, {"x": 0, "y": 0, "z": 0})
        vec.extend([lm.get("x", 0), lm.get("y", 0), lm.get("z", 0)])
    return np.array(vec, dtype=np.float32)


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


# MediaPipe 官方 7 种 canned gestures → 中文 + 小伴对话
_MP_GESTURE_MAP = {
    "Open_Palm":    ("🖐️ 手掌展开",  "你好，今天想做什么？"),
    "Closed_Fist":  ("👊 拳头",     "加油！我支持你！"),
    "Pointing_Up":  ("☝️ 指上",     "你在指什么？"),
    "Thumb_Up":     ("👍 点赞",     "好的，我马上帮你办。"),
    "Thumb_Down":   ("👎 不好",     "看起来你不太高兴，怎么了？"),
    "Victory":      ("✌️ 剪刀",     "耶！有什么开心事？"),
    "ILoveYou":     ("🤟 爱你",     "我也爱你！❤️"),
}

# 启发式 → 中文 + 对话（更丰富的组合覆盖）
_HEURISTIC_MAP = {
    # (thumb, index, middle, ring, pinky, thumb_up?, thumb_tip_near_index_tip?)
    # → (label, zh, agent_prompt)
}

def _finger_flags(arr: np.ndarray) -> List[bool]:
    """判断 5 指是否伸展——用「指尖到手腕距离 > 指节到手腕距离」，旋转不变。

    旧实现用 `tip.y < pip.y - 0.04`（只比垂直方向），手一横过来/手背朝镜头就全判反，
    这是"识别不出东西"的主因之一。距离比与手的朝向无关，侧着、斜着都成立。
    """
    wrist = arr[0]
    tips = arr[[4, 8, 12, 16, 20]]
    pips = arr[[3, 6, 10, 14, 18]]
    d_tip = np.linalg.norm(tips - wrist, axis=1)
    d_pip = np.linalg.norm(pips - wrist, axis=1)
    # 指尖明显更远 → 伸直；留 8% 容差，避免手指微微弯曲时误判
    return [bool(dt > dp * 1.12) for dt, dp in zip(d_tip, d_pip)]


def _classify_heuristic(lm: List[Dict[str, float]]) -> Dict[str, Any]:
    """基于 21 landmarks 的精细启发式分类。

    关键思路：
      1. 5 指伸展 boolean 组合 → 第一层粗分
      2. 拇指方向（tip 相对 IP 的位置）→ 区分向上/向下
      3. 拇指 tip ↔ 食指 tip 距离 → 判断 OK 圈
      4. 食指方向（tip 相对 MCP）→ 判断是水平指还是上指
    """
    arr = np.array([(l["x"], l["y"]) for l in lm], dtype=np.float32)
    tips = arr[[4, 8, 12, 16, 20]]
    pips = arr[[3, 6, 10, 14, 18]]
    wrist = arr[0]
    mcp = arr[[1, 5, 9, 13, 17]]

    # 手指伸展：旋转无关的距离判据（旧版只比 y，手横过来必错）
    t, i, m, r, p_ = _finger_flags(arr)

    # 辅助特征
    thumb_up = tips[0][1] < (pips[0][1] - 0.05)       # thumb tip 比 IP 上 → 向上
    thumb_index_dist = float(np.linalg.norm(tips[0] - tips[1]))  # 拇指 tip ↔ 食指 tip
    thumb_near_index = thumb_index_dist < 0.12        # 拇指食指靠近 → OK 圈
    index_up = tips[1][1] < (mcp[1][1] - 0.05)        # 食指 tip 比 MCP 上 → 向上
    index_right = tips[1][0] > (mcp[1][0] + 0.03)    # 食指 tip 在 MCP 右边 → 水平指右
    index_left = tips[1][0] < (mcp[1][0] - 0.03)      # 食指 tip 在 MCP 左边 → 水平指左
    palm_dir_y = float((mcp[2] - wrist)[1])           # 手掌整体方向 y 分量

    fingers = sum([i, m, r, p_])

    label, zh, prompt = "unknown", "未知手势", None

    # ═══════════════════════════════════════════════════════════
    # 1. 全握拳
    if not t and fingers == 0:
        label, zh, prompt = "fist", "👊 拳头", "加油！我支持你！"

    # 2. 全张开（5 指全伸）
    elif t and fingers == 4:
        label, zh, prompt = "open_palm", "🖐️ 手掌展开", "你好，今天想做什么？"

    # 3. 食指 + 中指 + 无名指 + 小指（4 指伸，拇指收）
    elif not t and fingers == 4:
        label, zh, prompt = "open_hand", "✋ 摊开", "好的，我明白了。"

    # 4. 拇指 + 食指 → 关键分支（OK vs 点赞+指 vs 其他）
    elif t and i and not m and not r and not p_:
        if thumb_near_index:
            # 拇指食指 tip 靠近形成圆圈 → OK
            label, zh, prompt = "ok", "👌 OK", "好的，收到！"
        elif thumb_up and (index_left or index_right):
            # 拇指上 + 食指水平伸（不握拳）→ 🖒 "棒/好"（中国手语"好"）
            label, zh, prompt = "good", "🖒 棒", "👍 好的，太棒了！"
        elif not thumb_up:
            # 拇指下 + 食指伸 → 可能是 "6"（中国手语数字）
            label, zh, prompt = "number_6", "6️⃣ 数字 6", "这是数字 6。"
        elif thumb_up and index_up:
            # 拇指上 + 食指上 → 也像点赞，但不完全是
            label, zh, prompt = "thumbs_up", "👍 点赞", "好的，我马上帮你办。"
        else:
            label, zh, prompt = "thumbs_up", "👍 点赞", "好的，我马上帮你办。"

    # 5. 只有拇指伸（其他收）→ 纯点赞/点踩
    elif t and fingers == 0:
        label = "thumbs_up" if thumb_up else "thumbs_down"
        zh = "👍 点赞" if thumb_up else "👎 不好"
        prompt = "好的，我马上帮你办。" if thumb_up else "看起来你不太高兴，怎么了？"

    # 6. 只有食指伸 → 指向
    elif not t and i and not m and not r and not p_:
        label, zh, prompt = "point", "☝️ 指向", "你是指这个方向吗？"

    # 7. 食指 + 中指 → 剪刀/peace（或 ✌️）
    elif not t and i and m and not r and not p_:
        label, zh, prompt = "peace", "✌️ 剪刀", "耶！有什么开心事？"

    # 8. 食指 + 小指 → 🤘 摇滚
    elif not t and i and not m and not r and p_:
        label, zh, prompt = "rock_on", "🤘 摇滚", "🤘 太棒了！继续加油！"

    # 9. 拇指 + 食指 + 中指 → "7" 或 "OK with extra"
    elif t and i and m and not r and not p_:
        if thumb_near_index:
            label, zh, prompt = "ok", "👌 OK", "好的，收到！"
        else:
            label, zh, prompt = "fingers_three", "🤙 三指", "好的，没问题！"

    # 10. 拇指 + 小指 → 📞 "打电话"
    elif t and not i and not m and not r and p_:
        label, zh, prompt = "call", "📞 打电话", "你要给谁打电话吗？"

    # 11. 食指 + 中指 + 小指（拇指收）→ ✌️ 另一种胜利
    elif not t and i and m and not r and p_:
        label, zh, prompt = "victory", "✌️ 胜利", "✌️ 太棒了，我们胜利啦！"

    # 12. 拇指 + 食指 + 小指（中指、无名指收）→ 🤟 "我爱你"
    elif t and i and not m and not r and p_:
        label, zh, prompt = "iloveyou", "🤟 爱你", "我也爱你！❤️"

    # 13. 拇指 + 中指 + 小指 → 🤙 "hang loose / 六"
    elif t and not i and not m and not r and p_:
        # 这个组合实际上是 thumbs_up+pinky，不太常见
        label, zh, prompt = "thumbs_up", "👍 点赞", "好的，我马上帮你办。"

    # 14. 四指收但拇指伸 → 已在 #5
    # 15. 两指以上伸但不匹配任何模式 → 尽力识别

    return {
        "label": label, "zh": zh, "agent_prompt": prompt,
    }


def classify_gesture(detect_result: Dict[str, Any], frame_input: Any = None) -> List[Dict[str, Any]]:
    """手势分类 — 双保险：先 MediaPipe GestureRecognizer，不行 fallback 启发式。

    Args:
        detect_result: detect_hands 返回值
        frame_input:   可选，原始图像（bytes/base64/np.ndarray）。
                       提供了就跑 GestureRecognizer；不提供只用启发式。
    """
    if not detect_result.get("available") or detect_result.get("num_hands", 0) == 0:
        return []

    out: List[Dict[str, Any]] = []
    for h_idx, h in enumerate(detect_result["hands"]):
        # ── 第一优先级：MediaPipe GestureRecognizer（神经网络）──
        mp_result = None
        if _GESTURE_RECOGNIZER is not None and frame_input is not None:
            try:
                rgb = _decode_frame(frame_input)
                if float(rgb.mean()) < 80:
                    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
                    l_img, a_img, b_img = cv2.split(lab)
                    l_img = cv2.createCLAHE(clipLimit=4.0, tileGridSize=(8, 8)).apply(l_img)
                    rgb = cv2.cvtColor(cv2.merge([l_img, a_img, b_img]), cv2.COLOR_LAB2RGB)
                mp_img = _IMAGE_CLASS(image_format=_IMAGE_FORMAT_CLASS.SRGB, data=rgb)
                mp_res = _GESTURE_RECOGNIZER.recognize(mp_img)
                if mp_res.gestures and mp_res.gestures[h_idx]:
                    top = mp_res.gestures[h_idx][0]
                    cat = top.category_name
                    if cat and cat != "None" and top.score >= _GESTURE_MIN_SCORE:
                        mp_result = (cat, float(top.score))
                    else:
                        logger.debug(
                            f"[sign] NN 低分/None: cat={cat} score={float(getattr(top, 'score', 0)):.2f} "
                            f"threshold={_GESTURE_MIN_SCORE} → 走启发式"
                        )
            except Exception as e:  # noqa: BLE001
                logger.debug(f"GestureRecognizer fallback: {e}")

        if mp_result:
            cat, score = mp_result
            zh, prompt = _MP_GESTURE_MAP.get(cat, (cat, None))
            out.append({
                "handedness": h["handedness"], "label": cat, "zh": zh,
                "finger_extended": None, "confidence": score,
                "agent_prompt": prompt, "method": "mediapipe_gesture_recognizer",
            })
            continue

        # ── Fallback：精细启发式 ────────────────────────────────────
        lm = h["landmarks"]
        arr = np.array([(l["x"], l["y"]) for l in lm], dtype=np.float32)
        flags = _finger_flags(arr)
        finger_ext = {
            "thumb": flags[0], "index": flags[1],
            "middle": flags[2], "ring": flags[3],
            "pinky": flags[4],
        }

        h_result = _classify_heuristic(lm)
        out.append({
            "handedness": h["handedness"],
            "label": h_result["label"], "zh": h_result["zh"],
            "finger_extended": finger_ext, "confidence": 0.6,
            "agent_prompt": h_result["agent_prompt"],
            "method": "heuristic",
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
