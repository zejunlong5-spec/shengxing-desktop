#!/usr/bin/env python3
"""
声行 Python 源码自动同步
对比开发目录 vs 生产目录，只同步不同的 .py 文件，跳过一致的。

用法: python3 auto_sync.py [--dry-run]

开发目录: D:/timeplay/TimePlay/calendar_backend
生产目录: D:/timeplay/ShengXing/resources/calendar_backend
"""
import os, sys, hashlib, shutil, glob, argparse, time

DEV_ROOT = r"D:\timeplay\TimePlay\calendar_backend"
PROD_ROOT = r"D:\timeplay\ShengXing\resources\calendar_backend"

CHECK_DIRS = ["agent", "routes", ""]  # "" 表示根目录

def md5(p):
    h = hashlib.md5()
    try:
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
    except:
        return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="只扫描不同步的文件，不复制")
    args = parser.parse_args()

    print("═" * 50)
    print(f"声行 Python 同步  {'(dry-run)' if args.dry_run else ''}")
    print(f"  源: {DEV_ROOT}")
    print(f"  目标: {PROD_ROOT}")
    print("═" * 50)

    total = copied = skipped = errors = 0
    mismatched_files = []

    for sub in CHECK_DIRS:
        dev_dir = os.path.join(DEV_ROOT, sub)
        prod_dir = os.path.join(PROD_ROOT, sub)
        if not os.path.isdir(dev_dir):
            continue
        if not os.path.isdir(prod_dir):
            os.makedirs(prod_dir, exist_ok=True)

        pattern = os.path.join(dev_dir, "*.py")
        for dev_file in glob.glob(pattern):
            fname = os.path.basename(dev_file)
            prod_file = os.path.join(prod_dir, fname)
            total += 1

            dev_md5 = md5(dev_file)
            prod_md5 = md5(prod_file)

            if not prod_md5:
                # 新文件，生产不存在
                mismatched_files.append((dev_file, prod_file, "新增"))
                print(f"  🆕 {sub}/{fname}  生产不存在")
            elif dev_md5 != prod_md5:
                mismatched_files.append((dev_file, prod_file, "不同步"))
                rel = f"{sub}/{fname}" if sub else fname
                print(f"  ❌ {rel}  dev={dev_md5[:8]} prod={prod_md5[:8]}")
            else:
                skipped += 1

    if not mismatched_files:
        print(f"\n✅ {total} 个文件全部一致，无需同步")
        return

    if args.dry_run:
        print(f"\n📋 dry-run: {len(mismatched_files)} 个文件待同步")
        print("   去掉 --dry-run 即可执行")
        return

    print(f"\n执行同步 ({len(mismatched_files)} 个文件)...")
    for dev_file, prod_file, reason in mismatched_files:
        try:
            shutil.copy2(dev_file, prod_file)
            copied += 1
        except Exception as e:
            errors += 1
            print(f"  ❌ 复制失败: {e}")

    print(f"\n✅ 完成: 复制 {copied}, 跳过 {skipped}, 错误 {errors}")

    # 验证
    print("\n── 验证同步结果 ──")
    ok_bad = 0
    for dev_file, prod_file, _ in mismatched_files:
        if md5(dev_file) == md5(prod_file):
            ok_bad += 1
        else:
            print(f"  ❌ 同步后仍不同步: {prod_file}")
    print(f"  验证: {ok_bad}/{len(mismatched_files)} OK")

    # 提醒重启
    print("\n⚠️  Electron 正在运行，Python 子进程不会热加载。")
    print("   需要生效请执行 Skill「shengxing-rebuild-smoke-test」重启。")

if __name__ == "__main__":
    main()
