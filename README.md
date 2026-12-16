# Lucid

> **Spotlight-style desktop AI agent for Windows.** Press `Ctrl+Alt+J`, type what you want, and let Claude see your screen, click, type, and scroll until the job is done. Open source, MIT licensed, API-key-or-Claude-Code-CLI.

![Lucid demo](docs/demo.gif)

![Lucid overlay](docs/hero.png)

---

## What Lucid does

Lucid is an always-on tray app that turns your whole desktop into a workspace for a vision LLM. No app-specific integrations, no sign-in flows. Every running program, every file dialog, every browser tab - the model sees what you see and operates the mouse and keyboard directly.

Three modes, one prompt bar (Ctrl+1/2/3 to switch, or Tab to cycle):

| Mode | What it does | When to use |
| --- | --- | --- |
| **Answer** | Vision Q&A over the current screen. No actions, just text. | "What's this error?", "Write a formula for column D", "Summarise this PDF." |
| **Teach** | Record a task once with mouse + keyboard, save as a **named workflow** with variables. Every replay re-plans against the live screen. | Invoice creation, data entry, anything repetitive. |
| **Execute** | Full autonomy: Claude drives the desktop. 16+ native actions - click, type, drag, focus window, open app by name, click by label, file-dialog paste, screenshot to clipboard, shell peek, captcha solver. Optional extras register 8 Playwright browser actions and MCP-bridged tools, but in 0.8.1 the Execute loop cannot call them yet (see below). | "Open Gmail and send X to Y", "Find all PDFs and zip them", "Open Excel and fill these rows". |

---

## Quick start

### 1. Install

```powershell
git clone https://github.com/ertugrulakben/lucid
cd lucid
uv sync --all-extras
```

`--all-extras` pulls every optional group, the PyTorch-based `omniparser` and `ocr` included. For a lighter install, run this instead and name only the groups you need (`uv sync` removes the extras you leave out):

```powershell
uv sync --extra browser --extra mcp   # Playwright `browser_*` actions + MCP bridge
```

Browser actions need a one-time Chromium download, whichever install you chose:

```powershell
uv run python -m playwright install chromium
```

Voice mode needs the `voice` extra (`uv sync --extra voice`, also part of `--all-extras`) and a speech model downloaded once; see [docs/voice.md](docs/voice.md).

### 2. Configure

Copy the profile template and fill in your details:

```powershell
mkdir data
copy profile.example.yaml data\profile.yaml
notepad data\profile.yaml
```

Store your Anthropic API key once in the OS keyring (never in plain text):

```powershell
uv run lucid setup
```

Already keep your keys in a dotenv file? Set `secrets_env_file` in `data/settings.yaml` to its path: when the keyring and `LUCID_ANTHROPIC_API_KEY` are empty, Lucid reads `ANTHROPIC_API_KEY` from it, and nothing else (rename the variable with `secrets_env_names: {anthropic_api_key: MY_NAME}`).

Prefer zero API cost? Lucid also supports the Claude Code CLI as a backend - set `backend.mode: cli` in `data/settings.yaml` and every Answer/Teach request goes through your existing Claude subscription.

Using OpenAI instead? Set `backend.mode: openai`. The key comes from `LUCID_OPENAI_API_KEY` or, with `secrets_env_file`, from `OPENAI_API_KEY`; the model is `backend.openai_model` (default `gpt-6.1-terra`), and Claude model names elsewhere in the settings fall back to it. `uv run lucid doctor` checks the key and that the model is listed by `/v1/models`.

### 3. Run

```powershell
uv run lucid
```

A tray icon appears. Press **`Ctrl+Alt+J`** anywhere - the overlay pops up. Type what you want, pick a mode, hit Enter. The overlay docks to the top-right during Execute mode so you can watch progress while Claude works.

---

## Feature highlights

### Semantic actions, not pixel guessing
Claude prefers labelled interactions: `click_element "Send"`, `focus_window "Gmail"`, `file_dialog_paste "C:\path\to.pdf"`. Pixel clicks are a last-resort fallback, not the default. When the model insists on a coordinate, Lucid's retry guard catches same-bucket repeats (±30 px) and nudges it to a different strategy.

### Instant commands
"Scroll down", "new tab", "copy", "open notepad": when the whole request is a phrase like these, Lucid carries it out directly, with no model call (and, from a terminal with `lucid do`, no screenshot and no API key). English and Turkish are built in, `again` repeats the last one, and everything else goes to the model as before.

```powershell
lucid do "scroll down 5"
lucid do "yeni sekme aç"
lucid do --list        # one example per command
```

Before sending keys Lucid hands the focus back to the window you were using and refuses if it cannot tell which one that is. Each command passes the same safety check as a model-planned action, and in the overlay and `lucid exec` a workflow you saved under the same words still comes first. Details and the full phrase table: [docs/instant-commands.md](docs/instant-commands.md).

### Dry run
See what Lucid would do before it does it. `lucid exec --dry-run "..."` asks the model for its plan (one model call, with the usual screenshot), reports the first step and stops; `lucid do --dry-run "..."` does the same for an instant command. Nothing is sent to the desktop, and no journal session or proof screenshot is written. `executor.dry_run: true` makes it the default for every run until you switch it off.

### Step timings
Every recorded step notes where its time went: waiting for the model, the safety check, the action itself, and observing the result. `lucid timings` prints the latest run step by step, with the total, share, median and 95th percentile per phase, so "why was that slow" gets a measured answer.

### Voice mode (optional extra)
Talk instead of typing. Turn listening on with the microphone button or `Ctrl+Alt+Space`; every sentence is turned into text on your computer when you pause and sent without Enter (Execute mode waits for Enter, see below), and the chat shows what was heard. Say "stop" to stop the running task, or a new sentence to change course; press Esc twice to stop listening and the task together. Short replies are read aloud with the Windows voices. Push-to-talk (`voice.mode: push_to_talk`) is the second mode: hold the button, the text lands in the prompt, Enter sends it. Off by default (`voice.enabled`).

- **Privacy.** While listening is on, every sentence the microphone picks up is turned into text and sent to the selected model, like a typed prompt: turn it off in meetings or when someone else is talking. No audio is recorded: speech stays in memory until it is text and is never written to disk or the log.
- **Room audio.** A voice from a speaker or the next desk can be heard as a command. In Execute mode spoken sentences wait for Enter (`voice.auto_send_execute: false`), and a confirmation cannot be given by voice (`voice.confirm_by_voice: false`).

Setup, settings and limits: [docs/voice.md](docs/voice.md).

### Native screenshot to clipboard
Forget `PrintScreen`/`Win+Shift+S` dances. `screenshot_to_clipboard` captures the screen (or a specific monitor, or a region) directly into the Windows clipboard as a DIB. Paste it into Photoshop, Word, Outlook, any app that accepts an image - zero UI flicker.

### Shell peek
Need to know "where is this file" or "is this process running"? `run_shell` executes a short read-only command (`dir`, `Get-Process`, `where.exe`) in 10 s with a destructive-pattern denylist. No need to open a terminal.

### Named workflows with variables
Teach once, parameterise forever.

```powershell
# Ctrl+Alt+J, then Ctrl+2 (Teach): record an invoice flow once
# ...do the task manually...
# Workflow saved as "create_invoice" with {{customer}}, {{amount}}, {{date}}

lucid run create_invoice --var customer="Acme Inc." --var amount="1250"
```

Workflows live in `data/workflows/` as JSON. Each replay re-plans the steps against the live screen via semantic intent, so UI drift (new theme, resized window) doesn't break them.

### Scheduled tasks
Cron, intervals, one-shot, relative delays - all native, no external scheduler.

```powershell
lucid schedule add --slug morning_report --cron "0 9 * * 1-5" --prompt "Open Gmail and summarise unread"
lucid schedule add --slug btc_signal --every 2h --prompt "..." --resilient
lucid schedule add --slug remind_me --in 30m --prompt "Write a Slack note to the team"
```

When a task finishes, Lucid raises a Windows toast (success, timeout, or failure with exit code). Scheduler survives tray restart.

### Reference image attachments
Paste a screenshot with `Ctrl+V` or click `📎 Attach image`. Claude sees your reference when planning. "Make my presentation look like this" - drop the image, describe the goal.

### Long-task resilient mode
Complex multi-step jobs get `--resilient`: a 600 s timeout instead of 180 s, a 200-step budget instead of 50, and a `LONG-TASK MODE` prefix that tells Claude to complete every sub-goal before it stops. Combined with scheduler: kernel-level wall-clock kill as backstop.

### User profile (no hardcoded data)
Lucid reads `data/profile.yaml` for who-you-are context - name, email, default browser, frequent folders, signature block, knowledge-source pointers. Nothing committed to git. A new user clones the repo, copies `profile.example.yaml`, and Lucid personalises itself without a single code change.

### Memory that learns from use
SQLite store under `data/memory.db` records three kinds of fact:
- **Facts**: "Gmail compose uses Ctrl+Shift+A for attach"
- **Files**: recently accessed paths with tags
- **Task patterns**: 1-sentence summaries of successful runs

Each new task retrieves the BM25-top-K relevant patterns and injects them as context. Lucid gets smarter per user, per day.

### Captcha solver (user-authorised)
For captchas on accounts you own: detect reCAPTCHA v2 / Cloudflare Turnstile and other captcha elements in the accessibility tree, click the reCAPTCHA checkbox or focus the Turnstile frame, and leave image and audio challenges to you (solving them automatically is not implemented yet). Rate-limited (10/h default), on by default (`captcha.enabled`), disabled for scheduled tasks.

### Discoverable UI
The overlay has toolbar buttons for one-click access to the features users keep asking "where is X":
- `📎 Attach image`
- `💾 Workflows` (lists named workflows, click to run)
- `🕘 Scheduled tasks` (lists, run-now, open JSON)
- `📜 Actions` (toggle dock panel showing the last 10 Execute actions with timestamps - handy for demos and debugging)
- `🎞 Steps` (Step Gallery - see below)
- `🧠 Thoughts` (ThoughtChain - see below)

### 🎞 Step Gallery
Every Execute run is journalled to `data/journals/<session>/`: a pair of WebP thumbnails (before + after) per tool call plus a one-line JSON record. Toggle `🎞 Steps` in the overlay to see the live grid - three columns of cards, each clickable to open a detail dialog with the full before/after pair, the raw tool params, and the outcome text. Old sessions are pruned automatically (`settings.journal.max_sessions`, default 30). Perfect for debugging "what did Lucid actually do at step 7?" and for showing real footage of a run.

### 🧠 ThoughtChain
The model's narration and its tool-use plans land in a dedicated panel so you can read what Lucid is *thinking* without it cluttering the result pane. Streaming text appears live; every action gets a structured `🛠 plan: <action> <params>` line. Bounded history (default 200 entries) keeps the panel light during long runs.

### Cursor Halo
A tiny coloured ring flashes at the click point the moment Lucid fires a coordinate action - blue for left click, orange for right click, purple for double click, green for drag, pink for type/key. 450 ms fade, click-through, multi-monitor aware. Off in `settings.overlay.cursor_halo: false` if you don't want it during screencasts.

### Browser actions (Playwright, optional extra)
With the `browser` extra installed, Lucid registers eight DOM-level actions for web work (they show up in `lucid actions list`); with `settings.browser.enabled: true` the Execute system prompt names them as well. **Not available to the model in 0.8.1:** the `computer` tool it plans with offers a fixed action list without them, and the Execute loop answers a `browser_*` call with `unsupported action`.

| Action | What it does |
| --- | --- |
| `browser_launch` | Boot a shared Chromium context (headless or headed). |
| `browser_goto` | Navigate to a URL (`wait_until` configurable). |
| `browser_click_selector` | Click the first element matching a CSS/text selector. |
| `browser_fill` | Fill an `<input>`/`<textarea>` with text. |
| `browser_press` | Send a single key (Enter, Tab, ArrowDown, …). |
| `browser_wait_for` | Wait until a selector reaches a given state. |
| `browser_screenshot` | Save a PNG to `data/screenshots/`. |
| `browser_close` | Tear the runtime down. |

One shared Chromium context per Execute run; `ExecuteMode.reset()` and the tray's quit handler always close it cleanly.

### MCP bridge (Model Context Protocol, optional extra)
With the `mcp` extra installed and `settings.mcp.enabled: true`, the tray app spawns every enabled server listed in `data/mcp_servers.yaml` as a stdio subprocess and registers each advertised tool as a Lucid action named `mcp_<server>_<tool>`. The Execute system prompt lists these names, but **in 0.8.1 the model cannot call them**: they are not in the `computer` tool's action list, and the Execute loop does not dispatch them. Copy `mcp_servers.example.yaml` → `data/mcp_servers.yaml` and edit:

```yaml
servers:
  - name: filesystem
    command: npx
    args: ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/you/Documents"]
    enabled: true
  - name: tavily
    command: npx
    args: ["-y", "mcp-tavily"]
    env:
      TAVILY_API_KEY: "${TAVILY_API_KEY}"
    enabled: false
```

`${ENV_VAR}` is expanded at load time from your process environment; missing variables expand to an empty string so a leaked placeholder never ends up in the subprocess.

### Safety
- Password fields auto-detected; screenshots suppressed for blacklisted window titles.
- Destructive commands in typed text (`rm -rf`, `del /q`, `format C:`, `DROP TABLE`, `DELETE FROM`), Ctrl+Shift+Delete / Ctrl+Alt+Delete and typing into a password field trigger a modal - **Deny / Allow / Always this session**.
- `Ctrl+Shift+K` kill switch stops the loop within 500 ms.
- Voice mode cannot confirm a risky action unless `voice.confirm_by_voice` is on, and then only once; a spoken "no" or "stop" always denies. Spoken Execute requests wait for Enter unless `voice.auto_send_execute` is on.
- Dry run (`--dry-run`, `executor.dry_run`) reports actions without sending them.
- `open_app` starts only apps and folders from a fixed table plus your own `apps` setting, never a command line.
- `auto_undo_on_stop` (off by default) sends Ctrl+Z once to the foreground window when you stop a running Execute task with the Stop button or Esc twice (while voice listening is on). A spoken stop never undoes, and nothing is sent when no task is running. With the Stop button, if Lucid's own window is in front the undo is skipped; Esc twice, while voice listening is on, is the way that always works. Without voice listening the Stop button is the only way, and it skips the undo when Lucid's own window is in front.
- Scheduled tasks pass through the same safety stack; destructive prompts are auto-denied in headless context by default.

---

## CLI surface

```
lucid                               # tray + hotkey (default)
lucid exec "<task>"                 # headless Execute, exit 0/1/2/124
lucid exec --resilient "..."        # long-task mode: 600 s + 200 steps budget
lucid exec --image ref.png "..."    # with a reference image
lucid exec --template send_gmail --var to=x@y.com --var subject="Hi"
lucid exec --dry-run "..."          # preview the first planned step, send nothing

lucid do "<command>"                # instant command, no model call; exit 0/1/2
lucid do --list [--locale en|tr]    # phrases Lucid understands
lucid do --dry-run "close tab"      # say what would be sent
lucid do --window "Chrome" "new tab"
lucid timings [session] [--list]    # where each step of a run spent its time

# Teach recordings start in the overlay: Ctrl+Alt+J, then Ctrl+2
lucid run <slug> [--var k=v]        # replay a named workflow
lucid workflows                     # list saved workflows
lucid forget <slug> [--delete-file] # unregister a workflow; --delete-file also removes its JSON

lucid schedule add --cron "..." --prompt "..."
lucid schedule add --every 30m --prompt "..."
lucid schedule add --at  2026-05-01T09:00 --prompt "..."
lucid schedule add --in  15m --prompt "..."
lucid schedule list / remove / enable / disable / run <slug>

lucid replay <workflow.json>        # low-level semantic replay
lucid status                        # tray state + counts
lucid setup                         # (re-)store API key in keyring
```

---

## Settings

`data/settings.yaml` - generated on first run, hand-editable:

```yaml
hotkey: "ctrl+alt+j"
provider: "anthropic"
model: "claude-sonnet-5-5"        # Answer ("claude-opus-5-5" for harder questions)
execute_model: "claude-sonnet-5-5" # Execute
capture_a11y: true
auto_undo_on_stop: false          # Ctrl+Z when you stop an Execute task (see Safety)
secrets_env_file: ""              # dotenv file to read a missing API key from (only that variable)

backend:
  mode: "api"                      # or "cli" (uses your Claude Code subscription), "lm_studio", "openai"
  openai_model: "gpt-6.1-terra"    # used when mode is "openai"
  openai_reasoning_effort: "none"  # "none" answers at once; "low" / "medium" think first

safety:
  destructive_confirm: true
  kill_switch_hotkey: "ctrl+shift+k"
  pause_seconds: 0.1

executor:
  retry_max_attempts: 3
  step_timeout_seconds: 30
  dry_run: false                   # true: report every action, send nothing

instant:
  enabled: true                    # short commands run without a model call
  repeat_window_seconds: 15        # how long "again" remembers the last one
  scroll_notches: 3                # default amount for "scroll down"

apps: {}                           # extra names for "open <name>" / open_app

memory:
  enabled: true
  auto_fact_extract: false         # opt-in; defaults to off for privacy

captcha:
  enabled: true
  max_per_hour: 10

ocr:
  enabled: false                   # needs the ocr extra (see Install)

journal:
  enabled: true                    # Step Gallery on/off
  max_sessions: 30                 # oldest sessions pruned automatically
  thumb_width: 480                 # WebP thumbnail width in px
  webp_quality: 70
  record_text: false               # typed text is stored masked (length only)
  retention_hours: 0               # 0 = keep until max_sessions

overlay:
  opacity: 0.78
  dock_corner: "top-right"
  show_thoughts: true              # ThoughtChain panel button default
  thought_history: 200             # entries kept in the panel deque
  cursor_halo: true                # click feedback flash
  halo_duration_ms: 450
  halo_radius_px: 48

voice:                             # needs the voice extra (docs/voice.md)
  enabled: false
  mode: "continuous"               # or "push_to_talk"
  toggle_hotkey: "ctrl+alt+space"
  language: ""                     # UI language; "tr,en" if you speak both
  model: "small"                   # or "medium" (more accurate, slower)
  device: "cpu"                    # "cuda" on an NVIDIA card: voice-cuda extra (docs/voice.md)
  speak_replies: true
  auto_send_execute: false         # Execute: spoken sentences wait for Enter
  confirm_by_voice: false          # confirmations need a click or key

browser:                           # needs the browser extra (see Install)
  enabled: false
  headless: false
  viewport_width: 1280
  viewport_height: 800
  default_timeout_ms: 8000

mcp:                               # needs the mcp extra (see Install)
  enabled: false
  servers_file: "data/mcp_servers.yaml"
  call_timeout_seconds: 30
  initialize_timeout_seconds: 15
```

`data/profile.yaml` - who you are, never committed:

```yaml
name: "Your Name"
email: "you@example.com"
default_browser: "chrome"
frequent_folders:
  - "C:\\Users\\you\\Documents"
pinned_apps: ["chrome", "excel", "word"]
notes:
  - "Don't close my existing tabs"
knowledge_sources:
  - name: "Internal Wiki"
    path: "C:\\wiki"
```

---

## Architecture

```
ui/
  ├ overlay             Spotlight frameless overlay (PySide6, LGPL)
  ├ prompt_bar          input + mode picker + attachment bar + action log
  ├ step_gallery        Step Gallery panel + detail dialog
  ├ thought_chain       ThoughtChain bounded-deque viewer
  ├ voice_input         voice mode controller (listening, push-to-talk, replies)
  └ cursor_halo         click-through halo flash widget
agent/
  ├ answer_mode         vision Q&A, streaming, no actions
  ├ teach_mode          recorder → LLM summary → named workflow JSON
  └ execute_mode        plan-act loop with tool_use streaming + retry guard
                        emits [step] / [thought] / [halo] stream prefixes
executor/
  ├ actions             16+ native actions (click_element, file_dialog_paste, …)
  ├ retry               fingerprint + near-dup + loop detector
  ├ verify              focus + observable-change check after each action
  ├ file_dialog         Win32 #32770 dialog automation (file-name field + paste path)
  ├ safety              destructive-action modal + kill switch
  └ ocr                 EasyOCR fallback (optional extra)
actions/
  ├ registry            entry-point + user-plugin discovery, dispatch
  ├ builtin/            5 desktop automation primitives
  └ browser/            8 Playwright DOM actions (optional extra)
capture/                mss screenshot + UIA a11y tree + window enum
llm/                    provider abstract + anthropic_client + streaming
backend/                api (direct SDK) + cli (Claude Code subprocess)
scheduler/              cron/every/at/in + kernel-kill buffer + toast callback
memory/                 SQLite (facts / files / task_patterns)
journal/                per-session WebP + JSONL store for Step Gallery
mcp/                    optional bridge: stdio MCP servers → Lucid actions
voice/                  optional: microphone, sentence detection, local speech-to-text, spoken replies
recorder/               pynput-based event recorder + workflow JSON
replayer/               semantic replay via live screen re-planning
templates/              7 ship-in workflows (send_gmail, excel_new_sheet, …)
config/                 pydantic + YAML settings + keyring + profile loader
```

Everything persistent lives under `data/` at the repo root (portable - no `%APPDATA%` leak). `data/` is git-ignored.

---

## Contributing

PRs welcome. Before sending:

```powershell
uv sync --extra dev --extra mcp --extra browser
uv run pytest -q                   # 690+ tests, should be green
uv run ruff check .                # lint
uv run mypy src                    # types (blocking in CI)
uv run pre-commit run --all-files  # lint + format + spelling
```

File issues at https://github.com/ertugrulakben/lucid/issues - please include `lucid --version`, OS build, and `data/logs/lucid.log` tail.

---

## License

MIT - see [LICENSE](LICENSE). Do what you want, but if you ship a fork, credit `Lucid Contributors`.
