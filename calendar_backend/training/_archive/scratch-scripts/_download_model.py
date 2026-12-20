"""下载 Qwen2.5-1.5B-Instruct 到 D:\\models，结束写 model_dl.done 标记。"""
import subprocess, os
os.environ["PYTHONUTF8"] = "1"
HERE = r"D:\timeplay\TimePlay\calendar_backend\training"
MS = os.path.join(HERE, ".venv", "Scripts", "modelscope.exe")
LOG = os.path.join(HERE, "model_dl.log")
DONE = os.path.join(HERE, "model_dl.done")
TARGET = r"D:\models\Qwen2.5-1.5B-Instruct"
os.makedirs(r"D:\models", exist_ok=True)

cmd = [MS, "download", "--model", "Qwen/Qwen2.5-1.5B-Instruct",
       "--local_dir", TARGET]
with open(LOG, "w", encoding="utf-8", errors="replace") as f:
    f.write("CMD: " + " ".join(cmd) + "\n\n"); f.flush()
    p = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT)
with open(DONE, "w", encoding="utf-8") as f:
    f.write(f"exit={p.returncode}\n")
print("model dl done, exit", p.returncode)
