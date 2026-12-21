"""优化训练 — 多数据源 + 数据增强 + 多模型集成。

数据源:
  1. kirolosayman/hand-gestures       — 10 类远程控制手势 (4000 条)
  2. gabiru420/brazilian-sign-language-alphabet-landmarks — 20 类 Libras (20000 条)

优化手段:
  ✅ MediaPipe 归一化 (以 wrist=lm0 为原点 + 手尺寸归一) — 比 StandardScaler 好
  ✅ 数据增强: 高斯噪声 + 随机旋转 ±15° + 随机缩放 ±10%
  ✅ 多模型: MLP + RandomForest → soft vote 集成
  ✅ top-2 置信度差值阈值 (差值 < 0.15 → 判 unknown)
  ✅ 训练/验证 8:2 split, 分层采样

用法:
    python sign_auto_train.py
    python sign_auto_train.py --no-augment      # 不做数据增强
    python sign_auto_train.py --epochs 1000    # 更久训练
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import subprocess
from pathlib import Path

import numpy as np

PRODUCTION_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
DATASET_DIR = PRODUCTION_DIR / "models" / "sign_dataset"
MODEL_OUT = PRODUCTION_DIR / "models" / "sign_classifier.joblib"


# ── 数据源配置 ─────────────────────────────────────────────────
SOURCES = [
    {
        "name": "hand-gestures",
        "kaggle": "kirolosayman/hand-gestures",
        "parser": "interleaved",       # x_0,y_1,x_2,y_3,... 交错
        "target_col": "target",
        "target_to_label": {
            "0": ("open_palm",   "🖐️ 张开手掌"),
            "1": ("fist",        "👊 握拳"),
            "2": ("point_up",    "☝️ 向上指"),
            "3": ("thumbs_up",   "👍 点赞"),
            "4": ("thumbs_down", "👎 不好"),
            "5": ("peace",       "✌️ 剪刀手"),
            "6": ("ok",          "👌 OK"),
            "7": ("point_right", "👉 向右指"),
            "8": ("point_left",  "👈 向左指"),
            "9": ("stop",        "✋ 停止"),
        },
        "max_per_class": 800,
    },
    {
        "name": "libras",
        "kaggle": "gabiru420/brazilian-sign-language-alphabet-landmarks",
        "parser": "xyz_columns",       # x0,y0,z0, x1,y1,z1 ... 独立列
        "target_col": "letra",         # 葡萄牙语 "letter"
        "max_per_class": 500,
        "label_prefix": "libras_",
    },
]


# ════════════════════════════════════════════════════════════
#  下载
# ════════════════════════════════════════════════════════════
def download_kaggle(kaggle_id: str) -> Path:
    try:
        import kagglehub
    except ImportError:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "kagglehub",
             "--break-system-packages", "-q"],
        )
        import kagglehub
    print(f"📥 下载 Kaggle: {kaggle_id} ...")
    local = kagglehub.dataset_download(kaggle_id)
    print(f"   ✅ → {local}")
    return Path(local)


# ════════════════════════════════════════════════════════════
#  MediaPipe 原生归一化 (以 wrist 为原点 + 手尺寸归一)
# ════════════════════════════════════════════════════════════
# 比 StandardScaler 好 — 因为 landmarks 坐标本身有几何意义
def normalize_by_wrist(landmarks_21x3: np.ndarray) -> np.ndarray:
    """以 wrist(lm0) 为原点, 用 wrist→middle_mcp 距离归一化。"""
    normalized = landmarks_21x3.copy()
    wrist = normalized[0]                           # lm0 wrist
    middle_mcp = normalized[9]                      # lm9 middle finger MCP
    scale = np.linalg.norm(middle_mcp - wrist) + 1e-8
    normalized = (normalized - wrist) / scale
    return normalized


# ════════════════════════════════════════════════════════════
#  数据增强
# ════════════════════════════════════════════════════════════
def augment(landmarks_21x3: np.ndarray, noise_std: float = 0.02,
            rotate_deg: float = 15.0, scale_range: float = 0.1) -> np.ndarray:
    """随机增强: 高斯噪声 + 旋转 + 缩放。"""
    aug = landmarks_21x3.copy()

    # 1. 高斯噪声
    aug += np.random.normal(0, noise_std, aug.shape)

    # 2. 2D 随机旋转 (绕 z 轴)
    angle = np.random.uniform(-rotate_deg, rotate_deg) * np.pi / 180.0
    cos_a, sin_a = np.cos(angle), np.sin(angle)
    rot = np.array([[cos_a, -sin_a], [sin_a, cos_a]])
    aug[:, :2] = aug[:, :2] @ rot.T

    # 3. 随机缩放
    scale = np.random.uniform(1 - scale_range, 1 + scale_range)
    aug[:, :2] *= scale

    # 4. 随机平移
    shift = np.random.uniform(-0.03, 0.03, (1, 3))
    aug += shift

    return aug


# ════════════════════════════════════════════════════════════
#  CSV 解析
# ════════════════════════════════════════════════════════════
def parse_interleaved(row: dict) -> np.ndarray:
    """交错格式: x_0, y_1, x_2, y_3, ... → (21, 3)。"""
    arr = np.zeros((21, 3), dtype=np.float32)
    for i in range(21):
        arr[i, 0] = float(row.get(f"x_{i * 2}", 0) or 0)
        arr[i, 1] = float(row.get(f"y_{i * 2 + 1}", 0) or 0)
    return arr


def parse_columns(row: dict, colnames: list[str]) -> np.ndarray:
    """独立列: x0, y0, z0, x1, y1, z1 ... 或 lm_x, lm_y, lm_z。"""
    arr = np.zeros((21, 3), dtype=np.float32)
    for i in range(21):
        # 尝试多种命名
        for prefix in ["", "lm_"]:
            for dim, col_suffix in enumerate(["x", "y", "z"]):
                c1 = f"{prefix}{col_suffix}{i}"
                c2 = f"{prefix}{col_suffix}_{i}"
                if c1 in colnames:
                    try:
                        arr[i, dim] = float(row[c1] or 0)
                    except (ValueError, KeyError):
                        pass
                elif c2 in colnames:
                    try:
                        arr[i, dim] = float(row[c2] or 0)
                    except (ValueError, KeyError):
                        pass
    return arr


def parse_rows(csv_reader, colnames: list[str], source_config: dict,
               label_to_zh: dict, label_to_sign: dict, existing_labels: set,
               do_augment: bool, augment_per_sample: int):
    """通用行解析器，对 source 里的每一行取 landmarks + label，做归一化 + 增强。"""
    all_X, all_y = [], []
    parser_mode = source_config["parser"]
    target_col = source_config["target_col"]
    max_per_class = source_config["max_per_class"]
    label_prefix = source_config.get("label_prefix", "")
    label_counts: dict[str, int] = {}
    local_zh: dict[str, str] = {}  # 本 source 内第一次遇到时记下 zh

    # 确定用哪个 parser
    if parser_mode == "interleaved":
        do_parse = lambda row: parse_interleaved(row)
    else:  # xyz_columns
        do_parse = lambda row: parse_columns(row, colnames)

    # 获取映射函数
    target_map = source_config.get("target_to_label", {})

    for row in csv_reader:
        target = row.get(target_col, "").strip()
        if not target:
            continue

        # 生成 label + zh
        if target_map and target in target_map:
            sign_name, zh = target_map[target]
            label = sign_name
        else:
            label = f"{label_prefix}{target}"
            zh = f"字母 {target}"

        # 跨 source 冲突或超出本 source max
        if label in existing_labels:
            continue
        if label_counts.get(label, 0) >= max_per_class:
            continue

        arr = do_parse(row)
        if arr.sum() == 0:
            continue

        arr_n = normalize_by_wrist(arr)
        all_X.append(arr_n)
        all_y.append(label)
        label_counts[label] = label_counts.get(label, 0) + 1
        if label not in local_zh:
            local_zh[label] = zh

        if do_augment:
            for _ in range(augment_per_sample):
                all_X.append(augment(arr_n))
                all_y.append(label)

    # 本 source 结束后, 注册到全局
    for lbl, zh in local_zh.items():
        label_to_zh[lbl] = zh
        label_to_sign[lbl] = lbl
        existing_labels.add(lbl)

    # 打印统计
    for lbl, cnt in sorted(label_counts.items()):
        aug_cnt = cnt * (augment_per_sample + 1) if do_augment else cnt
        print(f"      {lbl:20s} {cnt:4d} → 增强后 {aug_cnt:4d}")

    return all_X, all_y


# ════════════════════════════════════════════════════════════
#  合并所有数据源 → (X, y, label_to_zh)
# ════════════════════════════════════════════════════════════
def load_all_data(do_augment: bool = True, augment_per_sample: int = 4):
    all_X, all_y = [], []
    label_to_zh: dict[str, str] = {}
    label_to_sign: dict[str, str] = {}
    existing_labels: set[str] = set()

    for src in SOURCES:
        print(f"\n{'─'*60}")
        print(f"📦 {src['name']} ({src['kaggle']})")
        print(f"{'─'*60}")
        try:
            local = download_kaggle(src["kaggle"])
        except Exception as e:
            print(f"   ❌ 下载失败: {e}")
            continue

        csv_files = sorted(Path(local).rglob("*.csv"))
        print(f"   🔍 {len(csv_files)} 个 CSV")

        for csv_path in csv_files:
            try:
                with open(csv_path, encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    colnames = reader.fieldnames or []
                    xs, ys = parse_rows(
                        reader, colnames, src,
                        label_to_zh, label_to_sign, existing_labels,
                        do_augment, augment_per_sample,
                    )
                    all_X.extend(xs)
                    all_y.extend(ys)
            except Exception as e:
                print(f"   ⚠️  {csv_path.name}: {e}")

    print(f"\n📦 合并数据: {len(all_X)} 条, {len(set(all_y))} 类")
    X = np.stack([x.reshape(-1) for x in all_X])   # (N, 63)
    y = np.array(all_y)
    labels = sorted(set(all_y))
    return X, y, labels, label_to_zh


# ════════════════════════════════════════════════════════════
#  多模型集成训练
# ════════════════════════════════════════════════════════════
def train_ensemble(X: np.ndarray, y: np.ndarray, labels: list[str],
                   label_to_zh: dict, max_iter: int = 1000) -> None:
    from sklearn.neural_network import MLPClassifier
    from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
    from sklearn.model_selection import train_test_split
    from sklearn.metrics import accuracy_score
    import joblib

    print(f"\n{'='*60}")
    print(f"🧠 多模型集成训练")
    print(f"{'='*60}")

    # 划分
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y,
    )
    print(f"   train={len(X_train)}, test={len(X_test)}, classes={len(labels)}")

    models = {}

    # 1. MLP (更深)
    print(f"\n   [1/3] MLPClassifier hidden=(256,128,64) max_iter={max_iter} ...")
    mlp = MLPClassifier(
        hidden_layer_sizes=(256, 128, 64),
        activation="relu", solver="adam",
        alpha=0.0001, batch_size=128,
        max_iter=max_iter, random_state=42,
        early_stopping=True, validation_fraction=0.1,
    )
    mlp.fit(X_train, y_train)
    mlp_acc = accuracy_score(y_test, mlp.predict(X_test))
    print(f"      ✅ MLP test_acc={mlp_acc:.4f}")
    models["mlp"] = mlp

    # 2. RandomForest
    print(f"   [2/3] RandomForest(n_estimators=500) ...")
    rf = RandomForestClassifier(
        n_estimators=500, max_depth=30,
        min_samples_split=5, min_samples_leaf=2,
        random_state=42, n_jobs=-1,
    )
    rf.fit(X_train, y_train)
    rf_acc = accuracy_score(y_test, rf.predict(X_test))
    print(f"      ✅ RF test_acc={rf_acc:.4f}")
    models["rf"] = rf

    # 3. GradientBoosting
    print(f"   [3/3] GradientBoosting(n_estimators=200) ...")
    gb = GradientBoostingClassifier(
        n_estimators=200, max_depth=6,
        learning_rate=0.1, subsample=0.8,
        random_state=42,
    )
    gb.fit(X_train, y_train)
    gb_acc = accuracy_score(y_test, gb.predict(X_test))
    print(f"      ✅ GB test_acc={gb_acc:.4f}")
    models["gb"] = gb

    # 集成: soft vote
    print(f"\n   🔗 Soft Vote 集成 ...")
    proba_ensemble = (mlp.predict_proba(X_test) + rf.predict_proba(X_test) + gb.predict_proba(X_test)) / 3.0
    pred_ensemble = mlp.classes_[np.argmax(proba_ensemble, axis=1)]
    ens_acc = accuracy_score(y_test, pred_ensemble)
    print(f"      ✅ 集成 test_acc={ens_acc:.4f}")

    # 置信度阈值分析
    top1 = proba_ensemble.max(axis=1)
    top2 = np.sort(proba_ensemble, axis=1)[:, -2]
    gap = top1 - top2
    uncertain = (gap < 0.15).sum()
    print(f"   📊 置信度: mean_top1={top1.mean():.3f}, mean_gap={gap.mean():.3f}, 不确定={uncertain}/{len(top1)}")

    # 保存 (全部三个模型, predict_sequence_with_model 会做 soft vote)
    zh_map = {lbl: label_to_zh.get(lbl, lbl) for lbl in labels}
    bundle = {
        "models": models,           # {"mlp": ..., "rf": ..., "gb": ...}
        "ensemble": "soft_vote",
        "labels": labels,
        "classes": list(mlp.classes_),
        "meta": {
            "label_names": labels,
            "zh_map": zh_map,
            "target_frames": 1,     # 训练时每段 1 帧 (增强后也是单帧)
            "feature_dim": 63,
            "confidence_gap_threshold": 0.15,
            "use_normalize_by_wrist": True,
        },
    }
    joblib.dump(bundle, str(MODEL_OUT))
    size_mb = MODEL_OUT.stat().st_size / 1024 / 1024
    print(f"\n   💾 模型保存: {MODEL_OUT} ({size_mb:.1f} MB)")
    print(f"\n   📋 类映射:")
    for lbl in labels:
        print(f"      {lbl:20s} → {zh_map[lbl]}")


# ════════════════════════════════════════════════════════════
#  主入口
# ════════════════════════════════════════════════════════════
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--epochs", type=int, default=1000)
    parser.add_argument("--no-augment", action="store_true")
    parser.add_argument("--augment-per-sample", type=int, default=4)
    args = parser.parse_args()

    print(f"\n{'='*60}")
    print(f"🤖 优化训练 — 多数据源 + 增强 + 集成")
    print(f"{'='*60}")

    X, y, labels, zh_map = load_all_data(
        do_augment=not args.no_augment,
        augment_per_sample=args.augment_per_sample,
    )

    if len(X) < 100:
        print("❌ 数据太少")
        return

    train_ensemble(X, y, labels, zh_map, max_iter=args.epochs)


if __name__ == "__main__":
    main()
