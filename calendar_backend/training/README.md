# 声行 · 模型自蒸馏训练流水线

> 把「声行」agent 的工具路由 / 执行能力，蒸馏进一个本地小模型，降本、降延迟、可离线。

## 为什么做

- **现状**：每次 agent 对话都调 qwen4-max，prompt 约 4k tokens（15 个工具的 schema 占大头），贵且有网络延迟。
- **目标**：让「工具路由 + 执行」这一步走本地小模型（Qwen2.5-3B / 4B），复杂生成仍可回调 qwen4-max。
- **原理**：**自蒸馏**。用 qwen4-max 当老师，对一批话术跑完整 agent loop，记录
  `用户输入 → 工具调用 → 工具结果 → 最终回复` 的轨迹，微调小模型去模仿老师。

## 目录

| 文件 | 作用 |
|---|---|
| `gen_distill_data.py` | 数据生成：老师标注 → 导出 LLaMA-Factory 函数调用格式 JSONL |
| `dataset_info.json` | LLaMA-Factory 数据集注册（sharegpt + tools/system 列映射） |
| `train_qwen3b_qlora.yaml` | 训练配置：Qwen2.5-3B + 4-bit QLoRA，适配 8GB 显存 |
| `eval_student.py` | 用 `run_eval.py` 的 61 条金标评测学生模型（首工具命中率） |
| `data/` | 生成的数据集 + 断点续跑进度文件 |
| `saves/` | 训练输出（LoRA 权重） |

## 一次性环境搭建（独立 venv，**不污染后端运行时 venv**）

```powershell
# 1. 建训练专用 venv（Python 3.11 / 3.12）
cd D:\timeplay\TimePlay\calendar_backend
python -m venv training\.venv
training\.venv\Scripts\Activate.ps1
python -m pip install -U pip

# 2. 装 PyTorch ——  RTX 5070 是 Blackwell(sm_120)，必须 cu128 的 nightly 版才有内核
pip install --pre torch --index-url https://download.pytorch.org/whl/nightly/cu128
# 验证：
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"

# 3. 装 LLaMA-Factory（带 bitsandbytes 做 4-bit QLoRA）
pip install "llamafactory[torch]"
```

**Windows 注意**：
- `flash-attn` 在 Windows 编译常失败 → YAML 已设 `flash_attn: disabled`，用 sdpa，不影响效果。
- 若 `bitsandbytes` 4-bit 在 Windows 报错，可临时把 YAML 的 `quantization_bit` 改成 `0` 跑全精度 LoRA（3B fp16 约 6GB + 激活，8GB 卡带桌面可能 OOM，先关掉浏览器等占显存程序）。

## 步骤

### 1. 生成训练数据（用**后端 venv**，不需要 torch / GPU）

```powershell
.venv\Scripts\python.exe training\gen_distill_data.py --dry-run   # 只看话术数和样本格式，不调 API
.venv\Scripts\python.exe training\gen_distill_data.py --limit 10  # 试跑 10 条，验证链路
.venv\Scripts\python.exe training\gen_distill_data.py              # 全量（断点续跑，已生成的不重复）
```

输出：`training/data/shengxing_toolcall.jsonl`，每条是 LLaMA-Factory 函数调用格式：

```json
{"conversations":[
  {"from":"human","value":"北京今天天气怎么样"},
  {"from":"function_call","value":"{\"name\":\"query_weather\",\"arguments\":{\"city\":\"北京\"}}"},
  {"from":"observation","value":"{...工具返回的完整结果...}"},
  {"from":"gpt","value":"北京今天晴，气温..."}
],
 "system":"<生产同款系统提示词，含注入的用户记忆块>",
 "tools":"<JSON 字符串：15 个工具的结构化 schema>"}
```

> **数据量建议**：90 条是种子，想效果好建议扩到 300~1000 条。直接往 `gen_distill_data.py` 的 `UTTERANCES` 列表加更多口语化变体即可，重新生成。

### 2. 训练（用**训练 venv** + GPU）

```powershell
# 先把基座模型下到本地（国内走 ModelScope 比 HF 快很多）
git clone https://www.modelscope.cn/Qwen/Qwen2.5-3B-Instruct.git D:\models\Qwen2.5-3B-Instruct

# 把 train_qwen3b_qlora.yaml 里的 model_name_or_path 改成上面的本地路径，然后：
training\.venv\Scripts\llamafactory-cli train training\train_qwen3b_qlora.yaml
```

8GB 显存档位（已在 YAML 调好）：3B + 4-bit QLoRA + batch 2 + grad accum 8 + cutoff 2048 + gradient checkpointing ≈ 6~7GB，留约 1GB 给桌面显示。训不动就调小 `cutoff_len` 或 `per_device_train_batch_size`。

### 3. 评测学生模型

```powershell
# 终端 A（训练 venv）：起 OpenAI 兼容服务
training\.venv\Scripts\llamafactory-cli api `
  --model_name_or_path D:\models\Qwen2.5-3B-Instruct `
  --adapter_name_or_path training\saves\qwen3b-toolcall `
  --template qwen --finetuning_type lora --quantization_bit 4 --port 8001

# 终端 B（后端 venv）：跑 61 条金标评测
$env:STUDENT_BASE_URL="http://127.0.0.1:8001/v1"
.venv\Scripts\python.exe training\eval_student.py
```

报告写入 `%TEMP%\student_eval_report.txt`。**目标**：学生在 61 条上的首工具命中率接近老师的 100%。

### 4.（可选）接入生产：路由走本地模型

在 `agent/llm.py` 的 provider 配置里加一个指向本地 `http://127.0.0.1:8001/v1` 的 OpenAI 兼容 provider；在 `agent/agent.py` 里做成开关——先用学生判首工具，命中则本地执行，未命中或复杂任务再回调 qwen4-max。这样大部分日常查询零 API 成本。

## 显存 → 模型选择

| 显存 | 推荐基座 | 量化方式 |
|---|---|---|
| 8GB（本机 RTX 5070） | Qwen2.5-3B-Instruct | 4-bit QLoRA |
| 12–16GB | Qwen2.5-7B-Instruct | 4-bit QLoRA |
| 24GB+ | Qwen2.5-7B / Qwen3-8B | 全参或 LoRA |

## 常见坑

- **数据格式错 → 训练不收敛**：先 `--dry-run` 核对；`tools` 必须是 JSON 字符串，`function_call`/`observation` 奇偶位要正确（human/observation 奇数位，gpt/function_call 偶数位）。
- **学生只会选工具不会填参数**：数据量不够，或 `cutoff_len` 截断了 arguments；加大数据 + 检查生成样本里 arguments 完整。
- **Windows bitsandbytes 报错**：见上方环境搭建注意；或改用 `llama.cpp` 做量化推理、训练放云 GPU。
- **RTX 5070 (Blackwell) 跑不起来**：几乎一定是 PyTorch 版本不带 sm_120 内核，务必用 `cu128` nightly，并确认 `torch.cuda.is_available()` 为 True。
