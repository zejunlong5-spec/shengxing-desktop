"""包装：跑全量数据生成，结束写 gen_done.txt 标记。用后端 venv（不依赖 torch）。"""
import subprocess, sys, os
os.environ["PYTHONUTF8"] = "1"
BACKEND = r"D:\timeplay\TimePlay\calendar_backend"
PY = os.path.join(BACKEND, ".venv", "Scripts", "python.exe")
HERE = os.path.join(BACKEND, "training")
LOG = os.path.join(HERE, "data", "gen_stdout.log")
DONE = os.path.join(HERE, "data", "gen_done.txt")

with open(LOG, "w", encoding="utf-8", errors="replace") as f:
    f.write("=== start gen ===\n"); f.flush()
    p = subprocess.run([PY, "training\\gen_distill_data.py"],
                       cwd=BACKEND, stdout=f, stderr=subprocess.STDOUT)
with open(DONE, "w", encoding="utf-8") as f:
    f.write(f"exit={p.returncode}\n")
print("gen done, exit", p.returncode)
