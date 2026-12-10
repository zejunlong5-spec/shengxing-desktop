# ShengXing (声行) — Voice-First Travel & Schedule Assistant

> Challenge Cup entry · runnable system. For the full Chinese documentation see [README.md](README.md).

ShengXing is a desktop assistant built around an always-on-top pet called **XiaoBan**. Say the wake word **"小伴"**, then ask it to manage events, check trains or flights, plan a trip, read the screen, or read a web page aloud. It is designed for blind and low-vision users, older adults, and anyone whose hands are busy.

## Highlights

- **Offline wake word**: Sherpa-ONNX WASM KWS in the renderer; no backend ASR needed for "小伴".
- **Full voice loop**: VAD auto-stop → ASR → LLM/Agent or rule fallback → TTS → calendar write-back.
- **Desktop pet**: transparent, click-through, draggable, multi-expression, bubble text, tray and global hotkey.
- **Accessible web reading**: copy a URL and say **"读一下"** (read it); the pet proactively reminds you when a new URL reaches the clipboard. No need to speak a long URL.
- **Screen reading**: capture the current screen and have a vision model summarize it.
- **Page reader**: Readability extraction + LLM key points + spoken playback; voice commands include "继续", "再读一遍" and "不念了".
- **Daily briefing (opt-in)**: off by default; default time 08:30, at most one automatic briefing per day, deferred while recording/reading/navigating, reset on the next day. Say **"今日简报"** for an on-demand briefing. The scheduler runs only while the pet is resident; briefing generation needs the backend and a configured LLM.
- **Live metrics dashboard**: open it from Project Intro. Refreshes every 10 seconds, pauses while hidden, supports manual refresh and Esc, and reads `/api/stats/overview`.
- **Care mode**: larger text, simplified home with two big actions, quick-action buttons, message replay, "where am I" context voice, repeated reminders. Individual aids can be toggled independently.
- **Local-first calendar**: IndexedDB is the UI source of truth; SQLite backs the Agent/sync. Local viewing/editing still works when the backend is down.
- **Travel orchestration**: 12306 trains, weather, metro, flights and Amap navigation, with multi-day date expressions.
- **Multi-turn context**: follow-ups such as "改成高铁", "后天的" and "晚上出发的" inherit compatible trip slots; missing event date/time is requested separately and writes still require confirmation.
- **Runtime resilience**: audio watchdog, backend process watchdog, multi-window session/event sync, parallel TTS prefetch.

## Quick start

Requirements: Python 3.12, Node.js 22+, ffmpeg.

```powershell
# backend
cd calendar_backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn main:app --host 127.0.0.1 --port 8000

# frontend (another terminal)
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173/ ; API docs: http://127.0.0.1:8000/docs .

Electron desktop:

```powershell
cd frontend
npm run build
npm run electron     # development; production preview uses the packaged 声行.exe
```

Copy `calendar_backend/.env.example` to `.env` and fill only the services you use. `ASR_BACKEND` defaults to `whisper` (local faster-whisper) and falls back to `vosk`; `LLM_PROVIDER` supports `zhipu` (default), `deepseek` and `qwen`. edge-tts is the primary TTS and does not require an API key.

## Keyboard & voice quick reference

The exact active global hotkey is shown in the tray tooltip and in **Project Intro → 常用快捷键与语音指令**. The first candidate is `Ctrl+Alt+H`; if occupied it falls back through `Ctrl+Shift+H`, `Alt+H`, `Win+H`, `Ctrl+Alt+Shift+H`.

| Scope / condition | Key | Action |
| --- | --- | --- |
| Global | active hotkey | Show/hide the pet |
| Pet menu open | `Esc` | Close the pet context menu without clicking the pet first, even while another window has focus (detected by the main process only while the menu is open). Left-clicking outside the menu, including another window, also closes it |
| Corresponding input focused | `Enter` | Send chat message / run search / query flight status |
| Search focused; some dialogs | `Esc` | Clear/close search; recognition and conflict confirmations allow Esc to cancel. Batch-progress dialogs disable Esc and click-outside dismissal and require a button action |
| Care mode, message replay enabled, chat page, no input focused | `←` / `J`, `→` / `K` | Replay previous / next assistant message |
| Same as above | `Esc` / `Space` | Stop playback |
| "Where am I" enabled, no input focused | `F1` | Announce current page and today's event count |

Pet mouse actions: right-click the avatar to open the menu, and right-click the avatar again while it is open to close it; double-click to start a voice turn; single-click during playback/recording to cancel; drag with the left button to move.

Reader voice commands (while reading): "继续 / 接着 / 下一段" for more points (up to two supplements), "再读一遍 / 重读" to repeat, and "不念了 / 停止 / 闭嘴" to stop.

### Offline boundary and optional Qwen router

Without a configured cloud key, or after a first-round cloud failure before any tool has run, deterministic fallback can query local events and create an event after all required slots are supplied and the write is confirmed. Weather parsing is deterministic, but live weather still requires its web service. Travel booking data, navigation, web summaries, computer control and open-domain chat are not part of this offline event workflow.

The Qwen + LoRA local router is disabled by default. Set `SHENGXING_LOCAL_ROUTER_ENABLED=1` only with a compatible local OpenAI endpoint (default `http://127.0.0.1:8001/v1`). It may propose a read-only tool on the first turn of a new session; writes, timeouts and invalid parameters fall back to the cloud/rule path. See `SHENGXING_LOCAL_ROUTER_URL`, `SHENGXING_LOCAL_ROUTER_MODEL`, `SHENGXING_LOCAL_ROUTER_TIMEOUT`, and `GET /api/stats/local-router/health`. Model/adapter files are not bundled; accuracy is measured separately on held-out data.

## Documentation map

- [README.md](README.md) — features, exact shortcuts, configuration, startup and structure (authoritative).
- [项目解说文稿.md](项目解说文稿.md) — presentation script and architecture overview.
- `Day1`–`Day5` design documents — historical implementation records; current behavior should be checked against source and README.
- `实现文档_本地优先架构改造.md` — local-first migration details.
- `压力测试清单_可执行.md` — executable stress/acceptance checklist.

## License / originality

Student extracurricular academic work. Code and documentation are maintained by the team; third-party libraries are listed in the dependency manifests.
