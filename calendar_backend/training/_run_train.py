"""启动 LLaMA-Factory 训练，写日志 + done 标记。模型本地，走离线模式避免网络。"""
import subprocess, os
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONUNBUFFERED"] = "1"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
BACKEND = r"D:\timeplay\TimePlay\calendar_backend"
HERE = os.path.join(BACKEND, "training")
LF = os.path.join(HERE, ".venv", "Scripts", "llamafactory-cli.exe")
LOG = os.path.join(HERE, "train.log")
DONE = os.path.join(HERE, "train.done")
cmd = [LF, "train", "training/train_qwen3b_qlora.yaml"]
with open(LOG, "w", encoding="utf-8", errors="replace") as f:
    f.write("CMD: " + " ".join(cmd) + "\n\n"); f.flush()
    p = subprocess.run(cmd, cwd=BACKEND, stdout=f, stderr=subprocess.STDOUT)
with open(DONE, "w", encoding="utf-8") as f:
    f.write(f"exit={p.returncode}\n")
print("train finished, exit", p.returncode)
