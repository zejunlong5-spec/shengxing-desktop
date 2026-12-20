import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _make_v10 as M
from transformers import AutoTokenizer

tok = AutoTokenizer.from_pretrained("D:/models/Qwen2.5-1.5B-Instruct", trust_remote_code=True)
def n(s): return len(tok.encode(s))
print("COMPACT_BASE:", n(M.COMPACT_BASE))
print("RULES:", n(M.RULES))
print("TOOLS_STR:", n(M.TOOLS_STR))
print("SYSTEM total:", n(M.SYSTEM))
# 模板固定开销（不含 system/tools/user）
msgs=[{"role":"system","content":M.SYSTEM},{"role":"user","content":"我家在哪来着"}]
full=tok.apply_chat_template(msgs, tools=M.TOOLS, tokenize=True, add_generation_prompt=True)
print("full prompt:", len(full))
print("user msg tokens ~", n("我家在哪来着"))
