---
name: integrate-api-key
description: 接入或验证外部服务 API key 到语音日历项目（智谱清言、高德地图等）。用户要求接 key、配置 provider、切换模型或验证某服务是否生效时使用。已确认正常运行的服务不要重复接入。
---

# 接入外部服务 API key

为「语音日历」项目接入 / 验证外部服务 key 的标准流程。核心原则：**先实测 key 有效，再写配置，最后端到端验证**；不要在没验证前就声称成功，也不要重复接入已经正常工作的服务。

## 0. 先确认是否真的需要接入（避免重复劳动）

用户说「接入 XX」时，先核实当前状态，别上来就重做：

1. 读 `F:\TimePlay(1)\TimePlay(1)\TimePlay\calendar_backend\.env`，看目标 provider 的变量是否已填。
2. 查后端日志最近的调用记录：
   ```powershell
   Get-Content "C:\Users\Loen\AppData\Roaming\语音日历\backend.log" -Tail 30 | Select-String "provider=|source="
   ```
3. 发一个最小请求确认当前能正常响应（见步骤 5 的命令）。
4. 若三层都正常 → 直接告诉用户「已接入并在运行」，附证据，**不要重做**。若用户仍怀疑，让其描述具体现象再排查。

## 1. 识别 key 归属（别把 A 的 key 当 B 的）

不同厂商 key 格式不同，先按格式预判，再实测确认，不要猜：

| 服务 | key 格式特征 | 验证端点 |
|------|-------------|---------|
| 智谱清言 | `xxx.yyy`（含一个点） | `https://open.bigmodel.cn/api/paas/v4/chat/completions` |
| 高德 Web 服务 | 32 位十六进制（无点） | `https://restapi.amap.com/v3/geocode/geo` |
| DeepSeek | `sk-` 开头 | `https://api.deepseek.com/chat/completions` |

> 教训：用户曾把 DeepSeek 的 `sk-...` key 当成智谱 key，实测智谱返回 401。**格式不符时直接实测，不要假设。**

## 2. 最小请求实测 key（401 / 400 分层）

写配置前，先用最小请求确认 key 有效。状态码决定下一步：
- **401** → key 错、过期、或归属错（不是这个厂商的 key）→ 让用户核对，不要继续写配置。
- **200** → key 有效，继续。
- **400 / 模型不存在** → 模型名问题，换官方文档列出的模型名，不要怪 key。

智谱最小验证：
```powershell
$key = "<用户给的 key>"
$h = @{ "Authorization" = "Bearer $key"; "Content-Type" = "application/json; charset=utf-8" }
$b = @{ model = "glm-4-flash"; messages = @(@{ role="user"; content="回复ok" }); max_tokens = 10 } | ConvertTo-Json -Depth 5 -Compress
try { (Invoke-RestMethod -Uri "https://open.bigmodel.cn/api/paas/v4/chat/completions" -Method Post -Headers $h -Body $b -TimeoutSec 40 -UseBasicParsing).choices[0].message.content } catch { $_.Exception.Message }
```

高德最小验证：
```powershell
$key = "<用户给的 key>"
(Invoke-RestMethod -Uri "https://restapi.amap.com/v3/geocode/geo?address=$([uri]::EscapeDataString('北京西站'))&key=$key" -TimeoutSec 20 -UseBasicParsing).status
# 返回 1 = 有效，返回 0 / info=INVALID_USER_KEY = 无效
```

## 3. 写入 .env（只动对应 provider，别覆盖别的）

配置文件：`F:\TimePlay(1)\TimePlay(1)\TimePlay\calendar_backend\.env`

- **Edit 前必须先 Read** 整个文件，拿到精确文本再改。
- 只修改目标 provider 对应的变量，**不要覆盖 / 删除其它 provider 的 key**（DeepSeek 留作备用）。
- key 在回复里用前 8 位 + `...` 脱敏展示，不要完整贴出。

常用变量：
```
LLM_PROVIDER=zhipu          # 或 deepseek
ZHIPU_API_KEY=...
ZHIPU_MODEL=glm-4-flash     # 响应快；要更强改 glm-4-plus
AMAP_KEY=...                # 高德 Web 服务 key
```

> 改 `.env` 或后端 `.py` → 只需**重启预览**（后端从源码 spawn，启动时重读 .env），**不用重新打包前端**。改前端 `.vue/.cjs` 才需要 vite build + 重打包。

## 4. 重启预览加载新配置

后端从源码 spawn，只有重启才会重读 `.env`。必须**先杀干净旧后端**，否则新预览会复用旧后端、新配置不生效。

```powershell
# 1. 杀旧预览进程
Get-Process | Where-Object { $_.ProcessName -like '*语音日历*' } | ForEach-Object { Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }
# 2. 杀占用 8000 端口的旧后端
$p = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
if ($p) { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue }
```

确认干净后（`procs_left=0` 且 `listening_8000=0`），后台启动新预览：
```powershell
Start-Process "C:\Users\Loen\AppData\Local\Temp\vc-preview29\win-unpacked\语音日历.exe"; Start-Sleep -Seconds 86400
```
> 必须用 `run_in_background: true` 持有，否则 Shell 结束预览会被杀。预览目录编号递增（当前 29，下次 30），见 `frontend/electron-builder.preview.yml`。

等约 13 秒，确认 `8000` 端口 LISTENING 且 `backend.log` 无报错。

## 5. 端到端验证

通过后端 HTTP 接口触发该服务相关工具，确认实际生效（不只是配置写对了）：

```powershell
$body = @{ message = "<能触发目标工具的问题，如'北京天气怎么样'>"; session_id = "verify_xxx" } | ConvertTo-Json -Compress
$r = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/agent/chat" -Method Post -Body $body -ContentType "application/json; charset=utf-8" -TimeoutSec 90
$r.data.steps | ForEach-Object { Write-Output ("tool=" + $_.tool + " ok=" + $_.ok) }
```

同时查日志确认实际走的 provider / 数据源：
```powershell
Get-Content "C:\Users\Loen\AppData\Roaming\语音日历\backend.log" -Tail 20 | Select-String "provider=|source=amap|LLM chat"
```

判定标准：
- 智谱：日志出现 `provider=zhipu`，且目标工具 `ok=True`。
- 高德：`map_tools.geocode/search_poi` 返回 `source: amap`（不是 nominatim）。
- 控制台中文乱码是 PowerShell 编码问题，不影响数据本身正确性。

## 6. 更新记忆

接入成功后，更新工作区记忆，保证下次会话能快速恢复状态：

- `c:\Users\Loen\.trae-cn\memory\projects\-e-OneDrive----Trae-CN-default--p2-02497488ec785bc12bb2\project_memory.md`：对应「key 状态」小节 + 待办打勾。
- 同目录 `20261208\topics.md`（按当天日期）追加一条记录：做了什么、验证结果、关键证据。
- Edit 记忆前同样先 Read 精确文本，避免匹配失败。

## 项目锚点（路径速查）

| 项 | 路径 |
|----|------|
| 项目根 | `F:\TimePlay(1)\TimePlay(1)\TimePlay\` |
| .env | `F:\TimePlay(1)\TimePlay(1)\TimePlay\calendar_backend\.env` |
| venv python | `F:\TimePlay(1)\TimePlay(1)\TimePlay\calendar_backend\.venv\Scripts\python.exe` |
| 预览 exe | `C:\Users\Loen\AppData\Local\Temp\vc-preview29\win-unpacked\语音日历.exe` |
| 后端日志 | `C:\Users\Loen\AppData\Roaming\语音日历\backend.log` |
| agent 接口 | `POST http://127.0.0.1:8000/api/agent/chat` |
| Node | `D:\libretv\node\node.exe`（用 `npm.cmd`，先 `$env:PATH = "D:\libretv\node;" + $env:PATH`） |

## 不要做

- 没实测 key 就写配置 / 声称成功。
- 把 key 完整贴到回复或公开处（脱敏：前 8 位 + `...`）。
- 覆盖 / 删除其它 provider 的 key。
- 没杀干净旧后端就重启 → 新配置不生效，还会误判「接入失败」。
- 用户只是问概念（如「高德用 key 还是安全密钥」）时就动手改文件——先给明确答案，等用户要求改再改。
- 已确认正常运行的服务重复接入。
