---
name: shengxing-distill-route
description: Audit, train and evaluate 声行 local router with LLaMA-Factory on Windows. Use for distillation, label audits, held-out eval, TDR resume or local router setup. Not for ordinary feature work.
---

# 声行路由自蒸馏

把云端老师的首轮工具路由蒸馏到 Qwen2.5-1.5B + LoRA。项目根：
`D:\timeplay\TimePlay\calendar_backend`（下称 BACKEND）。所有 Python 命令先设
`$env:PYTHONUTF8="1"`；后端脚本用 `.venv\Scripts\python.exe`，训练/tokenizer 用
`training\.venv\Scripts\python.exe`。PowerShell 5 用 `;` 分隔，不用 `&&`。

## 0. 先验收，再训练

1. 明确报告两个分数：**原始 61 拟合集**与**真正未见的 held-out 集**。历史上
   `run_eval.CASES` 61 句全部出现在训练数据中，不能称其为泛化测试。
2. 新 held-out 至少 61 条、与训练 human 精确排重；格式
   `[[label, text, expected], ...]`，无工具/追问的 expected 为 `null`。
3. 用 `scripts/audit_labels.py` 检查：金标覆盖、同句冲突、各工具样本数。
   **先修标签噪声，再谈训练时长**。老师对 remember/recall、相对时间两步路由
   会漏调或标不一致，这是历史上最大的瓶颈之一。

```powershell
& ".venv\Scripts\python.exe" "E:\OneDrive\文档\Trae-CN\default\.trae\skills\shengxing-distill-route\scripts\audit_labels.py" `
  --dataset training\data\shengxing_toolcall_v11.jsonl `
  --cases training\data\eval_heldout_v11.json
```

## 1. 数据：首轮专用 SFT

每条只保留 `human + 首个 function_call`；无工具时保留一句追问/闲聊 gpt。
不要保留 observation 和后续多轮：那会稀释首轮路由信号，长 target 还会使
LLaMA-Factory 从尾部截掉 user。

- system：简短基座 + 6 条路由铁律；规则之间不得冲突。信息不全追问优先于
  “相对时间先 get_current_time”。
- tools：15 个工具的极简 name/description，统一 `"parameters": {}`。
  不要训练时省略 parameters、推理时注入完整空 schema（渲染会差约 225 token）。
- 难例做**不同措辞的同义增广**，不是重复原句；新增句子与 held-out 排重。
- **反稀释要“对比增广”，不能单边加量**（v12 教训）：给某类加样本会挤压
  其相邻混淆类的决策边界——如 get_location 与 set_location / navigate_to /
  recall 共享位置词，只加 get_location 会把“我在XX”（应 set_location）
  误判成 get_location。正确做法是把易混淆的相邻类**成对/成组**加，或用
  难负样本/对比学习，而不是只补目标类。
- 长笑话/长回复截短到一句；remember/recall 可 2x/3x 重平衡，但勿让
  remember 对“记一下+具体日程”过触发（这类应先 get_current_time）。
- 每轮用技能脚本 `scripts/audit_labels.py` 看各标签占比：稀有类（qfs 等）
  宜提到 5–10%，但不要让单类超过 ~20%，否则会主导并回归其它类。
- 用 Qwen tokenizer 验证 prompt p95 最好 ≤850，cutoff 896 留 target 余量。

参考实现：`training/_make_v10.py`（首轮化）、`training/_make_v11.py`
（边界增广/排重/长回复截短）、`training/_make_v12.py`（定向反稀释，
验证了单边加量的过校正陷阱）。新版本号递增，注册到
`training/data/dataset_info.json`。

## 2. 训练：8GB 显存与 TDR

- 稳定配置：4bit QLoRA、rank 8、alpha 16、cutoff 896、batch 1、accum 8、
  lr 5e-5、warmup 8、bf16、gradient checkpointing。**不要用 cutoff 1024/1280**，
  桌面共享显存时会抖动、降速并诱发驱动错误。
- `save_steps: 8`、`save_total_limit` 足够保留候选。每版写
  `train_vN_qlora.yaml` 与 `train_vN_resume.yaml`（首行
  `resume_from_checkpoint: true`、`overwrite_cache: false`）。
- 后台启动并把全部输出重定向到 `training/train_vN.log`。判断是否真在跑看
  `trainer_log.jsonl`、checkpoint 目录、显存与进程，**不要只看 shell exit code**。
- TDR/终端被杀：常见 exit -1 或 1073807364、无 traceback；从最新 checkpoint
  用 resume yaml 续跑。CUDA `CUBLAS_STATUS_INTERNAL_ERROR` 是另一类真实 exit 1，
  同样保留完整 checkpoint 后重试，不必强行训满。
- 最佳步数不固定：v9 约 128 步、v10 约 80 步（~1.7 epoch）最佳；v8 训到
  185 步过拟合。**保留多个早停 checkpoint，用金标挑，不迷信低 train/eval loss**。

完整故障与命令见 `references/windows-ops.md`。

## 3. 评测：同一前缀，双集报告

启动服务（端口 8001），`--adapter_name_or_path` 指向候选 checkpoint：

```powershell
$env:API_PORT="8001"; $env:API_HOST="127.0.0.1"; $env:PYTHONUTF8="1"
& "training\.venv\Scripts\llamafactory-cli.exe" api `
  --model_name_or_path "D:/models/Qwen2.5-1.5B-Instruct" `
  --adapter_name_or_path "<checkpoint>" --template qwen `
  --finetuning_type lora --quantization_bit 4 *> training\serve.log
```

另一个终端跑评测。`EVAL_DATASET_VER` 必须与训练数据版本一致（读首行
system/tools），`EVAL_CASES_FILE` 可指定 held-out，`EVAL_REPORT_PATH` 归档：

```powershell
$env:PYTHONUTF8="1"; $env:EVAL_DATASET_VER="v11"
$env:STUDENT_BASE_URL="http://127.0.0.1:8001/v1"
$env:STUDENT_MODEL="gpt-3.5-turbo"
& ".venv\Scripts\python.exe" training\eval_student.py
```

每轮至少评：原始 61 + held-out 61；报告复制为
`training/student_eval_vN-<ckpt>_<split>_report.txt`。服务可能被 TDR 杀掉，
评测脚本会增量写报告；失败就重启服务重跑。评完停服务、确认显存释放。

## 4. 接入生产（默认关闭）

`agent/local_router.py` + `agent/agent.py` 已实现可选首轮路由。只有
`SHENGXING_LOCAL_ROUTER_ENABLED=1` 才启用；仅新会话第一轮、fast_path 之后；
只读白名单；参数按真实 schema 清洗/别名/必填校验；任何不确定、超时、多工具
或无工具都回退云端老师。remember/set_location/写操作不自动执行。

验证：

```powershell
& ".venv\Scripts\python.exe" training\_test_local_router.py
& ".venv\Scripts\python.exe" training\_test_local_router.py --live --agent
```

改 `.env` 或重启生产后端前必须征得用户同意。汇报时给出具体 checkpoint、
双集命中数、剩余错误类别，不把拟合集分数说成泛化能力。
