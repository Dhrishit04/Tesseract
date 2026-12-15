<img src="assets/readme/hero.svg" alt="Tesseract: a rotating four-dimensional cube beside example requests being typed" width="100%">

A desktop assistant that works on your computer. You describe a task in the workspace, the model you chose (ChatGPT plan, Claude or OpenRouter) decides which actions to take, and Tesseract runs them (files, apps, browser, desktop apps, Office documents, Gmail and Google Calendar) while showing each step.

![Tauri](https://img.shields.io/badge/Tauri-2-24C8DB?style=flat-square&logo=tauri&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=111827)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Status](https://img.shields.io/badge/status-active%20development-64748B?style=flat-square)

<img src="assets/readme/capabilities.svg" alt="Works with files, apps, browser, desktop apps, Excel, Word, PowerPoint, Gmail, Calendar, voice, web pages and screenshots" width="100%">

<img src="assets/readme/demo.svg" alt="Illustrated chat turn: Tesseract reads two files, asks to write a file, is allowed, and replies" width="100%">

<sub>Illustration of a chat turn, not a recording of the app.</sub>

![Tesseract workspace after listing a folder](assets/screenshots/workspace-activity.png)

<sub>Screenshots are of the real app. The model replies in them come from the local OpenRouter mock in `sidecar/tests/e2e/mock_openrouter.py`, so they are simulated. The folder listing is a real tool run.</sub>

<img src="assets/readme/divider.svg" alt="" width="100%">

## Architecture

<img src="assets/readme/architecture.svg" alt="The React UI talks to the Python sidecar over HTTP and SSE on port 8765. The Tauri shell starts and stops the sidecar, which connects to ChatGPT, Claude and OpenRouter, skills and automation, the voice pipeline, and Gmail and Calendar" width="100%">

- `src/` is the React and TypeScript interface.
- `src-tauri/` is the native shell: tray, global shortcut, settings file, sidecar lifecycle.
- `sidecar/` is FastAPI: chat with tool calling, skills, voice, automation, model accounts and Google OAuth.

A chat turn streams server-sent events from `/chat/stream`: text (`content`), tool progress (`tool` with `running`, `done` or `error`, plus a screenshot preview when a tool returns one) and errors. The UI shows tool progress as an activity log under each answer, and **Stop** cancels the request.

Chats are saved in SQLite at `~/.tesseract/tesseract.db` and listed in the sidebar, where you can search, rename and delete them. Each chat remembers its own model.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Setup

<img src="assets/readme/setup.svg" alt="Setup in three steps: install, run the desktop app, connect a model" width="100%">

### Requirements

- Node.js 18 or later
- Rust stable
- Python 3.11 or later, with `uv` or `pip`
- Windows: WebView2 (ships with Windows 11)

### 1. Install

```powershell
npm install

cd sidecar
uv venv
uv pip install -e ".[google,automation]"
.\.venv\Scripts\python.exe -m playwright install chromium
cd ..
```

### 2. Run the desktop app

```powershell
npm run tauri dev
```

The app starts the sidecar itself, using `sidecar/.venv` when it exists. If something already answers on port 8765 (for example a sidecar you started by hand), it uses that instead. Closing the window keeps Tesseract in the tray; **Ctrl+Alt+P** shows or hides it from anywhere.

### 3. Connect a model

Open **Settings > Models & accounts** and connect at least one account (see [Models & accounts](#models--accounts)). **Settings > About** then shows which capabilities are ready on this computer. **Settings > Appearance** switches between Light, Dark and System themes.

![Settings](assets/screenshots/settings.png)

![Tesseract workspace in the dark theme](assets/screenshots/workspace-activity-dark.png)

### Run the UI in a browser

Useful for UI work. Start the sidecar, then Vite:

```powershell
cd sidecar; $env:PYTHONPATH = "$PWD"; .\.venv\Scripts\python.exe main.py
npm run dev   # http://localhost:1420
```

Settings, chat and voice fall back to plain HTTP calls when Tauri is not present. Startup-at-sign-in only appears inside the desktop app.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Models & accounts

**Settings > Models & accounts** has one card per provider. The workspace model picker lists only the providers you have connected, grouped by provider, and each chat remembers its own model. With nothing connected it shows **Connect a model**.

- **ChatGPT:** **Continue with ChatGPT** signs you in through your browser (OpenAI's sign-in for local apps) and uses your ChatGPT plan, so there is no API key and no per-token bill. One ChatGPT account at a time. **Sign out** removes the tokens here; **Use a different account** starts a fresh sign-in.
- **Claude (Anthropic):** paste an API key from [console.anthropic.com](https://console.anthropic.com/settings/keys).
- **OpenRouter:** paste a key from [openrouter.ai/keys](https://openrouter.ai/keys).

Saved keys show only their last four characters, with **Replace key** and **Remove**.

<img src="assets/readme/vault.svg" alt="ChatGPT tokens and API keys move into the encrypted vault, whose AES key sits in the OS credential store" width="100%">

Secrets (API keys, the ChatGPT tokens and the Google client secret) live in an encrypted vault, `~/.tesseract/secrets.enc`. Its AES key sits in the OS credential store (Windows Credential Manager, macOS Keychain). A key still in plain text in `settings.json` from an older version is moved into the vault on first start and blanked in the file; if it can't be moved, it stays where it was until the credential store works. Saving a key while the credential store is unavailable fails with a message instead of writing it in plain text.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Connecting Google (Gmail and Calendar)

1. In Google Cloud Console, create an OAuth client of type **Web application**.
2. Add `http://localhost:8765/oauth/callback` as an authorized redirect URI, and enable the Gmail API and Google Calendar API.
3. In **Settings > Google account**, paste the client ID and secret and choose **Connect Google account**. Sign-in opens in your browser; Settings updates when it finishes.

Tokens are stored in the encrypted vault (see [Models & accounts](#models--accounts)); token files from older versions are moved into it on first start. **Disconnect and revoke access** revokes the token with Google and deletes the stored tokens.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Voice

<img src="assets/readme/voice.svg" alt="A moving voice waveform above four stages: wake word, speech to text, your model and spoken reply" width="100%">

Voice is optional and needs extra packages:

```powershell
cd sidecar
uv pip install -e ".[voice]"
```

On an NVIDIA GPU, add `".[voice,voice-gpu]"` (a download of about 2 GB) and speech recognition runs many times faster.

**Settings > Voice** shows a **Download** button with a progress bar until the voice models are on this computer.

Speech runs on your computer with [openWakeWord](https://github.com/dscripka/openWakeWord), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [Piper](https://github.com/OHF-Voice/piper1-gpl), and needs no account. Models download to `~/.tesseract/models` the first time they're used. The wake word is "Hey Jarvis" until you train "Hi Tessa" with `tools/wakeword/train.py`. Say a request and Tesseract asks aloud before any change; answer in your own words, and for something that can't be undone you get a moment to say "stop". Turn on **Settings > Voice**, then use **Listen for wake word** or **Dictate** in the workspace toolbar. If the packages are missing, the toolbar shows **Set up voice** and the rest of the app works normally.

After answering, Tesseract keeps listening for a few seconds so you can carry on without the wake word (**Keep listening after answering**). Saying the wake word while it speaks stops it and lets you talk (**Stop talking when I say the wake word**). Both are on by default.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Automation

<img src="assets/readme/automation.svg" alt="Tesseract automating a Chromium window, desktop apps, Excel, and Word and PowerPoint" width="100%">

Automation is off by default. Turn it on in **Settings > Automation** to give the model these tools. It still asks before each change (see [Approvals](#approvals)):

- drive a separate Chromium window (Playwright), hidden or visible
- find any installed Windows app by name and open it, including Store apps
- read and operate desktop apps through Windows UI Automation: click, type, press shortcuts, scroll and wait. It works across screens, and can click a spot it saw in a screenshot. Before each action it checks that the intended window is in front, and stops if it can't bring it back. It never operates Tesseract's own window. When an app does not expose a control, Tesseract falls back to OCR (needs [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and the OCR setting). If both fail, it tells you what to do instead.
- work inside open Excel, Word and PowerPoint documents through installed Office: read, write and format cells, build real PivotTables and charts, edit and format text, add tables and change slides. It attaches to what you have open, keeps your unsaved changes, never closes anything, and saves only when it calls the save tool. Macros in files it opens stay off.
- read and edit Word, Excel and PowerPoint files without opening Office
- read WhatsApp Desktop on Windows: list your chats, and open one to read its latest messages. Opening a chat marks it read in WhatsApp, so Tesseract asks first.

The browser for web automation is a one-time download of about 170 MB; **Settings > Automation** offers it with a progress bar.

**Let the model see screenshots** in Settings > Automation is off by default. When it's on, Tesseract asks before each screenshot unless you chose **Always allow this**, and anything visible in it goes to your model provider. The model must support images.

Which files these tools reach depends on **Settings > Permissions** (see [Approvals](#approvals)).

<img src="assets/readme/divider.svg" alt="" width="100%">

## Greeting and memory

The first time you open Tesseract, a short sheet asks what to call you, has you connect a model, and offers Google. After that, each time the app opens it starts a new chat with a greeting the model writes on the spot. The greeting draws on the time of day, your profile, what Tesseract remembers, your last few chats and, if Google is connected, yesterday's to tomorrow's calendar and a few unread emails. It is one model call with no tools, so greeting you can never change anything. If the model fails, you see a quiet **Try again** instead of a canned hello.

When you tell Tesseract something worth keeping, it remembers it and shows **Remembered: ...** under its answer, with **Undo**. Remembering needs no approval because it only changes Tesseract's own notes. **Settings > Memory** lists what it knows, with search, edit, forget and **Forget everything**. Memories stay in `~/.tesseract/tesseract.db`, and the 20 most recently used go to your model with each chat. When the model searches memory, matches are ranked and word forms count, so "my sister's birthdays" finds "Sister Priya's birthday is on 4 May". Past 2,000 memories, the one unused for longest makes room.

**Check-ins.** With Google connected, Tesseract looks at your calendar and inbox every five minutes and tells you when a meeting moves or is cancelled, ten minutes before one starts, and when important unread mail has waited over a day. Notices appear in the window, or as a desktop notification when it's in the tray. This only reads, calls no model and sends nothing. Turn it off in **Settings > Profile**.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Extensions

**Extensions** in the sidebar adds tools in two ways.

- **MCP servers:** add a local program (stdio) or a remote server (streamable HTTP or SSE), turn servers on and off, and see each one's status and tools. **Suggested servers** (Notion, GitHub, Fetch, Time, Git) open the form filled in. A server's resources become two read-only tools (`list_resources`, `read_resource`), and its prompts become slash commands. Remote servers that need an account show **Sign in**, which opens the server's sign-in page in your browser. Tokens are kept in the encrypted vault. Tools marked read-only that also stay off the internet run freely; every other tool asks first, like the built-in ones, so a read-only fetch tool still asks before sending anything out. The model sees them as `mcp__<server>__<tool>`.
- **Plugins:** Claude Code plugins and marketplaces work here. Add a marketplace from a GitHub `owner/repo`, a git URL or a local folder, then install from it. Tesseract uses a plugin's skills (`SKILL.md`, which the model loads when a task fits), its MCP servers and its commands. Agents and hooks are listed as not supported: Claude Code's hooks run shell commands on its own coding-tool events, which Tesseract doesn't have.
- **Slash commands:** type `/` in the message box to pick a plugin command (`/<plugin>:<command>`) or an MCP prompt (`/mcp__<server>__<prompt>`). The text after the name fills the command's `$ARGUMENTS` (and `$1`, `$2`...). The chat shows what you typed; the model gets the command. A plugin that would start programs shows their exact commands and asks before installing.

The configuration uses Claude Code's keys (`mcpServers`, `disabledMcpServers`, `enabledPlugins`, `extraKnownMarketplaces`) in `~/.tesseract/extensions.json`. Plugins are kept under `~/.tesseract/plugins`, and stdio server output goes to `~/.tesseract/logs`. Adding from GitHub or a git URL needs Git installed. Environment variables and headers you give a server are kept in the encrypted vault, not in `extensions.json`; a file from an older version has them moved there the first time it is read.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Approvals

Tesseract reads freely (files, email, calendar, web pages, windows) but asks before it changes anything: writing a file, sending an email, creating or deleting an event, opening an app, clicking or typing. The chat shows a card with what it wants to do and three buttons: **Allow**, **Always allow this** and **Don't allow**. Sending an email and deleting an event are marked **Can't be undone**.

<img src="assets/readme/reach.svg" alt="Four file access levels widen from Working folder only to Entire device, while ~/.tesseract stays locked at every level" width="100%">

- You can also answer in your own words in the message box ("yes go ahead", "nah, wait"). Anything unclear counts as not allowed, and the model gets your words.
- A card nobody answers within 10 minutes counts as not allowed. Stopping the reply cancels it.
- **Settings > Permissions** sets how far the file, Office and open tools reach: **Entire device**, **Your user folders**, **Desktop, Documents and Downloads** or **Working folder only**. Tools can never use `~/.tesseract`, at any level. Clicking and typing in other apps is not limited by this setting, because those apps can open whatever your account can.
- The same page lists everything you chose **Always allow this** for, with **Revoke** buttons. The list is stored in `~/.tesseract/permissions.json`.
- Opening apps, files and links does not need automation turned on, but always asks first (unless always allowed).
- Tools from MCP servers and plugins follow the same rules.
- Voice can only read for now: a spoken request that needs a change is refused, and the model asks you to approve it in the chat window. Spoken approvals come with the voice update.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Development

```powershell
# Python tests (unit + HTTP integration, mocked OpenRouter)
cd sidecar; $env:PYTHONPATH = "$PWD"; .\.venv\Scripts\python.exe -m unittest discover -s tests

# End-to-end: built UI -> real sidecar -> mock OpenRouter, in Chromium
npm run build
cd sidecar; $env:TESSERACT_E2E = "1"; .\.venv\Scripts\python.exe -m unittest tests.e2e.test_workspace_e2e

# Rust
cargo clippy --manifest-path src-tauri/Cargo.toml --all-targets
cargo test --manifest-path src-tauri/Cargo.toml --lib

# Frontend type check and build
npm run build
```

The E2E test needs ports 1420, 18765 and 18799 free. To work on the UI without spending OpenRouter credits, run the mock (`python -m tests.e2e.mock_openrouter`) and start the sidecar with `OPENROUTER_BASE_URL=http://127.0.0.1:8799/v1`.

### API reference

With the sidecar running, FastAPI serves interactive API docs at <http://127.0.0.1:8765/docs> and the schema at `/openapi.json`.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Packaging

```powershell
.\sidecar\build.ps1   # PyInstaller; names the binary with the Rust target triple Tauri expects
npm run tauri build
```

Installers are written to `src-tauri/target/release/bundle/`. CI (`.github/workflows/ci.yml`) runs the tests on every push (the sidecar's on macOS too) and builds unsigned Windows and macOS bundles on `main`.

**Releases and updates.** Pushing a tag such as `v0.2.0` runs `.github/workflows/release.yml`, which builds the installers and a draft GitHub Release with `latest.json`. The app checks that file on launch and offers **Update and restart**. Before the first release:

1. Add the repository secret `TAURI_SIGNING_PRIVATE_KEY` with the contents of the updater key (`~/.tauri/tesseract.key`; its public half is in `tauri.conf.json`). Keep the private key safe: without it, installed copies can't be updated.
2. Optional: `WINDOWS_CERTIFICATE` (base64 of an Authenticode `.pfx`) and `WINDOWS_CERTIFICATE_PASSWORD` to sign the Windows installer, and the `APPLE_*` secrets listed in the workflow to sign and notarize on macOS. Without them the installers are unsigned and Windows SmartScreen warns on first run.
3. Set the same version in `tauri.conf.json`, `package.json` and `src-tauri/Cargo.toml`, then tag it.

The macOS build is for Apple silicon.

**Backup.** **Settings > Backup** saves chats, memories, settings, extensions and accounts to one `.tbak` file, encrypted whole with a password you choose, so the backup restores on another computer and is unreadable without it. Voice models and logs are left out. **Settings > Logs** shows the sidecar's log (`~/.tesseract/logs/sidecar.log`) and each MCP server's.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Configuration

Settings live in `~/.tesseract/settings.json` and are shared by the app and the sidecar. Secrets are not kept there (see [Models & accounts](#models--accounts)). See the in-app Privacy page for what is sent where.

<img src="assets/readme/divider.svg" alt="" width="100%">

## Project map

```text
Tesseract/
├── src/                 React interface (components, hooks, services)
├── src-tauri/           Tauri shell, settings and update commands, sidecar lifecycle
├── sidecar/             backup.py, checkins.py and downloads.py sit beside server.py
│   ├── llm/             Provider clients (ChatGPT, Claude, OpenRouter) and tool-calling loop
│   ├── auth/            Google and ChatGPT sign-in
│   ├── automation/      Web, desktop, Office and WhatsApp engines
│   ├── extensions/      MCP client, plugins, marketplaces and slash commands
│   ├── skills/          Tools the model can call (auto-discovered)
│   ├── voice/           Wake word, STT, TTS, pipeline
│   └── tests/           Unit, integration and E2E tests
├── assets/readme/       Animated SVGs used in this README
└── assets/screenshots/  Screenshots used in this README
```

<img src="assets/readme/divider.svg" alt="" width="100%">

## License

MIT is intended. A LICENSE file has not been added yet.
