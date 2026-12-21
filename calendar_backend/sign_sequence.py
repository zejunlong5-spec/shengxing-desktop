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
import time
import threading
import logging
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any, Optional, Deque

import numpy as np

logger = logging.getLogger(__name__)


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
    target_frames = _CLASSIFIER_META.get("target_frames", 1)
    feat_dim = _CLASSIFIER_META.get("feature_dim", 63)

    # 取中间帧 (最稳定) + 归一化 + flatten
    T = arr.shape[0]
    if target_frames == 1:
        mid = arr[T // 2] if T > 0 else arr[0]
        feat = _normalize_by_wrist(mid).reshape(1, -1)
    else:
        # 多帧 → 取中间 target_frames 帧平均
        start = max(0, (T - target_frames) // 2)
        end = min(T, start + target_frames)
        clip = arr[start:end]
        # 对每帧分别归一化后取平均
        normed = np.stack([_normalize_by_wrist(clip[i]) for i in range(len(clip))])
        feat = normed.mean(axis=0).reshape(1, -1)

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

    if gap < gap_thresh:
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
        self._last_have_hand_ms: float = 0
        self._had_hand_prev: bool = False
        self._completed: Optional[SignSequence] = None   # 已完成待取的序列
        self._sentence: str = ""                         # 已拼接的中文句子
        self._current_gesture: str = ""                  # 当前手势
        self._completed_count: int = 0                    # 累计完成的手语数

    # ── 核心 API ───────────────────────────────────────────
    def push(self, landmarks_63d: np.ndarray, have_hand_or_gesture,
             timestamp_ms: Optional[float] = None) -> None:
        """每帧调用。

        Args:
            landmarks_63d: shape (63,) float32 — 21 landmarks × 3 展平
            have_hand_or_gesture: bool（有没有手）或 dict（gesture 结果）。
                routes/sign.py 传的是 gestures[h_idx] dict，这里提取 classify 字段
            timestamp_ms: 毫秒时间戳（不传用 time.time()）
        """
        ts = timestamp_ms or time.time() * 1000

        # 兼容 bool / dict 两种签名
        if isinstance(have_hand_or_gesture, bool):
            have_hand = have_hand_or_gesture
        else:
            # gesture dict: {"classify": "open_palm", ...} → 有 classify 就等于检测到手
            have_hand = bool(have_hand_or_gesture)

        if have_hand:
            self._current.append(np.asarray(landmarks_63d, dtype=np.float32))
            self._current_ts.append(ts)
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
        result = []
        # 先尝试 sklearn MLP 推理
        pred = self.predict_sequence_class()
        if pred:
            result.append({
                "gesture": pred.get("label"),
                "zh": pred.get("zh", pred.get("label", "")),
                "confidence": pred.get("confidence", 0),
                "frames": len(seq.frames),
                "duration_ms": int(seq.duration_ms),
                "source": pred.get("source", "sklearn_mlp"),
                "top3": pred.get("top3", []),
            })
        else:
            # 没有模型时返回基础信息
            result.append({
                "gesture": None, "zh": None, "confidence": 0,
                "frames": len(seq.frames), "duration_ms": int(seq.duration_ms),
                "source": "no_model",
            })
        self._completed_count += 1
        return result

    # ── 状态查询 ───────────────────────────────────────────
    def get_state(self) -> Dict[str, Any]:
        result = {
            "active": len(self._current) > 0,
            "frames": len(self._current),
            "gesture": None,
            "pending_sequence": self._completed is not None,
            "pending_frames": len(self._completed.frames) if self._completed else 0,
            # routes/sign.py /sequence 端点依赖的额外字段
            "sentence": self._sentence,
            "current_sign": self._current_gesture,
            "completed_count": self._completed_count,
        }
        return result

    def reset(self) -> None:
        self._current.clear()
        self._current_ts.clear()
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
                start_ms=self._current_ts[0],
                end_ms=end_ms,
            )
            # 如果上一个序列还没被 consume，跳过（不覆盖）
            if self._completed is None:
                self._completed = seq
        self._current.clear()
        self._current_ts.clear()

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
        return predict_sequence_with_model(seq.as_array())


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


def landmarks_to_vector(landmarks: Dict[int, Dict[str, float]]) -> np.ndarray:
    """sign.py 接口：21 landmarks dict → 63D flat array。"""
    vec = []
    for i in range(21):
        lm = landmarks.get(i, {"x": 0, "y": 0, "z": 0})
        vec.extend([lm.get("x", 0), lm.get("y", 0), lm.get("z", 0)])
    return np.array(vec, dtype=np.float32)
