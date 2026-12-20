"""合并验证：torch CUDA + llamafactory 导入 + bitsandbytes 导入。ASCII 输出。"""
import os, sys
os.environ["PYTHONUTF8"] = "1"
ok = True

# 1. torch + cuda
try:
    import torch
    print("[OK] torch", torch.__version__, "| cuda build:", torch.version.cuda,
          "| available:", torch.cuda.is_available())
    if not torch.cuda.is_available():
        print("[ERROR] CUDA not available"); ok = False
    else:
        print("[INFO] device:", torch.cuda.get_device_name(0),
              "cap:", torch.cuda.get_device_capability(0))
        x = torch.randn(512, 512, device="cuda", dtype=torch.bfloat16)
        print("[OK] gpu bf16 matmul sum =", round((x @ x).sum().item(), 1))
except Exception as e:
    print("[ERROR] torch check failed:", repr(e)); ok = False

# 2. llamafactory import
try:
    import llamafactory
    print("[OK] import llamafactory", getattr(llamafactory, "__version__", "?"))
except Exception as e:
    print("[ERROR] import llamafactory failed:", repr(e)); ok = False

# 3. bitsandbytes import + 4-bit availability (soft check, Windows 可
try:
    import bitsandbytes as bnb
    print("[OK] import bitsandbytes", bnb.__version__)
except Exception as e:
    print("[WARN] import bitsandbytes failed:", repr(e), "(will need fallback)")

print("[RESULT]", "ALL GREEN" if ok else "HAS FAILURES")
sys.exit(0 if ok else 1)
