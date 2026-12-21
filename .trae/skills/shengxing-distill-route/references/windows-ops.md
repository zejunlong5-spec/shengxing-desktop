# Windows 训练与故障操作单

以下命令均在 `D:\timeplay\TimePlay\calendar_backend` 执行，PowerShell 5。
每条 Python 前设 `$env:PYTHONUTF8="1"`；不要用 `&&`，用 `;` 或分开执行。

## 显存检查

```powershell
nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader,nounits
Get-Process python* -ErrorAction SilentlyContinue |
  Where-Object { $_.WorkingSet64 -gt 300MB } | Select-Object Id,ProcessName
```

8GB 显存与桌面共享。cutoff 896 通常留 0.2–2GB；若只剩 ~100MB 且单步从
5 秒涨到 20–40 秒，说明在抖动，可能随后被 TDR 杀死。不要提高到 1024/1280。

## 新训练与续训

```powershell
$env:CUDA_VISIBLE_DEVICES="0"
& "training\.venv\Scripts\llamafactory-cli.exe" train `
  "training\train_v11_qlora.yaml" *> "training\train_v11.log"
```

续训使用对应 resume yaml（含 `resume_from_checkpoint: true`）：

```powershell
& "training\.venv\Scripts\llamafactory-cli.exe" train `
  "training\train_v11_resume.yaml" *> "training\train_v11_resume.log"
```

确认进度：

```powershell
Get-Content "training\saves\qwen1.5b-toolcall-v11\trainer_log.jsonl" `
  -Encoding UTF8 -Tail 3
Get-ChildItem "training\saves\qwen1.5b-toolcall-v11" -Directory |
  Select-Object -ExpandProperty Name
```

## 进程退出如何判别

- `exit -1`、无 traceback、日志停在某步、显存释放：常见 Windows TDR。
  以 trainer_log + checkpoint 为准，从最近 checkpoint 续训。
- `1073807364`：终端或进程被终止（0x40010004），同样检查最后完整 checkpoint。
- `exit 1` 且日志有 `CUBLAS_STATUS_INTERNAL_ERROR` / `cudaErrorUnknown`：
  CUDA/驱动错误。保留 checkpoint，稍后重试续训；不必强行达到 max_steps。
- PowerShell 对原生命令 stderr 的 `NativeCommandError` 或管道造成的 exit -1
  可能是假失败。验证 jsonl 行数、文件是否写完、产物是否存在，不要只信退出码。

## 保留早停候选

`save_total_limit` 太小会删掉有用的早期 checkpoint。发现合适候选后，把
`adapter_model.safetensors` 与 `adapter_config.json` 复制到独立目录，例如
`training/saves/v10-candidates/checkpoint-80`，避免后续续训清理或覆盖。

## 评测服务

```powershell
$env:API_PORT="8001"; $env:API_HOST="127.0.0.1"
& "training\.venv\Scripts\llamafactory-cli.exe" api `
  --model_name_or_path "D:/models/Qwen2.5-1.5B-Instruct" `
  --adapter_name_or_path "<adapter目录>" --template qwen `
  --finetuning_type lora --quantization_bit 4 *> "training\serve.log"
```

就绪检查：

```powershell
Invoke-RestMethod "http://127.0.0.1:8001/v1/models" -TimeoutSec 10
netstat -ano | findstr ":8001"
```

`--port`、`--model_name` 不是 LF 0.9.5 api 的有效参数；端口用 `API_PORT`。
评测时若服务被 TDR 杀掉，重启同一 adapter 后重跑；报告是增量写入的。
结束后停止服务，并用 nvidia-smi 确认显存释放。

## 常见数据/渲染坑

- LF 0.9.5 要求每个 tool 有 `parameters`，但 `{}` 合法；不要省略。
- Qwen `apply_chat_template(tokenize=True)` 的返回可能是 BatchEncoding，
  取 `input_ids`，不要直接 `len(enc)`（会得到键数 2）。
- 训练数据 `system/tools` 必须与评测前缀同源；换数据版本时同步
  `EVAL_DATASET_VER`，否则分数不可比。
- 61 条 `run_eval.CASES` 曾全部出现在训练集中；必须另用排重后的 held-out
  才能报告泛化。
