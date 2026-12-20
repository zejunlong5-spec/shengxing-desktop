"""验证最小训练前提：torch 可导入 + CUDA 可用 + GPU 基础算子跑通。ASCII 输出。"""
import os, sys
os.environ["PYTHONUTF8"] = "1"
try:
    import torch
    print("[OK] import torch, version =", torch.__version__)
    print("[INFO] torch.version.cuda =", torch.version.cuda)
    print("[INFO] cuda available =", torch.cuda.is_available())
    if not torch.cuda.is_available():
        print("[ERROR] CUDA not available - cannot train on GPU")
        sys.exit(2)
    print("[INFO] device count =", torch.cuda.device_count())
    print("[INFO] device 0 name =", torch.cuda.get_device_name(0))
    cap = torch.cuda.get_device_capability(0)
    print("[INFO] compute capability =", cap, "(Blackwell RTX 5070 should be (12, 0))")
    # 基础算子：在 GPU 上做矩阵乘，验证 sm_120 内核存在
    a = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
    b = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
    c = (a @ b).sum().item()
    print("[OK] GPU matmul ran, sum =", round(c, 2))
    # bf16 支持（训练要用 bf16）
    d = torch.randn(256, 256, device="cuda", dtype=torch.bfloat16)
    e = (d @ d).sum().item()
    print("[OK] GPU bf16 matmul ran, sum =", round(e, 2))
    print("[INFO] mem allocated MB =", round(torch.cuda.memory_allocated() / 1024 / 1024, 1))
    print("[PASS] minimum training prerequisite verified")
except Exception as ex:
    import traceback
    print("[ERROR] verification failed:", repr(ex))
    traceback.print_exc()
    sys.exit(1)
