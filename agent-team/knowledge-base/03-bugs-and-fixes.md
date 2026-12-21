# 踩坑记录：症状 → 根因 → 修法 → 验证

> 新条目请追加在末尾，并写清涉及文件与验证命令。

## 1. 读屏润色输出 `LLMResponse(...)` 字符串

- **症状**：OCR 润色结果变成 `LLMResponse(content=...)` 之类的文本。
- **根因**：`routes/vision.py` 读 `result.text`，但 `chat()` 返回的是 `LLMResponse` 对象，正文在 `.content`。
- **修法**：改为 `getattr(result, "content", "")`，异常时回退 `raw.choices[0].message.reasoning_content`。
- **验证**：`pytest calendar_backend/tests/test_vision_read_screen.py -q`。
- **文件**：`calendar_backend/routes/vision.py`。

## 2. 推理模型返回空内容

- **症状**：智谱 / 通义推理模型（glm-4.5 系、qwq 等）不返回正文或只返回思考内容。
- **根因**：请求未按厂商要求关闭/开启 thinking 参数。
- **修法**：提交 `27cbc19` 适配 thinking 参数；读屏链路同时兼容 `reasoning_content` 回退。
- **文件**：`calendar_backend/agent/*`（LLM 适配层）。

## 3. `remember` 工具参数格式不合法

- **症状**：模型调用 `remember` 时把整句塞进 `content`，或漏填 `key/value` 导致写入失败。
- **根因**：工具 schema 要求结构化字段，但自然语言对话里模型倾向传整句。
- **修法**：提交 `3596456`，`remember` 支持从 `content` 自然语言自动拆出 key/value。
- **验证**：`pytest calendar_backend/tests/test_agent.py -q`。

## 4. 语义记忆搜不到近义词（"窗户" vs "靠窗"）

- **症状**：用户问"我喜欢坐哪"，关键词/FTS5 匹配不到"靠窗"。
- **根因**：FTS5 是词面匹配；旧的 n-gram 嵌入召回质量差。
- **修法**：新增 `agent/embedding.py`（智谱 `embedding-3`）+ `user_memory_vec` 表 + sqlite-vec 的 `vec_distance_L2`；召回融合向量/FTS5/LIKE；缺失依赖时自动降级。
- **注意**：`embedding-3` 实际是 **2048 维**（8192 字节），不是 1024。
- **验证**：`pytest calendar_backend/tests/test_db.py -q`；`GET /api/memory/status` 看 `coverage`。

## 5. 重启后端端口被占（Windows TIME_WAIT / Errno 10048）

- **症状**：杀掉后端后立刻重启，uvicorn 报 `[Errno 10048]` 端口占用，声行界面转圈。
- **根因**：Windows 杀进程后端口进入 TIME_WAIT（默认约 120s），asyncio 默认 socket 选项行为不一致。
- **修法**：
  - `calendar_backend/main.py` 启动时给 socket 显式设置 `SO_REUSEADDR`。
  - `frontend/electron/main.cjs` 增加 `portIsFree` 探测与最长等待；后端独立存活时复用而不是重杀。
  - `watchdog.cjs` 的 `doRestart` 在"后端独立存活且端口占用"时跳过清理直接重启主进程。
- **验证**：重启声行后 `curl http://127.0.0.1:8000/api/health` 应返回 ok。

## 6. 后端 cwd 不同导致 `.env` 没加载

- **症状**：Electron 启动 pythonw 后，后端读不到 `ZHIPU_API_KEY` 等配置。
- **根因**：`load_dotenv()` 依赖当前工作目录，Electron spawn 时 cwd 不一定是 `calendar_backend`。
- **修法**：`main.py` 用 `os.path.dirname(os.path.abspath(__file__))` 拼出 `.env` 绝对路径加载。
- **注意**：`.env` 永不进安装包，用户配置放 `userData/.env`。

## 7. 开发 venv 的 site-packages 污染打包环境

- **症状**：开发机能跑，打包后缺依赖或加载到错误版本。
- **根因**：`main.cjs` 把 `D:/timeplay/TimePlay/calendar_backend/.venv/Lib/site-packages` 注入 `PYTHONPATH`。
- **修法**：删除该注入；所有运行时依赖装进 `D:/timeplay/build/package-python-runtime` 的 site-packages。
- **恢复方法**：重装声行后若缺包，用生产 python 执行
  `-m pip install --break-system-packages -r dev-requirements.txt`（依赖清单由开发 venv `pip freeze` 导出）。

## 8. 控制台黑窗口反复弹出

- **症状**：使用过程中闪现 cmd / powershell / python 黑窗，影响体验。
- **根因**：子进程（守护、巡检、后端）未使用无窗口标志；弹窗清理脚本又把声行自己的 python 杀掉造成重启循环。
- **修法**：
  - 所有后台 spawn 使用 `CREATE_NO_WINDOW`（0x08000000），守护用 `pythonw.exe`。
  - `popup_killer.py` 用 `QueryFullProcessImageNameW` 取完整路径，对路径含 shengxing/timeplay/calendar_backend/agent-team/python-runtime/.venv/funasr/llama 的 `python.exe` 放行。
  - 已删除会循环 spawn 的自启动安装脚本（提交 `12ac8a2`）。
- **验证**：见 `04-testing-and-ops.md` 的弹窗检查命令。

## 9. 手语识别"未检测到手" / 打包后 MediaPipe 不可用

- **症状**：开发正常，打包后 SignPanel 黑屏或一直"未检测到手"。
- **根因**：生产 `python-runtime` 缺 MediaPipe 依赖；摄像头默认设备不是外接摄像头；模型文件路径不对。
- **修法**：依赖装进 `package-python-runtime`；前端 `getUserMedia` 支持 `deviceId` 选择；懒加载 GestureRecognizer 失败时退回启发式分类；模型缺失时给出明确状态（`/api/sign/status`）。
- **验证**：`pytest calendar_backend/tests/test_sign_hands.py -q`；前端选对摄像头后看 `/api/sign/status`。
- **边界**：仍属测试能力，不能替代中国手语翻译。

## 10. 桌宠右键菜单点其他窗口不关闭

- **症状**：桌宠菜单展开后点击别处不收起。
- **根因**：`koffi.node` 未打进 `resources/koffi/win32_x64/`，`GetAsyncKeyState` 不可用。
- **修法**：`electron-builder.yml` 的 `extraResources` 显式复制 `koffi.node`。
- **验证**：打包后检查 `resources/koffi/win32_x64/koffi.node` 存在。

## 11. 桌宠状态卡住不回落

- **症状**：提醒/工具反馈动画播完后一直保持。
- **根因**：事件触发没有持续时间管理。
- **修法**：`petTrigger.js` 为每种事件配置 `duration`，到时自动回 `idle`。
- **验证**：`node --test frontend/electron/*.test.cjs` 及前端 vitest。

## 12. 桌面快捷方式图标空白 / 带锁

- **症状**：桌面快捷方式图标不显示或显示异常。
- **根因**：快捷方式 `IconLocation` 指向不存在的 ico；Windows 图标缓存过期。
- **修法**：安装包 `win.icon` / `installerIcon` / `uninstallerIcon` 统一用 `assets/app-icon.ico`（内含 16/32/48/64/128/256 六种尺寸）；安装后确认 `D:\timeplay\ShengXing\app-icon.ico` 存在且快捷方式指向它；必要时刷新图标缓存。
- **验证**：读取 `.lnk` 的 `TargetPath` 与 `IconLocation`；`[System.Drawing.Icon]::ExtractAssociatedIcon` 能取到图标。

## 13. `cloud_asr.py` 被误删导致导入失败

- **症状**：`whisper_asr` / `zhipu_asr` 导入报错。
- **根因**：清理时把公共依赖 `cloud_asr.py` 删了。
- **修法**：提交 `7c407c2` 恢复；清理师只清白名单缓存，不删 `.py` 源文件。

## 14. 安装目录堆积 `.bak` / `_asar_*` 临时目录

- **症状**：`resources/` 下出现 `app.asar.bak*`、`_asar_extract`、`_asar_tmp`、`python-runtime.bak` 等。
- **根因**：手动热修脚本留下的备份。
- **修法**：发布完成后由清理师清理（见 `04-testing-and-ops.md`），日常只保留 `app.asar`。
