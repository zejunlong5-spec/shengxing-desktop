"""手语序列模型（models/sign_classifier.joblib）推理链路测试。

背景：这个模型训练时输入是 30 帧 × 63 = 1890 维，但 bundle 里的 meta['feature_dim']
写的是 63（旧的单帧口径），真实维度在 meta['input_dim']。早期推理代码只按 feature_dim
取平均成 63 维，导致每次都 dimension mismatch、永远返回 None，前端也就永远出不了词。
"""
from __future__ import annotations

import numpy as np
import pytest

import sign_sequence as sq


def _synthetic_seq(frames: int, seed: int = 0) -> np.ndarray:
    """造一段 (T, 21, 3) 的假 landmarks：以腕为原点的一只手掌形状 + 轻微抖动。"""
    rng = np.random.default_rng(seed)
    base = np.zeros((21, 3), dtype=np.float32)
    # 腕(0) 在中原；中指 MCP(9) 往上 0.15，形成合理的 scale
    base[9] = [0.0, -0.15, 0.0]
    for i in range(1, 21):
        base[i] = base[i] + rng.normal(0, 0.02, size=3).astype(np.float32)
    seq = np.repeat(base[None, :, :], frames, axis=0)
    seq += rng.normal(0, 0.001, size=seq.shape).astype(np.float32)
    return seq


def _moving_seq(frames: int, seed: int = 0) -> np.ndarray:
    """造一段「有动作」的序列：整只手左右挥动（腕平移 ±0.08），模拟动态手语。"""
    seq = _synthetic_seq(frames, seed)
    t = np.linspace(0, 2 * np.pi, frames)
    seq[:, :, 0] += (0.08 * np.sin(t))[:, None]   # 所有关键点随腕一起平移
    return seq


def test_model_present():
    assert sq.os.path.exists(sq._MODEL_PATH), f"缺少模型文件 {sq._MODEL_PATH}"


def test_meta_input_dim_is_sequence_level():
    """模型必须是多帧输入（input_dim = 30 × 63）。"""
    assert sq._try_load_classifier() is True
    meta = sq._CLASSIFIER_META
    assert int(meta.get("target_frames", 0)) >= 2, f"target_frames 异常: {meta}"
    assert int(meta.get("input_dim", 0)) == int(meta["target_frames"]) * 63


def test_predict_returns_labels_without_dim_mismatch():
    """旧代码在这里必然 None（63 vs 1890），回归保护。"""
    assert sq._try_load_classifier() is True
    r = sq.predict_sequence_with_model(_synthetic_seq(30))
    assert r is not None, "30 帧序列预测返回 None（特征维度又不匹配了）"
    assert r["label"] and r["zh"]
    assert 0.0 <= float(r["confidence"]) <= 1.0
    assert isinstance(r["top3"], list) and len(r["top3"]) == 3


@pytest.mark.parametrize("frames", [8, 15, 30, 45, 90])
def test_predict_accepts_any_length_between_min_and_max(frames):
    """实时链路里序列长度不固定（8~90 帧），都要能重采样到 30 帧推理。"""
    assert sq._try_load_classifier() is True
    r = sq.predict_sequence_with_model(_synthetic_seq(frames, seed=frames))
    assert r is not None, f"{frames} 帧时预测返回 None"


def test_predict_rejects_bad_shape():
    assert sq.predict_sequence_with_model(np.zeros((10, 63), dtype=np.float32)) is None


def test_buffer_consumes_completed_sequence():
    """SignSequenceBuffer：手出现 N 帧 + 超过 END_GAP_MS 消失 → 能取出一段词。"""
    b = sq.SignSequenceBuffer()
    seq = _moving_seq(30)
    t = 0.0
    for i in range(30):
        b.push(seq[i].reshape(-1), True, timestamp_ms=t)
        t += 100
    assert b.get_state()["frames"] == 30
    b.push(np.zeros(63, dtype=np.float32), False, timestamp_ms=t + sq.END_GAP_MS + 100)
    signs = b.consume_new_signs()
    assert len(signs) == 1
    assert signs[0]["frames"] == 30
    assert signs[0]["gesture"] == "unknown" or signs[0]["gesture"]
    # 取走后不再重复返回
    assert b.consume_new_signs() == []


def test_unknown_when_confidence_low(monkeypatch):
    """置信度低于 SIGN_SEQ_MIN_CONF 时应标 unknown，不硬猜。"""
    assert sq._try_load_classifier() is True
    monkeypatch.setenv("SIGN_SEQ_MIN_CONF", "0.999")
    r = sq.predict_sequence_with_model(_synthetic_seq(30))
    assert r is not None
    assert r["label"] == "unknown"
    assert r["zh"] == "🤔 不确定"


def test_landmarks_to_vector_accepts_list_and_dict():
    """detect_hands 返回的 landmarks 是 list[{"x","y","z"}]，老接口是 dict[int]——两者都要能转。"""
    pts = [{"x": i * 0.01, "y": -i * 0.01, "z": 0.0} for i in range(21)]
    v_list = sq.landmarks_to_vector(pts)
    v_dict = sq.landmarks_to_vector({i: p for i, p in enumerate(pts)})
    assert v_list.shape == (63,)
    assert np.allclose(v_list, v_dict)
    # 缺帧/短列表不崩，补 0
    assert sq.landmarks_to_vector([{"x": 0, "y": 0, "z": 0}] * 5).shape == (63,)


def test_push_accepts_ts_ms_alias():
    """/api/sign/detect 传的是 ts_ms=，不能报 unexpected keyword。"""
    b = sq.SignSequenceBuffer()
    b.push(np.zeros(63, dtype=np.float32), True, ts_ms=1000.0)
    assert b.get_state()["frames"] == 1


def test_sentence_accumulates_and_skips_unknown():
    """一段手势结束后应拼进句子；unknown 不污染句子。"""
    b = sq.SignSequenceBuffer()
    seq = _moving_seq(30)
    t = 0.0
    for _ in range(2):
        for i in range(30):
            b.push(seq[i].reshape(-1), True, timestamp_ms=t)
            t += 100
        b.push(np.zeros(63, dtype=np.float32), False, timestamp_ms=t + sq.END_GAP_MS + 50)
        t += 1000
        b.consume_new_signs()
    state = b.get_state()
    assert state["completed_count"] == 2
    assert state["sentence"], "句子没拼起来"
    assert "不确定" not in state["sentence"]


# ── 静态手势多数表决兜底（模型没把握时，👍/✌️/🤟 不再被丢掉）──────────

def _push_gesture_seq(b, label, zh, conf=0.8, frames=12, t0=0.0, moving=False):
    """推一段带静态手势标注的帧，再用空帧收尾触发结算。返回收尾后的时间。"""
    seq = _moving_seq(frames) if moving else _synthetic_seq(frames)
    g = {"label": label, "zh": zh, "confidence": conf, "method": "mediapipe_gesture_recognizer"}
    t = t0
    for i in range(frames):
        b.push(seq[i].reshape(-1), g, timestamp_ms=t)
        t += 100
    b.push(np.zeros(63, dtype=np.float32), False, timestamp_ms=t + sq.END_GAP_MS + 50)
    return t + 1000


def test_static_gesture_vote_fallback(monkeypatch):
    """动态模型判 unknown 时，整段稳定的 👍 应兜底成词进句子。"""
    monkeypatch.setattr(sq, "predict_sequence_with_model",
                        lambda arr: {"label": "unknown", "zh": "🤔 不确定",
                                     "confidence": 0.3, "gap": 0.05, "top3": [], "source": "sklearn_mlp"})
    b = sq.SignSequenceBuffer()
    _push_gesture_seq(b, "Thumb_Up", "👍 点赞", conf=0.8)
    signs = b.consume_new_signs()
    assert len(signs) == 1
    assert signs[0]["source"] == "gesture_vote"
    assert signs[0]["gesture"] == "Thumb_Up"
    assert signs[0]["zh"] == "好的"          # _SENTENCE_WORD 映射
    assert "好的" in b.get_state()["sentence"]


def test_vote_needs_majority(monkeypatch):
    """两种手势各一半（无多数）→ 不硬猜，句子不拼词。"""
    monkeypatch.setattr(sq, "predict_sequence_with_model",
                        lambda arr: {"label": "unknown", "zh": "🤔 不确定",
                                     "confidence": 0.3, "gap": 0.05, "top3": [], "source": "sklearn_mlp"})
    b = sq.SignSequenceBuffer()
    seq = _synthetic_seq(12)
    t = 0.0
    for i in range(12):
        label = "Thumb_Up" if i % 2 == 0 else "Victory"
        g = {"label": label, "zh": "x", "confidence": 0.8}
        b.push(seq[i].reshape(-1), g, timestamp_ms=t)
        t += 100
    b.push(np.zeros(63, dtype=np.float32), False, timestamp_ms=t + sq.END_GAP_MS + 50)
    signs = b.consume_new_signs()
    assert signs[0]["source"] != "gesture_vote"
    assert b.get_state()["sentence"] == ""


def test_dynamic_model_wins_over_vote(monkeypatch):
    """有动作的序列：动态模型有把握时优先用它，不被静态手势表决覆盖。"""
    monkeypatch.setattr(sq, "predict_sequence_with_model",
                        lambda arr: {"label": "你好", "zh": "你好",
                                     "confidence": 0.9, "gap": 0.5, "top3": [], "source": "sklearn_mlp"})
    b = sq.SignSequenceBuffer()
    _push_gesture_seq(b, "Thumb_Up", "👍 点赞", conf=0.8, moving=True)
    signs = b.consume_new_signs()
    assert signs[0]["zh"] == "你好"
    assert signs[0]["source"] == "sklearn_mlp"
    assert signs[0]["static_hold"] is False
    assert "你好" in b.get_state()["sentence"]


def test_static_hold_skips_dynamic_model(monkeypatch):
    """静态保持（手没动）→ 不调动态词模型，直接用稳定的静态手势。

    回归背景：5 词模型对静止手型会硬猜（随机输入 50% 判"谢谢"），
    用户比 👍 却被说成"谢谢"。运动量闸门把静态序列拦下来走表决。
    """
    called = {"n": 0}

    def spy(arr):
        called["n"] += 1
        return {"label": "谢谢", "zh": "谢谢", "confidence": 0.72,
                "gap": 0.3, "top3": [], "source": "sklearn_mlp"}

    monkeypatch.setattr(sq, "predict_sequence_with_model", spy)
    b = sq.SignSequenceBuffer()
    _push_gesture_seq(b, "Thumb_Up", "👍 点赞", conf=0.73, moving=False)
    signs = b.consume_new_signs()
    assert called["n"] == 0, "静态序列不该调动态词模型"
    assert signs[0]["static_hold"] is True
    assert signs[0]["source"] == "gesture_vote"
    assert signs[0]["zh"] == "好的"
    assert "谢谢" not in b.get_state()["sentence"]


def test_motion_metric_separates_static_and_moving():
    static = _synthetic_seq(30)
    moving = _moving_seq(30)
    assert sq._sequence_motion(static) < sq.STATIC_MOTION_THRESH
    assert sq._sequence_motion(moving) > sq.STATIC_MOTION_THRESH


def test_live_current_sign_while_active():
    """手还在画面里（未结算）时，current_sign 应即时显示多数手势。"""
    b = sq.SignSequenceBuffer()
    seq = _synthetic_seq(8)
    g = {"label": "Victory", "zh": "✌️ 剪刀", "confidence": 0.7}
    for i in range(6):
        b.push(seq[i].reshape(-1), g, timestamp_ms=i * 100.0)
    st = b.get_state()
    assert st["active"] is True
    assert st["current_sign"] == "耶"        # _SENTENCE_WORD[Victory]


def test_sentence_words_separated_by_space(monkeypatch):
    """两段不同手势拼句时词间留空格，更好读。"""
    monkeypatch.setattr(sq, "predict_sequence_with_model",
                        lambda arr: {"label": "unknown", "zh": "🤔 不确定",
                                     "confidence": 0.3, "gap": 0.05, "top3": [], "source": "sklearn_mlp"})
    b = sq.SignSequenceBuffer()
    t = _push_gesture_seq(b, "Thumb_Up", "👍 点赞", conf=0.8, t0=0.0)
    b.consume_new_signs()
    _push_gesture_seq(b, "ILoveYou", "🤟 爱你", conf=0.8, t0=t)
    b.consume_new_signs()
    assert b.get_state()["sentence"] == "好的 我爱你"
