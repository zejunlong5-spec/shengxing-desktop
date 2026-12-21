"""手语分类器训练 — 基于采集的 landmarks 序列，sklearn MLP 分类。

流程：
    1. 读 models/sign_dataset/*.npy（每个 shape (T, 63)）
    2. 把变长序列 pad/truncate 到统一长度（比如 30 帧）
    3. 展平成固定长度特征向量 → sklearn MLPClassifier 训练
    4. joblib.dump() → models/sign_classifier.joblib

推理时：
    from sklearn.externals import joblib
    clf = joblib.load("sign_classifier.joblib")
    # 新序列 pad/truncate → flatten → clf.predict([feat])[0]
    # clf.predict_proba([feat]) → 置信度
"""
from __future__ import annotations

import os
import sys
import json
import glob
import argparse
from pathlib import Path
from typing import List, Tuple, Dict, Any

import numpy as np
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, accuracy_score
import joblib


# ── 配置 ──────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATASET_DIR = os.path.join(BASE_DIR, "models", "sign_dataset")
MODEL_OUT = os.path.join(BASE_DIR, "models", "sign_classifier.joblib")

TARGET_FRAMES = 30        # pad/truncate 到多少帧（= 1 秒 @30fps）
FEATURE_DIM = 63          # 21 landmarks × 3(x,y,z)
INPUT_DIM = TARGET_FRAMES * FEATURE_DIM  # 1890 维
PAD_VALUE = 0.0           # padding 填充值


# ── 数据加载 ──────────────────────────────────────────────────
def load_dataset() -> Tuple[np.ndarray, np.ndarray, List[str]]:
    """加载所有 .npy 文件 → (X, y, label_names)。

    X shape: (N, INPUT_DIM) — 每个样本是展平的固定长度向量
    y:       (N,) — 整数 label
    label_names:  label_id → label_string 的映射
    """
    files = sorted(glob.glob(os.path.join(DATASET_DIR, "*.npy")))
    if not files:
        print(f"❌ {DATASET_DIR} 里没有 .npy 数据！先跑 sign_collect.py 采集吧。")
        sys.exit(1)

    # 去重 label 建立映射
    all_labels = []
    for fp in files:
        meta = json.loads(fp.replace(".npy", ".meta.json")) if os.path.exists(fp.replace(".npy", ".meta.json")) else {}
        lbl = meta.get("label", "unknown")
        all_labels.append(lbl)

    unique_labels = sorted(set(all_labels))
    label_to_id = {l: i for i, l in enumerate(unique_labels)}
    print(f"📦 发现 {len(files)} 个样本，{len(unique_labels)} 个 label：")
    for l in unique_labels:
        cnt = all_labels.count(l)
        print(f"  {l:20s} × {cnt}")

    # pad/truncate + flatten
    X_list, y_list = [], []
    for fp in files:
        seq = np.load(fp)  # (T, 63)
        if seq.ndim != 2 or seq.shape[1] != FEATURE_DIM:
            print(f"  ⚠️ 跳过 {os.path.basename(fp)}: shape={seq.shape}")
            continue

        T = seq.shape[0]
        if T >= TARGET_FRAMES:
            # 截断中间部分（避免全取开头或结尾）
            start = (T - TARGET_FRAMES) // 2
            seq_fixed = seq[start:start + TARGET_FRAMES]
        else:
            # 末尾 padding
            pad = np.full((TARGET_FRAMES - T, FEATURE_DIM), PAD_VALUE, dtype=np.float32)
            seq_fixed = np.vstack([seq, pad])

        feat = seq_fixed.flatten()   # (1890,)
        X_list.append(feat)

        # 从文件名或 metadata 找 label
        lbl = os.path.basename(fp).split("_")[0]
        y_list.append(label_to_id.get(lbl, 0))

    X = np.array(X_list, dtype=np.float32)
    y = np.array(y_list, dtype=np.int64)
    print(f"\n✅ X={X.shape}  y={y.shape}")
    return X, y, unique_labels


# ── 训练 ──────────────────────────────────────────────────────
def train(X: np.ndarray, y: np.ndarray, label_names: List[str],
          hidden_layers: Tuple[int, ...] = (128, 64),
          max_iter: int = 500,
          test_size: float = 0.2) -> Dict[str, Any]:
    """训练 sklearn MLP。"""

    # 切分
    if len(set(y)) < 2:
        print(f"⚠️ 只有 1 个 label，没法切分训练/测试。全部用于训练。")
        X_train, y_train = X, y
        X_test, y_test = X, y
    else:
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=test_size, random_state=42, stratify=y,
        )

    print(f"\n🎓 训练集 {len(X_train)} / 测试集 {len(X_test)}")
    print(f"   MLP hidden={hidden_layers} max_iter={max_iter}")

    # Pipeline: StandardScaler → MLP
    clf = Pipeline([
        ("scaler", StandardScaler()),
        ("mlp", MLPClassifier(
            hidden_layer_sizes=hidden_layers,
            activation="relu",
            solver="adam",
            alpha=0.0001,
            batch_size=32,
            max_iter=max_iter,
            early_stopping=True,
            random_state=42,
            verbose=False,
        )),
    ])

    clf.fit(X_train, y_train)

    # 评估
    y_pred = clf.predict(X_test)
    acc = accuracy_score(y_test, y_pred)
    print(f"\n📊 准确率: {acc:.3f}")
    if len(label_names) > 2:
        print(classification_report(y_test, y_pred, target_names=label_names, zero_division=0))

    # 保存
    meta = {
        "label_names": label_names,
        "target_frames": TARGET_FRAMES,
        "feature_dim": FEATURE_DIM,
        "input_dim": INPUT_DIM,
        "accuracy": float(acc),
        "hidden_layers": hidden_layers,
        "num_samples": len(X),
    }

    payload = {"model": clf, "meta": meta}
    joblib.dump(payload, MODEL_OUT)
    print(f"\n💾 模型保存: {MODEL_OUT}  ({os.path.getsize(MODEL_OUT)/1024:.0f} KB)")
    print(f"   labels: {label_names}")

    return payload


# ── 加载 + 推理工具 ───────────────────────────────────────────
_classifier_cache: Dict[str, Any] = {}


def load_classifier() -> Dict[str, Any]:
    """加载 joblib 模型（带缓存）。"""
    if "model" not in _classifier_cache:
        if not os.path.exists(MODEL_OUT):
            return {"model": None, "meta": None}
        _classifier_cache["model"] = joblib.load(MODEL_OUT)
    return _classifier_cache["model"]


def preprocess_sequence(seq: np.ndarray) -> np.ndarray:
    """把变长 landmarks 序列 (T, 63) → 固定长度特征向量 (1890,)。"""
    if seq.ndim != 2:
        seq = seq.reshape(-1, FEATURE_DIM)
    T = seq.shape[0]
    if T >= TARGET_FRAMES:
        start = (T - TARGET_FRAMES) // 2
        seq = seq[start:start + TARGET_FRAMES]
    else:
        pad = np.full((TARGET_FRAMES - T, FEATURE_DIM), PAD_VALUE, dtype=np.float32)
        seq = np.vstack([seq, pad])
    return seq.flatten()


def predict(landmarks_sequence: np.ndarray) -> Dict[str, Any]:
    """推理：输入 (T, 21, 3) 或 (T, 63) → 输出 {label, zh, confidence}。"""
    payload = load_classifier()
    clf = payload.get("model")
    meta = payload.get("meta")
    if clf is None:
        return {"error": "模型不存在，请先跑 train"}

    # landmarks_sequence 可能是 list of (21,3) dict 或直接 array
    arr = np.asarray(landmarks_sequence, dtype=np.float32)
    if arr.ndim == 3:
        # (T, 21, 3) → (T, 63)
        arr = arr.reshape(arr.shape[0], -1)

    feat = preprocess_sequence(arr)
    feat = feat.reshape(1, -1)

    label_id = int(clf.predict(feat)[0])
    proba = clf.predict_proba(feat)[0]
    confidence = float(proba[label_id])
    label_name = meta["label_names"][label_id]

    return {
        "label": label_name,
        "label_id": label_id,
        "confidence": confidence,
        "top3": sorted(
            [(meta["label_names"][i], float(p)) for i, p in enumerate(proba)],
            key=lambda x: -x[1],
        )[:3],
    }


# ── 主入口 ────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="手语分类器训练")
    parser.add_argument("--hidden", type=str, default="128,64", help="隐藏层大小，逗号分隔")
    parser.add_argument("--max-iter", type=int, default=500)
    parser.add_argument("--list", action="store_true", help="列出已有数据")
    args = parser.parse_args()

    if args.list:
        print(f"📊 模型: {MODEL_OUT}")
        if os.path.exists(MODEL_OUT):
            p = load_classifier()
            print(f"  labels: {p['meta']['label_names']}")
            print(f"  acc: {p['meta']['accuracy']:.3f}")
            print(f"  samples: {p['meta']['num_samples']}")
        else:
            print("  (不存在)")
        sys.exit(0)

    hidden = tuple(int(x) for x in args.hidden.split(","))
    X, y, labels = load_dataset()
    payload = train(X, y, labels, hidden_layers=hidden, max_iter=args.max_iter)
