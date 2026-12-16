# ShengXing (声行) — Voice-First Travel & Schedule Assistant

> Challenge Cup entry · runnable system. For the full Chinese documentation see [README.md](README.md).

ShengXing is a **Windows-only desktop** assistant built around an always-on-top pet called **XiaoBan**. When the microphone and models work, say **"小伴"** and ask it to manage events, check trains or flights, plan a trip, read the screen, or read a web page aloud. It is intended to reduce screen reading and manual input for blind or low-vision users, older adults, and anyone whose hands are busy; it is not a guarantee of hands-free independence for every task. Setup, recovery, system permissions and some confirmations may still require mouse or keyboard input.

**Current limits:** there is no mobile app. Train/flight schedules, reference prices, seat/availability details and optional flight status depend on the upstream provider, network and configured API keys; they are informational only. ShengXing opens official or third-party pages but **cannot book, pay, refund or guarantee a ticket**, and it does not invent live flight status when the provider is unavailable. Navigation opens a map page/route after location and map services respond; it is not continuous indoor or walking voice navigation. Every event create/update/delete requires confirmation of the specific target and values. Long-term memory can be written and recalled by the Agent, but there is no separate memory-management UI or expiry center. Local speech recognition requires the local backend on port 8000; only wake-word KWS is independent of that backend. Two Chinese synthesized-command WAV files were generated through Windows SAPI and transcribed with both Whisper small and Vosk on 2026-12-15, preserving the core wording; broader real-person, noise and multi-device evaluation remains the next validation stage.

## Need and competitive position

The National Bureau of Statistics reports **323.38 million people aged 60+ (23.0%)** and **223.65 million aged 65+ (15.9%)** at the end of 2025. A December 2026 SCIO white-paper release mentions **85 million people with disabilities** in China; this is **not** a count of visually impaired people. These macro figures provide public-demand context, not estimates of ShengXing's users, market size or outcomes. The next validation stage will use consented interviews, task trials and controlled comparisons with older and visually impaired participants.

The 15th Five-Year Plan outline calls for smarter travel and communities, digital applications in elderly care and disability assistance, “smart help for older people”, and information-exchange accessibility. The Accessible Environment Construction Law and State Council documents on older adults' digital access and “AI+” provide related direction, including voice assistance, content reading, care modes and trustworthy AI. Xi Jinping's 2026 instruction on aging calls for an age-friendly society. ShengXing is only a **scenario-level response**; it has not been incorporated into the plan, certified, selected for a government programme or officially endorsed.

Public materials available on 2026-12-15 show that Windows Narrator/Voice access, Apple VoiceOver, Android TalkBack, Be My AI, general assistants such as Doubao/Qwen/ChatGPT, and computer/browser agents including Copilot/ChatGPT Agent/Claude computer use already cover screen reading, voice control, visual question answering, calendars, browsers or desktop tasks and approval flows. Railway/CTRIP/map platforms own live inventory, payment, ticketing, refunds and routing. ShengXing therefore does **not** claim to be first, unique or a market blank. Its proposed distinction is the integrated adaptation of a Windows-local calendar, pet/clipboard entry points, confirmed writes, fixed allowlisted computer actions, travel information and assisted web/screen reading. General AI and agents may be stronger in open-domain reasoning, complex web tasks, planning and ecosystems. Comparative claims require same-device, same-task and same-user evaluation.

### Practical help and prerequisites

- **Older adults:** large-text/care mode, quick actions, message replay and repeated reminders can reduce menu searching and note-taking. Installation, permissions, configuration and recovery include guidance and keyboard fallback, with community trials planned for further improvement.
- **Visually impaired users:** voice queries, message replay, keyboard operation and assisted web/screen reading can supplement information access. Visual summaries may be wrong. ShengXing complements rather than replaces a screen reader; complex setup and confirmation can be completed with keyboard or screen-reader assistance, and focus/speech compatibility will continue to be evaluated.
- **General users:** voice entry may reduce typing, window switching and repeated queries or fixed application launches. It does not book or pay and does not guarantee third-party results; task time and steps will be measured in same-task comparisons.

Public source links and the full policy/competitor reference list are maintained in the Chinese README and the application materials under `声行申报材料_20261215`.

## Highlights

- **Offline wake model**: Sherpa-ONNX WASM KWS in the renderer; no backend ASR is needed for the model itself. The model, audio graph and stop-phrase path have regression coverage; performance depends on the microphone, noise and loading, and double-clicking the pet provides a fixed fallback entry.
- **Assisted voice flow**: VAD auto-stop → ASR → LLM/Agent or rule fallback → TTS → confirmed calendar write-back. It can reduce screen use and typing, but does not guarantee a fully hands-free path for every task.
- **Desktop pet**: transparent always-on-top window; transparent regions can pass clicks through while the avatar and menu remain interactive. Draggable, multi-expression, bubble text, tray and global hotkey.
- **Assisted web reading**: with the pet and clipboard listener running, copy a URL and say **"读一下"**; network, page accessibility and LLM configuration affect extraction and summarization. No need to speak a long URL.
- **Screen reading**: capture the current screen and, when the configured vision service is available, summarize it.
- **Page reader**: Readability extraction + optional LLM key points + spoken playback; voice commands include "继续", "再读一遍" and "不念了".
- **Care mode**: larger text, simplified home with two big actions, quick-action buttons, message replay, condition-enabled "where am I" context voice, and repeated reminders. Individual aids can be toggled independently. The operation-feedback switch controls UI/reply cue sounds only; it does not mute chat answer speech. Local reminder speech runs through the mounted main UI, so it is not independent of page/window lifetime.
- **Local-first calendar**: IndexedDB is the UI source of truth; SQLite backs the Agent/sync. Local viewing/editing still works when the backend is down, while voice recognition and Agent features require the backend.
- **Travel orchestration**: 12306 trains, weather, metro, flights and map-page navigation, with multi-day date expressions, subject to network, upstream availability, location permission and API keys. It can open booking/map pages, but does not purchase tickets or provide continuous navigation. The 6513 station/airport records are basic nodes, not live inventory or covered-city counts.
- **Confirmed writes and recovery choices**: create/update/delete require a one-time confirmation bound to the operation and its parameters. An empty local calendar with a non-empty backend backup prompts before restoration.
- **Optional local router**: disabled by default and not bundled with model weights. The existing 61-case set has been reused for development and checkpoint selection; its 45/61 (73.8%) first-tool-name agreement is an internal regression result, **not an independent final held-out or proof of superiority over general AI**.
- **Recovery mechanisms**: audio watchdog and backend process watchdog attempt recovery according to their policies, plus multi-window session/event sync and parallel TTS prefetch; recovery of every microphone, audio-service or device failure is not guaranteed.
- **Local metrics caveat**: request success rate means successful recorded requests divided by all records in `voice_metrics`; average latency and the seven-day trend/intent/method breakdown use successful records only. These are not ASR character accuracy, real-person wake rates or end-to-end task success rates, and they exclude text chats that do not write this metric.

## Quick start

Requirements: Python 3.12 and Node.js 22+. `imageio-ffmpeg` is included in the Python requirements and normally supplies ffmpeg for WebM/OGG and other decoded audio; 16 kHz/16-bit/mono WAV can use the built-in WAV path. A system ffmpeg is optional, or set `FFMPEG_BINARY` / `FFMPEG_PATH` for a custom binary.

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

For an installed app, the NSIS package never contains the developer's `.env` or real API keys. To enable cloud LLM, map or flight services, place your own settings in `%APPDATA%\声行\.env`, or in `.env` under the directory passed via `--user-data-dir`. Existing environment variables and `DB_PATH` take precedence; key values are not logged. Local schedules, wake-word KWS and local ASR do not require cloud keys, while optional online capabilities depend on your configuration.

The clipboard watcher reads clipboard text roughly every 1.5 seconds while the pet is running, filters for HTTP(S) URLs, and may write the first 60 characters of a detected URL to the local diagnostic log; it is not limited to moments when a URL is copied. Avoid copying sensitive URLs. Local reminder speech is triggered by the mounted main UI scanner, while the separate daily-briefing scheduler runs in the pet renderer; neither should be described as independent of all application windows. The optional Docker path serves the backend/web assets only, not the full Windows pet, microphone, SAPI or computer-control experience, and was not rebuilt or container-acceptance-tested during this documentation pass.

For `GET /api/stats/overview`, `this_week` means `event_date >= Monday of the current week` and does not exclude later/future dates; it is labelled "since Monday" in the UI. `this_month` uses the current `YYYY-MM` prefix.

For source development, copy `calendar_backend/.env.example` to `.env` and fill only the services you use. `ASR_BACKEND` defaults to `whisper` (local faster-whisper) and falls back to `vosk`; `LLM_PROVIDER` supports `zhipu` (default), `deepseek` and `qwen`. Code defaults are `glm-4-plus`, `deepseek-v4-flash` and `qwen4-max` respectively, subject to provider availability and your `*_MODEL` / account configuration. edge-tts is the primary online TTS path and does not require a user-supplied API key, but upstream availability is not guaranteed.

## Verification evidence and limits

Recorded results for this release line: backend full suite **624 passed** and backend highlights suite **636 passed** (different scopes, not additive); renderer **31 files / 346 tests passed**, including two hide/show hover-state regressions; Electron main-process **39/39 passed**. Nine offline regression groups passed. These numbers describe their respective suites, not user counts, feature counts or recognition accuracy.

Additional checks included isolated UI workflows, startup offline/online toast verification and packaged-artifact/runtime gates. In the startup test, eight automatic requests failed under simulated network disconnection while zero error toasts appeared; after recovery the requests returned successfully and zero toasts remained. Two Chinese synthesized-command WAVs were generated with Windows SAPI and transcribed by both Whisper small and Vosk with consistent core wording; numeric formatting, spaces and punctuation differed. No microphone or speaker was used. These are specified automated/file-sample checks, not real-person accuracy, user outcomes, long-run stability or a guarantee of live third-party data. The next stage expands real speech, physical disconnection, multi-device and target-user task samples.

The Windows NSIS output for the documentation-corrected build is `声行-Setup-1.0.0.exe` under the build output directory passed to electron-builder. On this machine it was installed at `D:\timeplay\ShengXing`; other machines use their actual chosen installation directory. The installer is unsigned unless a separate signing step is performed.

## Keyboard & voice quick reference

The exact active global hotkey is shown in the tray tooltip and in **Project Intro → 常用快捷键与语音指令**. The first candidate is `Ctrl+Alt+H`; if occupied it falls back through `Ctrl+Shift+H`, `Alt+H`, `Win+H`, `Ctrl+Alt+Shift+H`.

| Scope / condition | Key | Action |
| --- | --- | --- |
| Global | active hotkey | Show/hide the pet |
| Corresponding input focused | `Enter` | Send chat message / run search / query flight status |
| Care mode, message replay enabled, chat page, no input focused | `←` / `J`, `→` / `K` | Replay previous / next assistant message |
| Same as above | `Space` | Stop playback |
| "Where am I" enabled, focus outside `INPUT` / `TEXTAREA` | `F1` | Announce the current page; Home also reports today's event count and the large-agenda page reports its selected-date count. Not every page reports the today total |

Pet mouse actions: double-click to start a voice turn; single-click during playback/recording to cancel; drag with the left button to move. v9 fixes stale hover state after hide/show that left the window click-through and undraggable, and clears stale drag listeners after a lost mouse-up.

Reader voice commands (while reading): "继续 / 接着 / 下一段" for more points (up to two supplements), "再读一遍 / 重读" to repeat, and "不念了 / 停止 / 闭嘴" to stop.

## Documentation map

- [README.md](README.md) — features, exact shortcuts, configuration, startup and structure (authoritative).
- [项目解说文稿.md](项目解说文稿.md) — presentation script and architecture overview.
- `Day1`–`Day5` design documents — historical implementation records; current behavior should be checked against source and README.
- `实现文档_本地优先架构改造.md` — local-first migration details.
- `压力测试清单_可执行.md` — executable stress/acceptance checklist.

## License / originality

Student extracurricular academic work. The team defined requirements, participated in design and performed acceptance checks; AI-assisted coding, retrieval and writing were used during development and documentation. The team should disclose the scope of AI assistance as required by the school and competition, and remains responsible for verifying facts, data, authorship and submissions. Third-party libraries, models and assets are attributed through their dependency manifests or licenses. This statement is not a legal determination of absolute originality for every included asset, and AI assistance does not replace human signatures or evidence of contribution.
