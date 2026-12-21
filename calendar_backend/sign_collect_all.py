"""批量采集脚本 — 10 个任何人都能做的通用手型手势。

用法：
    python sign_collect_all.py [--count 15] [--pause 8]

10 个手势（全是你平时就会的）：
    数字 1~5：张开几根手指就是几
    👍 点赞：大拇指朝上
    ✌️ 剪刀：食指+中指 V 字
    ✋ OK：大拇指食指捏个圈，其他三指伸
    🖐️ 张开：五指全伸
    👊 握拳：全握

⚠️ 不需要中国手语！不需要会任何手语！
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import subprocess

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sign_collect import SignCollector, DATASET_DIR  # noqa: E402
from sign_hands import _probe  # noqa: E402


# ════════════════════════════════════════════════════════════
#  10 个最最最普通的手势 — 不需要任何手语知识
# ════════════════════════════════════════════════════════════
# 格式: (label, zh提示, 怎么做的详细说明)
# ════════════════════════════════════════════════════════════
SIGNS = [
    # ── 数字：简单数手指 ──
    ("num_1",   "1️⃣ 数字 1",  "只有食指伸出来，其他手指握拳"),
    ("num_2",   "2️⃣ 数字 2",  "食指 + 中指伸出来 V 字"),
    ("num_3",   "3️⃣ 数字 3",  "食指 + 中指 + 无名指 三根伸出来"),
    ("num_4",   "4️⃣ 数字 4",  "除了拇指，其他四根手指全伸出来"),
    ("num_5",   "5️⃣ 数字 5",  "五指全伸开（手掌张开）"),

    # ── 常用表情手势 ──
    ("thumbs_up", "👍 点赞",    "大拇指朝上面单独伸着，其他四指握拳"),
    ("peace",     "✌️ 剪刀",    "食指 + 中指 V 字，其他三指握拳"),
    ("ok",        "👌 OK",      "大拇指和食指捏成一个圈，其他三指伸直"),
    ("open_palm", "🖐️ 张开",    "手掌正对摄像头，五指全部伸开"),
    ("fist",      "👊 握拳",    "全握拳，大拇指压在其他四指上"),
]


def show_legend() -> None:
    """先弹一个图例窗口让你看看 10 个手势长啥样。"""
    legend = np.ones((700, 900, 3), dtype=np.uint8) * 240  # 浅灰底

    title = "10 个要做的手势 — 照着做就行，不会就跳过 (按任意键继续)"
    cv2.putText(legend, title, (20, 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (50, 50, 50), 2)

    # ASCII art 风格的示意图 + 文字说明
    rows = [
        ("num_1",   "1   |",           "食指伸，其他握拳"),
        ("num_2",   "2   V",           "食指+中指 V 字"),
        ("num_3",   "3   |||",         "三根手指伸"),
        ("num_4",   "4   ||||",        "四根手指伸（拇指收）"),
        ("num_5",   "5   |||||",       "五指全伸"),
        ("thumb",   "👍",              "大拇指朝上单独伸"),
        ("peace",   "✌️",              "剪刀手 V 字"),
        ("ok",      "👌",              "拇指食指捏圈，其他三指伸"),
        ("open",    "🖐️",              "手掌正对镜头全张开"),
        ("fist",    "👊",              "全握拳"),
    ]

    y = 80
    for label, icon, desc in rows:
        cv2.putText(legend, f"{label:12s}  {icon:4s}  {desc}", (30, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (30, 30, 30), 2)
        y += 55

    cv2.imshow("10 Hand Gestures to Collect", legend)
    print("\n📖 图例窗口已弹出 — 看看你要做的 10 个手势")
    print("   按任意键关闭图例，然后按回车开始录制...")
    cv2.waitKey(0)
    cv2.destroyAllWindows()


def countdown(seconds: int, zh: str, desc: str, idx: int, total: int) -> None:
    print()
    print("╔══════════════════════════════════════════════════════════╗")
    print("║                                                          ║")
    print(f"║   [{idx}/{total}] 请做:  {zh}")
    print(f"║   💡 怎么做: {desc}")
    print("║                                                          ║")
    print("║   👇 对着摄像头摆好姿势，保持 1-2 秒，然后放手           ║")
    print("╚══════════════════════════════════════════════════════════╝")
    for i in range(seconds, 0, -1):
        print(f"  {i}...  ", end="", flush=True)
        time.sleep(1)
    print("开始！ ✅")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=12, help="每个手势录几段（默认 12 段）")
    parser.add_argument("--pause", type=int, default=5, help="两个手势之间的准备时间（秒）")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--skip-train", action="store_true")
    parser.add_argument("--no-legend", action="store_true", help="跳过图例窗口")
    args = parser.parse_args()

    total = len(SIGNS)
    print(f"\n{'='*60}")
    print(f"🎬 批量手语采集器 — {total} 个最最简单的手势")
    print(f"   每个录 {args.count} 段，数据输出: {DATASET_DIR}")
    print(f"{'='*60}")

    print("\n🔧 初始化 MediaPipe...")
    _probe()

    # 图例
    if not args.no_legend:
        input("\n按回车看图例...")
        show_legend()

    input("\n准备好了吗？按回车开始录制！")

    collected_total = 0

    for idx, (label, zh, desc) in enumerate(SIGNS, start=1):
        if args.skip_existing:
            import json
            meta_path = os.path.join(DATASET_DIR, "metadata.jsonl")
            if os.path.exists(meta_path):
                with open(meta_path, encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            try:
                                if json.loads(line)["label"] == label:
                                    print(f"\n⏭️  跳过 {label}（已有数据）")
                                    break
                            except Exception:
                                pass

        countdown(args.pause, zh, desc, idx, total)
        collector = SignCollector(label=label, zh=zh, count=args.count)
        collector.run()
        collected_total += len(collector.collected)

    print()
    print("=" * 60)
    print(f"✅ 录完了！总共新录 {collected_total} 段")
    print(f"   数据在: {DATASET_DIR}")

    if args.skip_train:
        return

    print("\n🧠 现在开始训练 sklearn 分类器...")
    try:
        from sign_train import load_dataset, train, MODEL_OUT
        X, y, labels = load_dataset()
        train(X, y, labels)
        print(f"\n✅ 模型已保存！{MODEL_OUT}")
        print("   下次声行启动自动加载！")
    except SystemExit:
        print("⚠️  没有数据，跳过训练")
    except Exception as e:
        print(f"❌ 训练失败: {e}")


if __name__ == "__main__":
    main()
