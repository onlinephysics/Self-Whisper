# Self-Whisper

**Real-Time Windows Speech-to-Text Dictation powered by Gemini Live & Google AI Studio API.**

Self-Whisper is a background speech-to-text dictation application for Windows that types live into any active application:
- **Chat apps**: WhatsApp Desktop & Web, Discord, Messenger, Telegram, Slack
- **Productivity & Office**: Microsoft Word, Excel, PowerPoint, OneNote, Notepad, VS Code
- **Browsers & Anywhere**: Chrome, Edge, Firefox, Brave, text fields, and web forms

Only one copy runs at a time: launching it again just brings the running app forward.

---

## Key Features

1. **Powered by Gemini Transcribe 1** — pick a **Setup preset**, a **Preview model**, and an **Output model** (Settings → Connection):
   - **Setup presets** are one-click preview/output pairs for Gemini 3.5 (`gemini-3.5-transcribe-live` / `gemini-3.5-transcribe`) and Gemini Transcribe 1 (`gemini-transcribe-live-1` / `gemini-transcribe-1`), in Live, Batch, or Mix form. Choosing **Custom** — or typing/changing either model yourself — keeps your manual pair.
   - **Preview model** (live leg, `(none)` allowed): streams 16 kHz 16-bit linear PCM audio in real-time to Google AI Studio's Gemini Live API — text types into your app as you speak. `gemini-transcribe-live-1` is the current live model; `gemini-3.5-transcribe-live` and conversational `gemini-2.0-flash` remain selectable.
   - **Output model** (batch leg, `(none)` allowed): the non-streaming twin — records first, then transcribes the whole clip in one request when you stop (no live typing, but no stream to drop).
   - **Mode is derived from the pair** (there is no separate engine picker): both models set = **Mix** (dimmed live preview while you speak — provisional, shown in the preview bubble — then the batch transcript replaces it at full opacity on stop; if the batch call hears nothing or fails, the live preview text is kept; costs one stream + one request per dictation), preview only = **Live** (live text is final; a legacy batch fallback still rescues an empty stream at runtime), output only = **Batch**, and neither set cannot be saved.
   - **Tone changer**: optionally rewrites the finished dictation as Professional, Humanizer, Casual, or Concise (Settings → Connection, using the Rewrite model). When the Rewrite pass is also on, tone and rewrite run as **one combined post-pass call** for a short delay per dictation, not two.
   - Both model families use native `languageCodes` + `customVocabulary` speech biasing and SMART/VERBATIM transcription modes; live dictation under SMART correction correctly replaces (not appends) each cumulative finalized transcript. Long batch clips (over ~15 MB of WAV) upload via the Files API instead of one giant inline request, and are deleted right after transcription.

2. **Specialized for Bangla (বাংলা) & English**:
   - Primary focus on **Bangla (বাংলা লিপি)** phonetics and vocabulary.
   - Flawless **code-switching ("Banglish")**: comfortably speak sentences mixing Bangla and English (e.g., *"আমি কালকে Discord-এ মিটিং করব"* or *"WhatsApp-এ লিঙ্কটা পাঠাও"*).
   - Pick the language from the floating bar or the tray menu (`BN · EN`, `বাংলা`, `EN`, `AUTO`). Hindi/Devanagari output is explicitly forbidden in every mode.
   - **Custom Vocabulary**: add domain terms, proper nouns, or technical jargon in Settings → Language & Voice to guide accurate spelling.

3. **Built-in Auto-Correction & Punctuation Refinement** (cleanup controls live in Settings → Connection):
   - **Native correction** (built into the voice models): cleans up stutters, false starts, and filler sounds (*"uh"*, *"um"*, *"মানে"*); fixes minor grammar slips and phonetics; and inserts punctuation — Bengali daari (`।`), commas, question marks, and English capitalization. High/Normal use native SMART mode; Verbatim keeps exact words.
   - **Rewrite pass** (optional, Rewrite model): a second pass over the whole finalized phrase fixes language/script issues across the full sentence.
   - **Tone changer** (optional, Rewrite model): Professional / Humanizer / Casual / Concise polish after dictation. Rewrite + tone combine into one post-pass call when both are on.

4. **Bengali Unicode Injection**:
   - **Live typing** writes into the textbox as you speak and corrects words in place.
   - **Block paste** pastes once when you stop (best for complex যুক্তবর্ণ like ক্ষ, জ্ঞ, ঙ্ক in Electron/Office apps).

5. **Modern Windows 11 UI**:
   - **Floating bar**: draggable dark-mode pill with animated equalizer, vector mic icon, language badge, and optional **live transcript preview bubble** above the bar.
   - **System tray**: background icon with full menu (toggle, copy last dictation, checkable language focus, settings, exit).
   - **Settings**: tabbed dialog (Connection / Language & Voice / Microphone / Shortcuts / Logs) with Launch at Windows Startup, live mic device refresh, and searchable dictation history. The Connection tab holds the API key, setup preset + preview/output models, the mode summary, native correction, rewrite pass/model, and tone changer — most rows have a **(?)** help button explaining when you need them and what they cost.
   - **Logs tab**: searchable dictation history (double-click any item to copy) plus the full application log, so no console window is needed.

6. **Global Hotkeys (both always active — no mode to pick)**:
   - **Toggle**: press `Ctrl + Shift + Space` to start, press again to stop.
   - **Push-to-talk**: hold `F8` while speaking, release to stop. Releasing it can never cut off a toggle dictation.
   - Shortcuts are customizable with press-to-record buttons in Settings → Shortcuts.

7. **Auto-stop on silence (optional)**:
   - Settings → Microphone → "Auto-stop on silence" ends toggle dictations automatically after 1–3.5 s of silence (your choice). Off by default; never applies to push-to-talk.

8. **Secure API key storage**:
   - The key is kept in **Windows Credential Manager** (never in plain text). Falls back to the local config file only if no vault backend exists.

9. **Translator (optional)**:
   - Settings → Language & Voice → **Use Rewrite model also for translation**: off transcribes explicitly in the language you picked on the bar/tray (e.g. English words in Bengali script when Bangla is picked — no meaning change); on translates the whole phrase's meaning with the Rewrite model after dictation ends. Works only for specific single languages (**Bangla Only** or **English Only**); mixed modes skip translation.

---

## Quick Start

### Option A — Installer (recommended, no Python needed)
1. Double-click `build_installer.bat` (builds the app if needed, then the setup).
2. Run `installer-out\Self-Whisper-Setup-2.2.1.exe` — the wizard lets you choose
   the install folder, adds Start Menu shortcuts, and provides an uninstaller.
   No admin rights required.

### Option B — From source
Requirements: Windows 10/11 (64-bit), Python 3.10+, [uv](https://docs.astral.sh/uv/) (`pip install uv`), a Google AI Studio API key ([get one free](https://aistudio.google.com/app/apikey)).

```powershell
uv sync --locked --group dev
```

Double-click `run.bat` (windowless) or `run_debug.bat` (with console for troubleshooting).
Dependencies are pinned in `uv.lock` so every checkout and CI run resolves the exact same versions. Run the app with `uv run python -m self_whisper` or `self-whisper` (via `[project.scripts]`).

### Setting up your API Key
1. Click the gear on the floating bar, or right-click the tray icon → **Settings...**.
2. Paste your key (`AIzaSy...`) → **Test Connection** → **Save Settings**.
3. Speak: click any text field, press `Ctrl + Shift + Space`, talk, press again.

### Quitting
- Right-click the tray icon (in the taskbar corner or the `^` hidden-icons overflow) → **Exit / Quit Self-Whisper**, or
- Settings → **Quit App** (bottom-left, with confirmation).

---

## Dictation Flow

1. Click into any text field (WhatsApp, Discord, Word, Notepad...).
2. Press **`Ctrl + Shift + Space`** (or hold **`F8`**).
   - The bar glows red: listening.
3. Speak naturally in Bangla, English, or a mix.
4. Press the toggle again, release `F8`, or just go silent (if auto-stop is on).
   - The text is finalized into your active window, and saved in Settings → Logs.
   - With a Batch setup (preview model `(none)`, output model set, in Settings → Connection), nothing types live: the clip is transcribed in one request when you stop, then finalized the same way. With Mix (both preview and output set), the live preview types as you speak (dimmed in the bubble) and the batch transcript replaces it on stop. Any enabled Rewrite pass / Tone changer (also in Connection) then polishes the finalized phrase in one combined call before it lands.

---

## Configuration Reference

General settings live in `~/.self_whisper/config.json`. The API key lives in Windows Credential Manager.

| Setting | Default | Description |
| :--- | :--- | :--- |
| `preview_model` | `""` (`(none)`) | Live preview model (Settings → Connection): streams/types as you speak. Set via Setup preset or typed manually; `(none)` = Batch-only. Configs saved before this key existed migrate from `model`/`transcription_engine` (live/mix → the live model, batch → `(none)`) |
| `output_model` | `""` (`(none)`) | Batch output model (Settings → Connection): transcribes the whole clip on stop. Set via Setup preset or typed manually; `(none)` = Live-only (legacy `fallback_model` still rescues an empty stream at runtime). Migrates like `preview_model` (batch/mix → the batch model, live → `(none)` — storing the fallback here would wrongly turn legacy Live users into Mix) |
| `tone_mode` | `off` | Tone changer (Settings → Connection): `off`, `professional`, `humanizer`, `casual`, or `concise`. Polishes the finished dictation with the Rewrite model; combined with the rewrite pass into one call when both are on. Invalid saved values sanitize to `off` |
| `model` | `gemini-transcribe-live-1` | **Legacy mirror, kept for migration.** New setups use `preview_model`/`output_model`; on save this mirrors the live leg (or the batch leg in Batch-only). Saved `gemini-3.5-transcribe-live` / `gemini-3.5-transcribe` settings auto-migrate to the new models when deriving the preview/output pair |
| `transcription_engine` | `live` | **Legacy mirror, kept for migration.** The mode is now derived from the preview/output pair (both = `mix`, preview only = `live`, output only = `batch`); on save this mirrors the derived mode. Configs saved before this setting existed derive it from `model` (batch model → `batch`, else `live`) |
| `fallback_model` | `gemini-transcribe-1` | **Legacy mirror, kept for migration / runtime rescue.** REST model used when a live stream returns no text (live-only models reroute to `gemini-transcribe-1`); also the runtime fallback when neither preview nor output is set |
| `language_mode` | `bn_primary` | `bn_primary`, `bn_only`, `en_only`, `auto` |
| `correction_level` | `high` | Native correction (Settings → Connection): `high`, `normal`, `verbatim` |
| `rewrite_enabled` | `false` | Rewrite pass (Settings → Connection): rewrite the whole finalized phrase to fix language/script issues; combined with the tone changer into one call when both are on |
| `rewrite_model` | `gemini-3.5-flash-lite` | REST model used for the rewrite/tone/translator post-passes (refreshed via Test Connection) |
| `translator_enabled` | `false` | Use Rewrite model also for translation (off = explicit transcription in the selected script, no meaning change) |
| `hotkey_toggle` | `<ctrl>+<shift>+<space>` | Press to start/stop |
| `hotkey_push_to_talk` | `<f8>` | Hold to talk |
| `injection_mode` | `typewriter` | `typewriter` or `smart_paste` |
| `input_device_index` | `None` | Microphone index (`None` = Windows default) |
| `vad_enabled` | `false` | Auto-stop on silence |
| `vad_silence_ms` | `1800` | Silence duration for auto-stop |

### API Limits (also shown in Settings → Connection)

- **Gemini Transcribe Live 1** (live streaming): generous free-tier allowance — enough for a single user; sessions last up to 10 minutes.
- **Gemini Transcribe 1** (batch/fallback): free on the AI Studio tier; one request per dictation when a live stream fails.
- **Gemini 3.5 Flash Lite** (rewrite/tone/translate): 500 requests/day, 15/min, 250K tokens/min — pretty solid for a single user.
- Exact per-model RPM/TPM for your project lives in Google AI Studio's rate-limit view (Google no longer publishes a fixed per-model table).

---

## Project Structure

```
Self-Whisper/
├── src/self_whisper/
│   ├── app.py             # App coordinator (tray, hotkeys, streaming, injection)
│   ├── __main__.py        # `python -m self_whisper` entry point
│   ├── core/              # config, log_store, version
│   ├── audio/             # capture (16kHz PCM), vad, sound_effects
│   ├── transcription/     # Gemini Live WebSocket + REST fallback client
│   ├── input/             # hotkey_manager, hotkey_recorder, injector
│   ├── platform_win/      # single_instance guard, secure_store (Credential Manager)
│   └── ui/                # floating_hud, settings_dialog, tray_icon
├── tests/
│   └── test_verification.py # Automated test suite (47 tests)
├── pyproject.toml         # Project metadata + pinned dependency floors
├── uv.lock                # Exact locked versions (deterministic CI/builds)
├── SelfWhisper.spec       # PyInstaller recipe (windowless EXE)
├── build_exe.bat          # One-click EXE build (uv sync + pyinstaller)
├── run.bat                # Windowless launcher (`uv run ... -m self_whisper`)
└── run_debug.bat          # Console launcher for troubleshooting
```

CI runs the compile check + test suite on every push/PR (`.github/workflows/ci.yml`) using `uv sync --locked`.

---

## License
MIT License

Bengali UI text is set in Tiro Bangla (SIL Open Font License 1.1, © The Indigo Project Authors) — see `src/self_whisper/assets/fonts/OFL.txt`.
