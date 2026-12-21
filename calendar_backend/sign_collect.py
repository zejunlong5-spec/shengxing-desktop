"""手语训练数据采集脚本。

用法：
    python sign_collect.py --label peace --zh "✌️ 剪刀" --count 20

    然后对着摄像头做 20 次 peace 手势，每次 1-2 秒。
    脚本会自动检测"手势明显变化"→ 录制开始 → "手势消失"→ 录制结束，
    把期间的 21 landmarks 序列存成 .npy。

输出：
    D:/timeplay/ShengXing/resources/calendar_backend/models/sign_dataset/{label}_{i}.npy

    每个 .npy 是 shape (T, 63) 的 numpy array，T 是实际帧数，63 = 21 landmarks × 3(x,y,z)
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import json
import threading
from pathlib import Path
from typing import List, Dict, Any, Optional

import numpy as np
import cv2

# 导入 sign_hands（确保路径正确）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sign_hands import detect_hands, classify_gesture  # noqa: E402
from sign_sequence import landmarks_to_vector  # noqa: E402


# ── 配置 ──────────────────────────────────────────────────────
DATASET_DIR = os.path.join(os.path.dirname(__file__), "models", "sign_dataset")
CAPTURE_FPS = 30           # 采集帧率
RECORD_START_FRAMES = 3    # 连续 3 帧检测到手 → 开始录制
RECORD_END_FRAMES = 5      # 连续 5 帧没检测到手 → 结束录制
MAX_RECORD_SECONDS = 4.0   # 最长录制 4 秒（避免一直举着）
MIN_RECORD_FRAMES = 8      # 最短 8 帧（0.27 秒），太短丢弃


class SignCollector:
    """录制一个手语 label 的 N 段训练样本。"""

    def __init__(self, label: str, zh: str, count: int) -> None:
        self.label = label
        self.zh = zh
        self.target_count = count
        self.collected: List[str] = []          # 成功录制的文件路径
        self.current_seq: Optional[np.ndarray] = None  # 正在录制的序列 shape (T, 63)
        self.recording = False
        self.frames_with_hand = 0
        self.frames_without_hand = 0
        self.start_time_ms = 0
        self._stop = threading.Event()

    def run(self) -> None:
        Path(DATASET_DIR).mkdir(parents=True, exist_ok=True)

        cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not cap.isOpened():
            print("❌ 无法打开摄像头")
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        print(f"\n🎯 开始采集 label={self.label} ({self.zh}) 目标 {self.target_count} 段")
        print(f"   对着摄像头做 '{self.zh}' 手势 → 保持 1-2 秒 → 放下手")
        print(f"   按 q 退出\n")

        fps_counter = 0
        last_frame_ms = 0

        while not self._stop.is_set():
            ok, frame = cap.read()
            if not ok:
                break

            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frame_bytes = cv2.imencode('.jpg', frame)[1].tobytes()

            # 调 detect_hands
            result = detect_hands(frame_bytes, max_num_hands=1)
            num_hands = result.get("num_hands", 0)

            # 状态机
            self._update_state(num_hands, result)

            # 绘制 UI
            self._draw_ui(frame, num_hands)

            # 显示
            cv2.imshow("Sign Collector — Press Q to Quit", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
            if key == ord(' '):      # 空格手动标记 good
                if self.recording and self.current_seq is not None:
                    self._save_current(tag="manual")

            if len(self.collected) >= self.target_count:
                print(f"\n✅ 采集完成！{len(self.collected)} 段已保存")
                break

        cap.release()
        cv2.destroyAllWindows()

        # 保存标注文件
        meta_path = os.path.join(DATASET_DIR, "metadata.jsonl")
        with open(meta_path, "a", encoding="utf-8") as f:
            for path in self.collected:
                arr = np.load(path)
                f.write(json.dumps({
                    "file": os.path.basename(path),
                    "label": self.label,
                    "zh": self.zh,
                    "frames": arr.shape[0],
                    "feature_dim": arr.shape[1],
                    "timestamp": int(time.time()),
                }) + "\n")

        print(f"\n📁 数据目录: {DATASET_DIR}")
        print(f"📝 元数据: {meta_path}")

    def _update_state(self, num_hands: int, result: Dict[str, Any]) -> None:
        if num_hands > 0:
            self.frames_with_hand += 1
            self.frames_without_hand = 0

            # 取 landmarks → 追加到序列
            lm = result["hands"][0]["landmarks"]
            vec = landmarks_to_vector(lm)  # (21, 3)
            vec_flat = vec.flatten()        # (63,)

            if not self.recording:
                # 等待足够多帧 → 开始
                if self.frames_with_hand >= RECORD_START_FRAMES:
                    self.recording = True
                    self.start_time_ms = int(time.time() * 1000)
                    self.current_seq = vec_flat[np.newaxis, :]
                    print(f"  🔴 开始录制...")
            else:
                # 录制中 → 追加帧
                self.current_seq = np.vstack([self.current_seq, vec_flat])

                # 超时强制截断
                elapsed = (time.time() * 1000 - self.start_time_ms) / 1000
                if elapsed >= MAX_RECORD_SECONDS:
                    self._save_current(tag="timeout")
        else:
            self.frames_without_hand += 1
            self.frames_with_hand = 0

            if self.recording and self.frames_without_hand >= RECORD_END_FRAMES:
                self._save_current(tag="no_hand")

    def _save_current(self, tag: str = "ok") -> None:
        if self.current_seq is None or self.current_seq.shape[0] < MIN_RECORD_FRAMES:
            print(f"  ⏭️ 丢弃 (太短 {self.current_seq.shape[0] if self.current_seq is not None else 0} 帧)")
        else:
            idx = len(self.collected)
            fname = f"{self.label}_{idx:03d}_{tag}.npy"
            fpath = os.path.join(DATASET_DIR, fname)
            np.save(fpath, self.current_seq)
            self.collected.append(fpath)
            print(f"  ✅ 保存: {fname}  ({self.current_seq.shape[0]} frames)  [{len(self.collected)}/{self.target_count}]")

        self.recording = False
        self.current_seq = None
        self.frames_with_hand = 0
        self.frames_without_hand = 0

    def _draw_ui(self, frame: np.ndarray, num_hands: int) -> None:
        h, w = frame.shape[:2]

        # 状态色
        if self.recording:
            color = (0, 0, 255)  # 红 = 录制中
            status = f"RECORDING... ({self.current_seq.shape[0]} frames)"
        elif num_hands > 0:
            color = (0, 200, 0)   # 绿 = 检测到手
            status = f"Hand detected ({self.frames_with_hand}/{RECORD_START_FRAMES})"
        else:
            color = (200, 200, 200)
            status = "No hand"

        # 顶栏
        cv2.putText(frame, f"[{self.label}] {self.zh}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.putText(frame, f"Collected: {len(self.collected)}/{self.target_count}", (10, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        cv2.putText(frame, status, (10, 90),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)

        # 进度条
        bar_w = w - 20
        cv2.rectangle(frame, (10, h - 25), (10 + bar_w, h - 10), (40, 40, 40), -1)
        filled = int(bar_w * len(self.collected) / self.target_count)
        cv2.rectangle(frame, (10, h - 25), (10 + filled, h - 10), (0, 255, 0), -1)
        cv2.putText(frame, "Press Q to quit", (w - 180, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)


# ─────────────────────────────────────────────────────────────
#  主入口
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="手语训练数据采集")
    parser.add_argument("--label", required=True, help="手语 label，比如 'peace'")
    parser.add_argument("--zh", required=True, help="中文含义，比如 '✌️ 剪刀'")
    parser.add_argument("--count", type=int, default=20, help="采集段数（默认 20）")
    parser.add_argument("--list", action="store_true", help="列出已有数据")
    args = parser.parse_args()

    if args.list:
        meta = os.path.join(DATASET_DIR, "metadata.jsonl")
        if not os.path.exists(meta):
            print("还没有任何数据。用 --label xxx --zh xxx --count 20 开始采集吧！")
            sys.exit(0)
        from collections import Counter
        labels = Counter()
        total = 0
        with open(meta, encoding="utf-8") as f:
            for line in f:
                d = json.loads(line)
                labels[d["label"]] += 1
                total += 1
        print(f"📦 已有 {total} 段数据，{len(labels)} 个 label：")
        for lbl, cnt in labels.most_common():
            print(f"  {lbl:20s} × {cnt}")
        sys.exit(0)

    print(f"🔧 初始化 MediaPipe HandLandmarker...")
    from sign_hands import _probe
    _probe()

    collector = SignCollector(args.label, args.zh, args.count)
    collector.run()
