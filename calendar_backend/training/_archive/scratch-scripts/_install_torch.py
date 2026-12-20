"""安装 PyTorch cu128 nightly 的包装脚本：结束时写 done 标记，便于轮询。"""
import subprocess, sys, os
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONUNBUFFERED"] = "1"
PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "torch_install.log")
DONE = os.path.join(HERE, "torch_install.done")

# 先卸载可能装错的 CPU 版 torch，以及 torchvision/torchaudio/torchdata
# （它们会强制 pin 稳定版 torch，覆盖掉 cu128 nightly；文本训练不需要）
subprocess.run([PY, "-m", "pip", "uninstall", "-y",
                "torch", "torchvision", "torchaudio", "torchdata"], capture_output=True)

# Windows cp312 在 cu128 nightly 索引里只有这一个 GPU 轮子，直接装精确 URL 避免解析到 PyPI 的 CPU 版
WHEEL = ("https://download-r2.pytorch.org/whl/nightly/cu128/"
         "torch-2.12.0.dev20260408%2Bcu128-cp312-cp312-win_amd64.whl")
cmd = [PY, "-u", "-m", "pip", "install", WHEEL]

with open(LOG, "w", encoding="utf-8", errors="replace") as log:
    log.write("CMD: " + " ".join(cmd) + "\n\n")
    log.flush()
    p = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)

with open(DONE, "w", encoding="utf-8") as f:
    f.write(f"exit={p.returncode}\n")
print("torch install finished, exit", p.returncode)
