#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""声行发包前只读检查（体检 #2 / #10 / #16）。

只扫描文件名与大小，绝不读取文件内容，绝不删除/移动任何文件。
发现敏感文件（真实数据库 / .env / 密钥类）时退出码为 1，禁止整包外发；
只有冗余/体积警告时退出码为 2；干净时为 0。

用法（Windows，任选其一）:
    python tools\\check-release.py D:\\timeplay\\ShengXing
    D:\\timeplay\\ShengXing\\resources\\calendar_backend\\python-runtime\\python.exe ^
        tools\\check-release.py D:\\timeplay\\ShengXing
可选参数:
    --budget-mb 1500   整包体积预算（MB），超过只警告不判敏感
    --top 15           列出最大的 N 个文件
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

# ---- 分类规则（只看路径名，不读内容）-------------------------------------
SENSITIVE_SUFFIXES = (
    ".db", ".db-wal", ".db-shm", ".db-journal",
    ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm",
    ".pem", ".key", ".p12", ".pfx",
)
SENSITIVE_NAMES = {".env", "credentials.json", "id_rsa", "id_ed25519"}
DEV_DIR_NAMES = {"tests", "training", "__pycache__", ".pytest_cache", "test_audio", "captures"}
REDUNDANT_NAMES = {
    "app.asar.bak", "debug.log", "requirements-dev.txt", "pytest.ini",
    "net_test.txt", "backend_run.log", "backend_restart.log", "backend_dev_8001.log",
}
# 按 electron-builder.yml 明确排除、却在手工同步时混进包的模型
EXCLUDED_MODEL_MARKERS = ("faster-whisper-medium",)
# 公开 CA 根证书包：requests/ssl 做 HTTPS 校验的运行时依赖，必须随包。
# 它们不含任何私钥，.pem 的敏感规则只针对私钥/证书私钥对，故单独白名单。
PUBLIC_CA_BUNDLE_NAMES = {"cacert.pem"}
LARGE_FILE_MB = 200


def classify(rel_path: str) -> str | None:
    """返回分类名或 None。rel_path 用 / 分隔。"""
    parts = [p for p in rel_path.split("/") if p]
    name = parts[-1].lower() if parts else ""
    lower = rel_path.lower()

    if name in SENSITIVE_NAMES or name.startswith(".env."):
        return "sensitive"
    if name in PUBLIC_CA_BUNDLE_NAMES:
        return None
    if name.endswith(SENSITIVE_SUFFIXES):
        return "sensitive"
    # calendar.db.bak 这类数据库备份同样含真实数据
    if name.endswith(".bak") and (".db" in name or ".sqlite" in name):
        return "sensitive"
    if any(marker in lower for marker in EXCLUDED_MODEL_MARKERS):
        return "excluded-model"
    if any(p.lower() in DEV_DIR_NAMES for p in parts[:-1]):
        return "dev-only"
    if name in REDUNDANT_NAMES or name.endswith((".pyc", ".pyo", ".log")):
        return "redundant"
    if name.endswith(".zip") and "models/" in lower:
        return "redundant"  # 模型压缩包与已解压模型重复占体积
    return None


def scan(root: str):
    findings: dict[str, list[tuple[str, int]]] = defaultdict(list)
    total = 0
    largest: list[tuple[int, str]] = []
    file_count = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            file_count += 1
            total += size
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            largest.append((size, rel))
            cat = classify(rel)
            if cat:
                findings[cat].append((rel, size))
    largest.sort(reverse=True)
    return findings, total, file_count, largest


def fmt_mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB"


LABELS = {
    "sensitive": "【敏感·禁止外发】真实数据库/.env/密钥类文件",
    "excluded-model": "【应排除模型】builder 配置已排除却混入包内",
    "dev-only": "【开发文件】tests/training/缓存不应进发布包",
    "redundant": "【冗余】日志/备份/开发配置，可清理以减小体积",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="声行发包前只读检查（不删任何文件）")
    ap.add_argument("root", nargs="?", default=r"D:\timeplay\ShengXing",
                    help="要检查的打包目录（默认 D:\\timeplay\\ShengXing）")
    ap.add_argument("--budget-mb", type=float, default=1500,
                    help="整包体积预算 MB（默认 1500，超过仅警告）")
    ap.add_argument("--top", type=int, default=15, help="列出最大的 N 个文件")
    ap.add_argument("--show", type=int, default=20, help="每类最多列出几条")
    args = ap.parse_args(argv)

    if not os.path.isdir(args.root):
        print(f"目录不存在: {args.root}")
        return 3

    findings, total, count, largest = scan(args.root)
    print(f"检查目录: {args.root}")
    print(f"文件数: {count}  总体积: {fmt_mb(total)} ({total / 1024 ** 3:.2f} GB)")
    over_budget = total > args.budget_mb * 1024 * 1024
    if over_budget:
        print(f"【体积警告】超过预算 {args.budget_mb:.0f} MB，"
              f"超出 {fmt_mb(total - int(args.budget_mb * 1024 * 1024))}；"
              "优先考虑只留一个 ASR 模型、medium 改按需下载。")

    for cat in ("sensitive", "excluded-model", "dev-only", "redundant"):
        items = sorted(findings.get(cat, []), key=lambda x: -x[1])
        if not items:
            continue
        subtotal = sum(s for _, s in items)
        print(f"\n{LABELS[cat]}：{len(items)} 个，合计 {fmt_mb(subtotal)}")
        for rel, size in items[: args.show]:
            print(f"  - {rel}  ({fmt_mb(size)})")
        if len(items) > args.show:
            print(f"  … 其余 {len(items) - args.show} 个未逐条列出")

    print(f"\n最大的 {args.top} 个文件:")
    for size, rel in largest[: args.top]:
        flag = "  <-- 超过 200MB，确认是否必须随包" if size > LARGE_FILE_MB * 1024 * 1024 else ""
        print(f"  {fmt_mb(size):>10}  {rel}{flag}")

    if findings.get("sensitive"):
        print("\n结论: FAIL —— 存在敏感文件，整包禁止外发/提交。"
              "请人工确认后删除或移出（本脚本不会替你删），再重跑本检查。")
        return 1
    if findings or over_budget:
        print("\n结论: WARN —— 无敏感文件，但有冗余/体积问题，建议清理后再发。")
        return 2
    print("\n结论: PASS —— 未发现敏感/冗余文件，体积在预算内。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
