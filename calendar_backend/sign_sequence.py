"""连续手语识别引擎 — 基于 21 landmarks 序列 + 可选 sklearn LSTM 模型。

三层识别架构：
  1. MediaPipe HandLandmarker → 每帧 21 landmarks
  2. sklearn MLPClassifier（可选，train 过的话）→ 序列级分类
  3. 启发式 fallback → 静态手势串

用法（后端每帧调用）：
    seq = SignSequenceBuffer()
    seq.push(landmarks_21x3_dict, gesture_label, timestamp_ms)
    # 训练模型后：seq.predict_sequence_class() → label/zh/conf
"""

from __future__ import annotations

import os
import re
import time
import threading
import logging
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional, Deque

import numpy as np

logger = logging.getLogger(__name__)


# ── 静态手势 → 句子用词 ─────────────────────────────────────────
# 本应用自己的手势词表（与 README 设计边界一致：不等同标准中国手语）。
# 连续手语模型只训过 5 个动态词（你好/再见/谢谢/早上好/休息），其余手势
# 以前全部被丢掉——用户比 👍/✌️/🤟 半天，句子一个字都不出。
# 现在：模型没把握时，用「整段里稳定多数」的静态手势兜底成词。
_SENTENCE_WORD: Dict[str, str] = {
    "Open_Palm": "你好", "open_palm": "你好", "open_hand": "你好",
    "Closed_Fist": "加油", "fist": "加油", "rock_on": "加油",
    "Thumb_Up": "好的", "thumbs_up": "好的", "good": "好的",
    "Thumb_Down": "不好", "thumbs_down": "不好",
    "Victory": "耶", "peace": "耶", "victory": "胜利",
    "ILoveYou": "我爱你", "iloveyou": "我爱你",
    "Pointing_Up": "这边", "point": "这边",
    "ok": "好的", "fingers_three": "好的",
    "call": "打电话", "number_6": "6",
}

_WORD_CLEAN_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


def _clean_word(zh: str) -> str:
    """去掉 emoji/空格等装饰，只留中英文数字（'👍 点赞' → '点赞'）。"""
    return _WORD_CLEAN_RE.sub("", zh or "")


def _gesture_vote(gestures: List[Optional[Dict[str, Any]]]) -> Optional[tuple]:
    """一段序列里的静态手势多数表决。

    要求：≥5 帧有有效手势、最高票占比 ≥60%、平均置信度 ≥0.4。
    返回 (label, zh, avg_conf)；不满足 → None（宁可不拼词，也不硬猜）。
    """
    valid = [g for g in gestures
             if g and g.get("label") and g["label"] not in ("unknown", "None")]
    if len(valid) < 5:
        return None
    counts: Dict[str, int] = {}
    for g in valid:
        counts[g["label"]] = counts.get(g["label"], 0) + 1
    label, n = max(counts.items(), key=lambda kv: kv[1])
    if n / len(valid) < 0.6:
        return None
    members = [g for g in valid if g["label"] == label]
    conf = sum(float(g.get("confidence") or 0.0) for g in members) / len(members)
    if conf < 0.4:
        return None
    zh = next((g.get("zh") for g in members if g.get("zh")), label)
    return label, zh, conf


# 静态保持 vs 动态手语 的运动量阈值（腕+指尖原始坐标的帧间标准差均值）。
# 实测：5 词动态模型对随机静止手型也会硬猜（30 段随机输入 15 段判"谢谢"），
# 所以「手几乎没动」的序列不该交给动态词模型，直接走静态手势表决。
# 真实摄像头静止抖动约 0.005~0.015；挥手/弯指等动态动作 ≥0.03。
STATIC_MOTION_THRESH = float(os.environ.get("SIGN_STATIC_MOTION", "0.02"))


def _sequence_motion(arr_T21x3: np.ndarray) -> float:
    """腕 + 5 指尖的原始归一化坐标在帧间的标准差均值（不做腕归一，保留平移信息）。

    挥手时腕会左右移动——腕归一化会把平移抹掉，所以这里用原始坐标。
    """
    if arr_T21x3.ndim != 3 or arr_T21x3.shape[0] < 2:
        return 0.0
    pts = arr_T21x3[:, [0, 4, 8, 12, 16, 20], :2]
    return float(pts.std(axis=0).mean())


# ── sklearn 分类器（可选，延迟加载）────────────────────────────
_CLASSIFIER_BUNDLE = None
_CLASSIFIER_META = None
_ENSEMBLE_MODE = None
_ENSEMBLE_MODELS = None
_LOCK = threading.Lock()

_MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "models", "sign_classifier.joblib")


def _normalize_by_wrist(arr_21x3: np.ndarray) -> np.ndarray:
    """MediaPipe 原生归一: 以 wrist(lm0) 为原点 + 手尺寸归一。

    和训练时保持一致！StandardScaler 对手部 landmarks 不如这个好。
    """
    wrist = arr_21x3[0]
    middle_mcp = arr_21x3[9]
    scale = np.linalg.norm(middle_mcp - wrist) + 1e-8
    return (arr_21x3 - wrist) / scale


def _try_load_classifier() -> bool:
    """加载 sklearn 分类器（支持旧版单模型 + 新版多模型集成）。"""
    global _CLASSIFIER_BUNDLE, _CLASSIFIER_META, _ENSEMBLE_MODE, _ENSEMBLE_MODELS
    if _CLASSIFIER_BUNDLE is not None:
        return True
    if not os.path.exists(_MODEL_PATH):
        return False
    try:
        import joblib
        with _LOCK:
            if _CLASSIFIER_BUNDLE is None:
                bundle = joblib.load(_MODEL_PATH)
                _CLASSIFIER_META = bundle.get("meta", {})
                if "models" in bundle and bundle.get("ensemble") == "soft_vote":
                    # 新版多模型集成
                    _ENSEMBLE_MODE = "soft_vote"
                    _ENSEMBLE_MODELS = bundle["models"]
                    _CLASSIFIER_BUNDLE = bundle
                    logger.info(f"[sign_seq] 集成加载! models={list(_ENSEMBLE_MODELS.keys())} "
                                f"labels={_CLASSIFIER_META.get('label_names')}")
                else:
                    # 旧版单模型
                    _CLASSIFIER_BUNDLE = bundle
                    _ENSEMBLE_MODE = "single"
                    _ENSEMBLE_MODELS = {"main": bundle["model"]}
                    logger.info(f"[sign_seq] 单模型加载! labels={_CLASSIFIER_META.get('label_names')}")
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[sign_seq] classifier load failed: {e}")
        return False


def predict_sequence_with_model(landmarks_sequence: np.ndarray) -> Optional[Dict[str, Any]]:
    """用 sklearn 模型对一段 landmarks 序列做分类。

    Args:
        landmarks_sequence: shape (T, 21, 3) — 原始 MediaPipe landmarks

    Returns:
        {"label": str, "zh": str, "confidence": float, "top3": [...]} 或 None
        如果置信度 gap < threshold → label="unknown"
    """
    if not _try_load_classifier():
        return None

    arr = np.asarray(landmarks_sequence, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[1] != 21:
        return None

    # 训练时用了 normalize_by_wrist — 推理也必须！
    target_frames = int(_CLASSIFIER_META.get("target_frames", 1) or 1)
    # 注意：老 bundle 里 feature_dim 写的是 63（单帧），真实输入维度在 input_dim（30×63=1890）。
    # 优先读 input_dim，读不到再退回 feature_dim。
    feat_dim = int(_CLASSIFIER_META.get("input_dim") or _CLASSIFIER_META.get("feature_dim") or 63)

    T = arr.shape[0]
    if target_frames <= 1:
        # 单帧模型：取中间帧（最稳定）+ 归一化 + flatten
        mid = arr[T // 2] if T > 0 else arr[0]
        feat = _normalize_by_wrist(mid).reshape(1, -1)
    else:
        # 多帧模型：把序列按时间线性重采样到 target_frames 帧，
        # 每帧用 wrist 归一化后「拼接」（1890 维）——训练时就是 flatten 后的序列。
        if T <= 0:
            return None
        idx = np.linspace(0, T - 1, target_frames)
        picked = arr[np.rint(idx).astype(int)]
        normed = np.stack([_normalize_by_wrist(picked[i]) for i in range(len(picked))])
        if feat_dim == 63 * target_frames:
            feat = normed.reshape(1, -1)          # 拼接：T×63
        else:
            feat = normed.mean(axis=0).reshape(1, -1)  # 模型只要单帧特征时退回平均

    # 确保 feature_dim 匹配
    if feat.shape[1] != feat_dim:
        logger.warning(f"[sign_seq] feature dim mismatch: {feat.shape[1]} vs {feat_dim}")
        return None

    # 推理 — soft vote 集成
    all_probas = []
    for m in _ENSEMBLE_MODELS.values():
        all_probas.append(m.predict_proba(feat)[0])
    proba = np.mean(all_probas, axis=0) if len(all_probas) > 1 else all_probas[0]

    label_names = _CLASSIFIER_META["label_names"]
    label_id = int(np.argmax(proba))
    label_name = label_names[label_id] if label_id < len(label_names) else str(label_id)
    conf = float(proba[label_id])

    # gap 阈值
    gap_thresh = _CLASSIFIER_META.get("confidence_gap_threshold", 0.15)
    top1 = proba[label_id]
    top2 = float(np.sort(proba)[-2])
    gap = top1 - top2

    # 绝对置信度阈值（可用 SIGN_SEQ_MIN_CONF 覆盖）：太低不硬猜，避免误导
    min_conf = float(os.environ.get("SIGN_SEQ_MIN_CONF", "0.55"))

    if gap < gap_thresh or top1 < min_conf:
        label_name = "unknown"
        zh = "🤔 不确定"
    else:
        zh_map = _CLASSIFIER_META.get("zh_map", {})
        zh = zh_map.get(label_name, label_name)

    top3 = sorted(
        [(label_names[i], float(p)) for i, p in enumerate(proba) if i < len(label_names)],
        key=lambda x: -x[1],
    )[:3]

    src = "sklearn_ensemble" if _ENSEMBLE_MODE == "soft_vote" else "sklearn_mlp"

    return {
        "label": label_name, "zh": zh, "confidence": conf,
        "gap": gap, "top3": top3, "source": src,
    }


# ── SignSequenceBuffer：真正的连续手语序列缓冲 ────────────────

# 触发序列结束的参数
END_GAP_MS = 500           # 手消失 >500ms → 认为当前手语结束
MIN_SEQ_FRAMES = 8         # 至少 8 帧才成立一个有效序列
MAX_SEQ_FRAMES = 90        # 超过 90 帧强制切分（避免连续动作混在一起）
TARGET_FRAMES = 30         # 推理时 pad/truncate 到多少帧


@dataclass
class SignSequence:
    """一段已完成的手语序列。"""
    frames: List[np.ndarray] = field(default_factory=list)   # [(63,), ...]
    timestamps: List[float] = field(default_factory=list)    # ms
    gestures: List[Optional[Dict[str, Any]]] = field(default_factory=list)  # 每帧静态手势（可空）
    start_ms: float = 0
    end_ms: float = 0

    @property
    def duration_ms(self) -> float:
        return self.end_ms - self.start_ms

    @property
    def is_valid(self) -> bool:
        return MIN_SEQ_FRAMES <= len(self.frames) <= MAX_SEQ_FRAMES

    def as_array(self) -> np.ndarray:
        """→ (T, 63) float32."""
        return np.stack(self.frames, axis=0) if self.frames else np.zeros((0, 63), dtype=np.float32)


class SignSequenceBuffer:
    """手部 landmarks 序列缓冲 + 过渡检测 + 推理。

    用法（后端每帧 push 一次）：
        sb = get_sequence_buffer()
        sb.push(landmarks_21x3_dict, ts_ms)      # 每帧
        if sb.pending_sequence_ready():
            seq = sb.consume_completed()          # 拿已完成的手语序列
            result = sb.predict_sequence_class()  # sklearn MLP 推理
    """

    def __init__(self) -> None:
        self._current: List[np.ndarray] = []
        self._current_ts: List[float] = []
        self._current_gestures: List[Optional[Dict[str, Any]]] = []
        self._last_have_hand_ms: float = 0
        self._had_hand_prev: bool = False
        self._completed: Optional[SignSequence] = None   # 已完成待取的序列
        self._sentence: str = ""                         # 已拼接的中文句子
        self._current_gesture: str = ""                  # 当前手势
        self._completed_count: int = 0                    # 累计完成的手语数

    # ── 核心 API ───────────────────────────────────────────
    def push(self, landmarks_63d: np.ndarray, have_hand_or_gesture,
             timestamp_ms: Optional[float] = None, ts_ms: Optional[float] = None) -> None:
        """每帧调用。

        Args:
            landmarks_63d: shape (63,) float32 — 21 landmarks × 3 展平
            have_hand_or_gesture: bool（有没有手）或 dict（gesture 结果）。
                routes/sign.py 传的是 gestures[h_idx] dict，这里提取 classify 字段
            timestamp_ms: 毫秒时间戳（不传用 time.time()）
            ts_ms: timestamp_ms 的兼容别名（routes/sign.py 里传的是这个）
        """
        ts = timestamp_ms or ts_ms or time.time() * 1000

        # 兼容 bool / dict 两种签名
        gesture: Optional[Dict[str, Any]] = None
        if isinstance(have_hand_or_gesture, bool):
            have_hand = have_hand_or_gesture
        else:
            # gesture dict: {"label": "Thumb_Up", "zh": ...} → 有 classify 就等于检测到手
            have_hand = bool(have_hand_or_gesture)
            if isinstance(have_hand_or_gesture, dict):
                gesture = have_hand_or_gesture

        if have_hand:
            self._current.append(np.asarray(landmarks_63d, dtype=np.float32))
            self._current_ts.append(ts)
            self._current_gestures.append(gesture)
            self._last_have_hand_ms = ts
            self._had_hand_prev = True

            # 超长强制切分
            if len(self._current) >= MAX_SEQ_FRAMES:
                self._finalize_current(ts)

        else:
            # 手消失 — 检查 gap 是否够大来结束当前序列
            if self._current:
                gap = ts - self._last_have_hand_ms
                if gap > END_GAP_MS:
                    self._finalize_current(self._last_have_hand_ms)

    def consume_new_signs(self) -> List[Dict[str, Any]]:
        """routes/sign.py 兼容接口：取走已完成序列并返回 sign list。"""
        seq = self.consume_completed()
        if seq is None:
            return []
        # 先用 sklearn MLP 推理（注意：seq 已经被取走，必须直接喂它，不能再读 self._completed）
        arr = seq.as_array()
        if arr.ndim == 2 and arr.shape[1] == 63:
            arr = arr.reshape(-1, 21, 3)
        # 运动量闸门：手几乎没动（静态保持）→ 不交给动态词模型（它对静止手型会硬猜），
        # 直接走静态手势表决；有动作才用动态词模型（你好/再见/谢谢/早上好/休息）。
        motion = _sequence_motion(arr)
        static_hold = motion < STATIC_MOTION_THRESH
        pred = None if static_hold else predict_sequence_with_model(arr)

        entry: Optional[Dict[str, Any]] = None
        word: Optional[str] = None
        if pred and pred.get("label") and pred["label"] != "unknown":
            # 动态词模型有把握 → 优先用它（你好/再见/谢谢/早上好/休息）
            entry = {
                "gesture": pred.get("label"),
                "zh": pred.get("zh", pred.get("label", "")),
                "confidence": pred.get("confidence", 0),
                "frames": len(seq.frames),
                "duration_ms": int(seq.duration_ms),
                "source": pred.get("source", "sklearn_mlp"),
                "top3": pred.get("top3", []),
            }
            word = pred.get("zh") or pred.get("label")
        else:
            # 模型没把握 → 静态手势多数表决兜底（👍/✌️/🤟 等不再被白白丢掉）
            vote = _gesture_vote(seq.gestures)
            if vote:
                label, zh, conf = vote
                word = _SENTENCE_WORD.get(label) or _clean_word(zh) or label
                entry = {
                    "gesture": label,
                    "zh": word,
                    "confidence": round(conf, 3),
                    "frames": len(seq.frames),
                    "duration_ms": int(seq.duration_ms),
                    "source": "gesture_vote",
                    "top3": [],
                }

        if entry is None:
            if pred:
                entry = {
                    "gesture": pred.get("label"),
                    "zh": pred.get("zh", pred.get("label", "")),
                    "confidence": pred.get("confidence", 0),
                    "frames": len(seq.frames),
                    "duration_ms": int(seq.duration_ms),
                    "source": pred.get("source", "sklearn_mlp"),
                    "top3": pred.get("top3", []),
                }
            else:
                # 没有模型也没有稳定手势时返回基础信息
                entry = {
                    "gesture": None, "zh": None, "confidence": 0,
                    "frames": len(seq.frames), "duration_ms": int(seq.duration_ms),
                    "source": "no_model",
                }

        self._completed_count += 1
        # 拼句子：只拼有把握的词（unknown 不拼，避免句子变成"不确定不确定"）；词间留空格更好读
        if word:
            self._current_gesture = word
            if len(self._sentence) < 60:
                self._sentence = f"{self._sentence} {word}".strip() if self._sentence else word
        entry["motion"] = round(motion, 4)
        entry["static_hold"] = static_hold
        return [entry]

    # ── 状态查询 ───────────────────────────────────────────
    def _live_word(self) -> str:
        """手还在画面里时的「当前手势」：最近 8 帧里出现 ≥3 次的多数手势。

        以前 current_sign 只在一段结束后才更新，用户比着手势的当下屏幕什么都没有，
        体验上就是"识别不了"。这里给即时反馈（不影响最终拼句的多数表决）。
        """
        recent = self._current_gestures[-8:]
        valid = [g for g in recent
                 if g and g.get("label") and g["label"] not in ("unknown", "None")]
        if len(valid) < 3:
            return ""
        counts: Dict[str, int] = {}
        for g in valid:
            counts[g["label"]] = counts.get(g["label"], 0) + 1
        label, n = max(counts.items(), key=lambda kv: kv[1])
        if n < 3:
            return ""
        zh = next((g.get("zh") for g in valid if g.get("label") == label and g.get("zh")), label)
        return _SENTENCE_WORD.get(label) or _clean_word(zh) or label

    def get_state(self) -> Dict[str, Any]:
        live = self._live_word() if self._current else ""
        result = {
            "active": len(self._current) > 0,
            "frames": len(self._current),
            "gesture": live or self._current_gesture or None,
            "pending_sequence": self._completed is not None,
            "pending_frames": len(self._completed.frames) if self._completed else 0,
            # routes/sign.py /sequence 端点依赖的额外字段
            "sentence": self._sentence,
            "current_sign": live or self._current_gesture,
            "completed_count": self._completed_count,
        }
        return result

    def reset(self) -> None:
        self._current.clear()
        self._current_ts.clear()
        self._current_gestures.clear()
        self._completed = None
        self._had_hand_prev = False
        self._last_have_hand_ms = 0
        self._sentence = ""
        self._current_gesture = ""
        self._completed_count = 0

    def _finalize_current(self, end_ms: float) -> None:
        """把当前缓冲打包成已完成序列。"""
        if MIN_SEQ_FRAMES <= len(self._current) <= MAX_SEQ_FRAMES:
            seq = SignSequence(
                frames=list(self._current),
                timestamps=list(self._current_ts),
                gestures=list(self._current_gestures),
                start_ms=self._current_ts[0],
                end_ms=end_ms,
            )
            # 如果上一个序列还没被 consume，跳过（不覆盖）
            if self._completed is None:
                self._completed = seq
        self._current.clear()
        self._current_ts.clear()
        self._current_gestures.clear()

    def pending_sequence_ready(self) -> bool:
        """有没有已完成待取的手语序列？"""
        return self._completed is not None

    def consume_completed(self) -> Optional[SignSequence]:
        """取走已完成的序列（取走后清空）。"""
        seq = self._completed
        self._completed = None
        return seq

    def predict_sequence_class(self) -> Optional[Dict[str, Any]]:
        """对已完成序列做 sklearn MLP 推理。"""
        seq = self._completed
        if seq is None or not seq.is_valid:
            return None
        arr = seq.as_array()                      # (T, 63) flat
        if arr.ndim == 2 and arr.shape[1] == 63:
            arr = arr.reshape(-1, 21, 3)          # → (T, 21, 3)，模型要求 3D
        return predict_sequence_with_model(arr)


_instance: Optional[SignSequenceBuffer] = None
_instance_lock = threading.Lock()


def get_sequence_buffer() -> SignSequenceBuffer:
    """返回全局单例 SignSequenceBuffer。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = SignSequenceBuffer()
    return _instance


def landmarks_to_vector(landmarks) -> np.ndarray:
    """sign.py 接口：21 landmarks → 63D flat array。

    兼容两种入参：
      - dict[int, {"x","y","z"}]（老接口）
      - list[{"x","y","z"}]（sign_hands.detect_hands 现在的真实返回）
    """
    vec: List[float] = []
    for i in range(21):
        if isinstance(landmarks, dict):
            lm = landmarks.get(i) or {"x": 0, "y": 0, "z": 0}
        else:
            seq = landmarks or []
            lm = seq[i] if i < len(seq) else {"x": 0, "y": 0, "z": 0}
        vec.extend([lm.get("x", 0), lm.get("y", 0), lm.get("z", 0)])
    return np.array(vec, dtype=np.float32)
