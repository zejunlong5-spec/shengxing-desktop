"""用 huggingface_hub + hf-mirror 下载 Qwen2.5-1.5B-Instruct 到 D:\\models。"""
import os, sys, traceback
os.environ["PYTHONUTF8"] = "1"
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
HERE = r"D:\timeplay\TimePlay\calendar_backend\training"
LOG = os.path.join(HERE, "model_dl.log")
DONE = os.path.join(HERE, "model_dl.done")
TARGET = r"D:\models\Qwen2.5-1.5B-Instruct"
os.makedirs(r"D:\models", exist_ok=True)

log = open(LOG, "w", encoding="utf-8", errors="replace")
def w(s):
    log.write(s + "\n"); log.flush()
try:
    from huggingface_hub import snapshot_download
    w("start snapshot_download via hf-mirror")
    p = snapshot_download("Qwen/Qwen2.5-1.5B-Instruct",
                          local_dir=TARGET,
                          max_workers=4)
    w("downloaded to: " + p)
    open(DONE, "w", encoding="utf-8").write(f"exit=0\npath={p}\n")
    w("DONE")
except Exception as e:
    w("FAILED: " + repr(e))
    w(traceback.format_exc())
    open(DONE, "w", encoding="utf-8").write("exit=1\n")
finally:
    log.close()
