"""安装 llamafactory + bitsandbytes + numpy（不装 [torch] 依赖，保护 nightly torch）。结束写 done 标记。"""
import subprocess, sys, os
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONUNBUFFERED"] = "1"
PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "lf_install.log")
DONE = os.path.join(HERE, "lf_install.done")

cmd = [PY, "-u", "-m", "pip", "install",
       "numpy", "llamafactory", "bitsandbytes"]
with open(LOG, "w", encoding="utf-8", errors="replace") as log:
    log.write("CMD: " + " ".join(cmd) + "\n\n")
    log.flush()
    p = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
with open(DONE, "w", encoding="utf-8") as f:
    f.write(f"exit={p.returncode}\n")
print("lf install finished, exit", p.returncode)
