# Changelog

All notable changes to Lucid are documented here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.8.5] - Unreleased

### Added

- `secrets_env_file` in `settings.yaml`: when neither the OS keyring nor
  `LUCID_ANTHROPIC_API_KEY` / `LUCID_OPENAI_API_KEY` holds a key, Lucid reads
  it from a dotenv file you already keep. Only the variable named for that key
  is read (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or the name set in
  `secrets_env_names`); the file is never written, and the value is not copied
  or logged. Lucid then finds its key however it was started.
- OpenAI provider: `backend.mode: openai` drives Answer, Teach and Execute
  through the OpenAI Chat Completions API (`backend.openai_model`, default
  `gpt-6.1-terra`). Requests use `max_completion_tokens` and
  `backend.openai_reasoning_effort` (default `none`); the `computer` tool is
  sent as a function, and the screenshot after each action is sent with the
  tool result. Claude model names in the settings fall back to
  `openai_model`. No extra dependency: it streams over httpx and verifies TLS
  against the operating system's certificate store. Rejected-key messages are
  shown without any part of the key. Choose it in the Settings window too.
- `lucid doctor` in `openai` mode checks the OpenAI key (same sources as the
  provider) and that every model Lucid will ask for is listed by
  `/v1/models`; a rejected key, an unlisted model or an unreachable server is
  a failure with a one-line fix. The listing costs no tokens.

## [0.8.4] - 2026-12-16

### Added

- In Execute, a plain left `click_element` presses the control through its
  own UI Automation pattern instead of moving the mouse: Invoke, then Toggle,
  SelectionItem, Expand (only while collapsed), the focus for a text field,
  and the control's named default action. A click on its centre is the
  fallback. The result names the pattern used (`invoked 'Save' (Invoke)`). An
  Invoke that has not returned after 2 seconds (a dialog it opened, for
  example) is reported as invoked and is not pressed again. Right, middle and
  double clicks by name stay mouse clicks, and instant commands and the
  registered action still click with the mouse.

### Changed

- The registered `focus_window` and `click_element` actions (the action
  registry behind `lucid actions list`) now find and focus windows by the
  rules instant commands follow. A window is found when the text starts a
  word of its title, never one of Lucid's own, and a focus Windows refuses is
  an error. A control is found only inside the target window, by its whole
  name (plus the optional role), and only when it is there once; it is not
  clicked when another window covers it. The Execute loop does not go through
  these actions.

### Fixed

- `focus_window` in Execute no longer shrinks a maximized window: only a
  minimized window is restored. It reports "focused" only once Windows shows
  the window in front; a focus Windows refuses is now
  `error: focus refused by Windows (<title>)` instead of a false success.
  The window is found by the rules of instant commands: the text has to start
  a word of the title ("it" no longer finds "GitHub"), the most recently used
  of several matches wins instead of the shortest title, and Lucid's own
  windows are never picked.

## [0.8.3] - 2026-12-16

### Fixed

- `lucid doctor` no longer reports "All checks passed" when the model check
  fails. A rejected API key (401 or 403), an unknown model or an unreachable
  API is now a failure: the summary says so, the exit code is 1, and the line
  ends with the one step that fixes it (for a rejected key: run `lucid setup`
  or set `LUCID_ANTHROPIC_API_KEY`).

### Changed

- New installs default to `claude-sonnet-5-5` for both Answer and Execute and
  `claude-haiku-5-5` for the verifier. An existing `settings.yaml` keeps the
  models written in it; set `model: "claude-opus-5-5"` for harder questions.
- Requests to Anthropic ask the model not to think before answering. Claude 5
  models think when the field is missing, which used up Lucid's small output
  limits. The spelling differs per model: `between_tools` for
  `claude-sonnet-5-5`, `disabled` for the other current models; for
  `claude-opus-5-5`, which only thinks adaptively, the field is left out.

## [0.8.2] - 2026-12-16

### Fixed

- `auto_undo_on_stop` works again: it was read from the `executor` section,
  where it does not exist, so it never took effect. It is read from the top
  level, where the setting lives, and is still off by default.
- When it is on, Ctrl+Z is sent once, and only when a running Execute task is
  stopped with the Stop button or Esc twice (while voice listening is on). A
  spoken stop never undoes, so room audio cannot edit your document; nothing is
  sent when no task is running or during an Answer; and nothing is sent when
  Lucid's own window is in front, which can happen after a click on the Stop
  button. Esc twice, while voice listening is on, is the way that always works;
  without voice listening the Stop button is the only way, and it skips the
  undo when Lucid's own window is in front.

## [0.8.1] - 2026-12-16

### Added

- Voice on an NVIDIA graphics card on Windows: the optional extra
  `lucid[voice-cuda]` installs NVIDIA's cuBLAS (with NVRTC, which it requires)
  as Python packages, and with `voice.device: cuda` Lucid puts their folders
  (and cuDNN's, if installed by hand) on its own `PATH` before the speech
  model loads. Nothing outside the Lucid
  process changes (no system `PATH`, no registry). `large-v3` with
  `compute_type: int8_float16` is the suggested setting for a card; see
  `docs/voice.md`. The defaults (`small`, `cpu`, `int8`) are unchanged.

### Fixed

- With `voice.device: cuda` and a card or CUDA library that cannot be used,
  the speech model is loaded on the processor with `int8` instead of failing
  on the first sentence. The log gets one line with the error name and the
  missing library file (no folder), and the status line says it once.

## [0.8.0] - 2026-12-16

### Added

- Voice mode (optional extra `lucid[voice]`, off by default with
  `voice.enabled: false`). Continuous listening is the default: the microphone
  button or `voice.toggle_hotkey` (`ctrl+alt+space`) turns the microphone on, each
  sentence is turned into text locally when you pause and sent to the active
  mode without Enter, and the chat shows it as `You (voice): ...`. Saying only
  "stop", "dur", "durdur" or "iptal" works like the Stop button; any other
  sentence replaces the running task, as a typed prompt does. Push-to-talk is
  the second mode (`voice.mode: push_to_talk`): hold the button, or `F9` in the
  prompt, and the text lands in the prompt for Enter. See `docs/voice.md`.
- Listening turns off with the button, the shortcut, Esc pressed twice within a
  second (which also stops the running task) or after
  `voice.idle_off_minutes` (10) without speech. While the microphone is open
  the button is highlighted and the tray icon carries a red dot. The double-Esc
  watch exists only while listening, reads Esc alone and never holds the key
  back from the focused window.
- Spoken replies: when the last prompt was spoken, the first two sentences of
  the reply are read aloud with the Windows voices through Qt's own
  text-to-speech (`voice.speak_replies`). The microphone is muted while Lucid
  speaks. Without a voice for the language, nothing is read and the status
  line says so.
- The microphone is opened with a five second limit: a driver that never
  answers is reported on the status line instead of freezing the overlay,
  and if it opens later it is closed at once.
- Speech-to-text runs locally with faster-whisper on the Systran `small`
  (default) or `medium` model. The model is opened from the local cache only;
  Lucid downloads it itself only with `voice.allow_download: true`. Sentences
  the model typically makes up from noise or silence are dropped.
  `voice.language` follows the UI language; `tr,en` lets people who speak both
  be understood without the model mistaking a short command for a third
  language.

### Security

- A confirmation dialog cannot be allowed by voice: audio from a speaker, a
  video or a meeting could say "yes". A spoken "no", "deny", "hayır" or a stop
  word denies it; with `voice.confirm_by_voice: true` a spoken "yes" allows the
  action once, never for the whole session.
- In Execute mode a spoken sentence waits in the prompt for Enter unless
  `voice.auto_send_execute` is on (off by default), so room audio cannot start
  an action that needs no confirmation.
- Speech is never written to disk, the log, the Step Gallery or a workflow; the
  log keeps durations and text lengths only. Every sentence heard while
  listening is sent to the model as prompt text; `docs/privacy.md` says so.

## [0.7.0] - 2026-12-15

### Security

- The screenshot blacklist works again on installs without `psutil`, which is
  not among Lucid's dependencies. The capture module imported `psutil`
  together with pywin32 and gave up on both when it was missing, so no active
  window was ever reported: windows on the blacklist (password managers,
  private browsing) were captured like any other, and the model got no
  "Active window" line. The process name is now read through the Windows API
  when `psutil` is absent.

### Added

- Instant commands. When the whole request is a known phrase ("scroll down",
  "new tab", "copy", "open notepad", "press ctrl+shift+t"), Lucid carries it
  out without a model call; `lucid do` needs no screenshot and no API key
  either. English and Turkish phrases are built in, matching ignores case and
  Turkish diacritics, and `again` / `a little more` repeat the last command.
  When the last instant command is not one to repeat, was refused, or fails
  when repeated, `again` is refused instead of being handed to the model,
  which never saw that command.
  A request that is not exactly one of the phrases goes to the model as
  before; `noinstant:` in front of a prompt and `instant.enabled: false` skip
  the lookup, and in the overlay and `lucid exec` so does a saved workflow of
  the same name. See `docs/instant-commands.md`.
- `lucid do "<command>"` runs one instant command from a terminal or a script
  and exits with 0 (ran), 1 (recognised, could not run) or 2 (not an instant
  command). `--list` prints the phrases, `--dry-run` reports without sending,
  `--window` brings a named window forward first, `--delay` waits before
  acting, `--json` prints one JSON object.
- Instant commands go to the window you were using, not to Lucid. If the
  overlay, or the terminal a `lucid do` / `lucid exec` command was typed into,
  has the focus, Lucid switches to the next ordinary window first and sends
  nothing when it cannot confirm the switch. A click is refused, and a scroll
  is moved onto the target window (or refused when another window covers its
  middle), while the pointer rests on Lucid's own window or, with `--window`,
  on any window but the one named. `click "<name>"` reads the whole target
  window and nothing else for the one control with exactly that name, and
  leaves the request to the model when there is none, more than one, or the
  window cannot be read in full; `switch to <name>` picks from the open
  windows by title.
- Dry run. `lucid exec --dry-run` and `executor.dry_run: true` make every
  action report what it would do instead of doing it. A model-planned run
  still asks the model once, then stops after its first planned step; a
  matched workflow reports how many steps it would replay. No journal
  session, proof screenshot or memory entry is written, stored sessions are
  not pruned, and the conversation is left as it was.
- `open_app` action: the model (and `open <name>`) can start an app or a known
  folder by name. Only names from a built-in table or from the new `apps`
  setting are accepted, and the target is started with no arguments. A bare
  name is resolved to a full path first (Windows folders, App Paths, absolute
  `PATH` folders) and never from the folder Lucid was started in; a relative
  path or a `file:` address in `apps` is not opened.
- Step timings. Each journal row records how long the step spent waiting for
  the model, in the safety check, in the action and in observing the result.
  `lucid timings [session]` prints them per step with the total, share, median
  and 95th percentile per phase; `--list` shows recorded sessions, `--json`
  emits the same numbers for scripts. Rows written by earlier versions load
  as before and are reported as untimed.

### Fixed

- `scroll` on Windows moved the wheel by a fraction of a notch. Windows counts
  wheel rotation in units of 120 per notch and the amount was passed through
  unconverted, so most windows ignored it. Amounts are now whole notches,
  between 1 and 100; `scroll_into_view` is corrected the same way.

## [0.6.2] - 2026-11-05

### Security

- Typed text, passwords included, no longer reaches disk or the screen in
  clear. The Step Gallery journal (`journals\<session>\index.jsonl`) stored it
  verbatim, `lucid.log` logged it in full when it was shorter than 40
  characters, the action-log and Thoughts panels showed its first 30
  characters, and `browser_fill` echoed it in its outcome. The text of
  `type`, `type_text` and `browser_fill` is now replaced by its length;
  `journal.record_text` (off by default) keeps it in the journal for
  debugging.
- Teach mode no longer records what you type into a password field (UI
  Automation `IsPassword`). Before, every key went into the workflow JSON and
  the raw recording was sent to the provider for the summary. The field now
  becomes a `{{secret_N}}` step backed by a secret variable. At replay the
  value comes from `--var` or from your prompt (a prompt reaches the model as
  always); it is typed without a planning call to the model and shown masked
  in the replay output. Without a value the replay stops instead of typing the
  placeholder. Workflows recorded before this change may still contain
  passwords: review or re-record them.
- MCP tool arguments whose name looks like a secret (`password`, `token`,
  `apiKey`, `auth` ...) are masked the same way in the journal, nested
  objects included; `journal.record_text` keeps them verbatim as well.
- The final proof screenshot has its own switch, `screenshot.save_proof` (on
  by default), and its own retention, `screenshot.proof_retention_hours` (24).
  With the switch off nothing is captured or saved; before, the proof was
  saved even with `screenshot.persist` off.
- Text Lucid pastes stays out of the Windows clipboard history (Win+V) and
  the cloud clipboard. Each paste carries the opt-out formats Windows
  documents under "Cloud Clipboard and Clipboard History Formats"
  (`ExcludeClipboardContentFromMonitorProcessing`,
  `CanIncludeInClipboardHistory`, `CanUploadToCloudClipboard`); if the
  clipboard is busy Lucid falls back to a plain copy as before.
- `screenshot.retention_hours` (screenshots), `screenshot.proof_retention_hours`
  (proofs) and `scheduler.log_retention_days` are now enforced, at start-up
  and before every Execute run. The new `journal.retention_hours` (0, off, by
  default) adds an age limit to the Step Gallery. Pruning, and the Step
  Gallery's session cap, delete only entries named the way Lucid names its
  output and never follow symlinks or junctions or remove them from these
  folders, so a `data_dir` that shares a folder with the user's own files (say
  `Pictures`) keeps them, unless another program used the same naming. A
  folder that is itself a link is not pruned at all; a warning goes to
  `lucid.log`.
- `browser_screenshot` saves only into the screenshots folder. It used its
  `path` parameter as given, so a model steered by a web page (prompt
  injection) could create folders and overwrite any file the user can write.
  `path` is now a plain file name: one with a folder, a drive letter, a UNC
  path, `..` or a `:` (alternate data stream) is refused with an error that
  names the screenshots folder. The file is saved as
  `browser-<time>-<name>.png`, so `screenshot.retention_hours` applies to it,
  and an existing file or link is never overwritten.

### Changed

- **Behaviour change:** `screenshot.persist` is now off by default, so Lucid
  no longer keeps a PNG of every captured screen in `screenshots\`. Nothing in
  Lucid reads those files back; the Step Gallery and the proof screenshot do
  not depend on them. Lucid writes the full settings to `settings.yaml` the
  first time it starts, so an existing install still says
  `screenshot.persist: true` there: set it to `false` to get the new
  behaviour. While it is on, the tray app shows a notice at start-up and
  writes it to `lucid.log`; it does not rewrite your settings file.

### Fixed

- `docs/privacy.md` lists every folder Lucid writes, what it holds and for how
  long. It no longer claims that password fields are suppressed before the
  screenshot is taken, and it states that a teach-mode recording, typed
  characters included, is sent to the provider when it is summarised.

## [0.6.1] - 2026-11-04

Closes the technical items of ROADMAP Phase 0. The only runtime change is the
`lucid doctor` fix below.

### Added

- GitHub Actions CI, for real this time: a Windows matrix (Python 3.10, 3.11,
  3.12) runs ruff, ruff format, mypy and pytest; a Linux job runs pre-commit
  and mypy. The uv download cache comes from `astral-sh/setup-uv`.
- A local pre-commit hook (also run in CI) refuses to commit local data and
  secret files in any letter case: `data/`, `private/`, `profile.yaml`,
  `mcp_servers.yaml`, `.env*` (except `.env.example` outside `data/` and
  `private/`), keys and databases. `detect-private-key` and `detect-secrets`
  run as well; the two known false positives are marked inline with
  `# pragma: allowlist secret`.

### Changed

- mypy is now a blocking check; type annotations were fixed so `mypy src`
  passes, without behaviour changes.
- `ruff==0.17.3` and `mypy==2.4.1` are pinned in the `dev` extra, and the
  pre-commit ruff hooks use the same version on the whole tree, as CI does.
- Code reformatted with ruff format 0.17.3.
- SECURITY.md lists 0.6.x as the supported line and describes release signing
  as planned, not shipped.
- `.gitignore` also covers `.env.*` (except `.env.example`), `*.p12`, `*.pfx`,
  `id_rsa*`, SQLite databases with their WAL/SHM files (`memory.db`) and
  `mcp_servers.yaml`.

### Removed

- `black` from the `dev` extra; ruff format is the single formatter.

### Fixed

- CI never ran: the runtime `workflows/` rule in `.gitignore` also matched
  `.github/workflows/`, so the workflow announced in 0.5.0 was never
  committed. `.github/workflows/` is now exempt.
- `pre-commit run --all-files` broke imports: codespell ran with
  `--write-changes` and rewrote the Set-of-Mark module name `som` to `some`.
  `som` is now ignored and codespell only reports. On Python 3.10 the hook
  installs `tomli`, without which codespell skips these pyproject settings.
- The test suite read and wrote the developer's real `data/settings.yaml`;
  tests now point `LUCID_DATA_DIR` at a temporary folder.
- The MCP echo test server failed on `mcp` 2.x, where `FastMCP` became
  `MCPServer`. The fixture supports both; the bridge passes its end-to-end
  test on mcp 1.27 and 2.3.
- `lucid doctor` failed when the API key was in the OS keyring and passed on a
  plain `ANTHROPIC_API_KEY` that Lucid never reads. The key check and the model
  probe now use the same sources as the Anthropic client: the keyring, then
  `LUCID_ANTHROPIC_API_KEY`.
- Error messages, `baslat.bat`, example 01 and a settings docstring told users
  to set `ANTHROPIC_API_KEY`; they now name `lucid setup` and
  `LUCID_ANTHROPIC_API_KEY`. `baslat.bat` no longer checks for `.env` files,
  which Lucid never loads.
- The documentation named `Ctrl+Alt+K` as the kill switch; the default is
  `Ctrl+Shift+K`.
- The README listed `lucid teach` and `lucid list`, which do not exist (Teach
  recordings start in the overlay, `lucid workflows` lists them), asked for
  `lucid-version` instead of `lucid --version`, said `--all-extras` skips the
  browser and MCP extras and suggested `pip install lucid[...]`, which fetches
  an unrelated PyPI package. CONTRIBUTING and the bug report template pointed
  at the wrong log file, and the pull request checklist now names the checks
  CI runs.
- `docs/privacy.md` placed Lucid's files under `%APPDATA%\Lucid` and `%TEMP%`;
  they live in the data folder (`data\` in a source checkout). It also said
  screenshots are deleted after `screenshot.retention_hours`, which Lucid
  does not enforce yet; the page now says so.

## [0.6.0] - 2026-05-26

Reasoning-transparency + ecosystem release. Four independent features, each
behind its own setting flag so vanilla v0.5 installs upgrade cleanly.

### Added

- **Step Gallery** - visual before/after timeline for every Execute run. Each
  tool call writes a pair of WebP thumbnails plus a one-line JSON record to
  `data/journals/<session>/`. The overlay grows a `🎞 Steps` toggle that opens
  a 3-column grid; clicking a cell opens a detail dialog with the full
  before/after pair, the tool params, and the raw outcome. Old sessions are
  pruned automatically (`settings.journal.max_sessions`, default 30).
- **ThoughtChain panel** - live reasoning view. The Execute loop emits a
  `[thought] ...` stream prefix carrying the LLM's narration plus a
  structured `🛠 plan: ...` line for each tool_use block. The overlay's
  `🧠 Thoughts` toggle opens a bounded-deque viewer that auto-scrolls.
- **Cursor Halo** - brief radial flash at the click target the moment Lucid
  fires a coordinate action. Frameless click-through PySide6 widget, fades
  out in 450 ms via `QPropertyAnimation`. Action-type colour coding (blue
  for left click, orange for right click, purple for double click, green
  for drag, pink for type/key).
- **Browser actions** (optional extra `lucid[browser]`) - eight
  Playwright-backed actions: `browser_launch`, `browser_goto`,
  `browser_click_selector`, `browser_fill`, `browser_press`,
  `browser_wait_for`, `browser_screenshot`, `browser_close`. One shared
  Chromium context per Execute run; ExecuteMode.reset() and
  AppController.shutdown() tear it down. The system prompt grows a
  `WEB OTOMASYON` block when `settings.browser.enabled = true`.
- **MCP bridge** (optional extra `lucid[mcp]`) - spawn external Model
  Context Protocol servers over stdio and surface each advertised tool as
  a Lucid action named `mcp_<server>_<tool>`. Server manifest at
  `data/mcp_servers.yaml`; `${ENV_VAR}` expansion in the env map at load
  time. The supervisor owns a background asyncio loop so sync action
  callers stay sync. System prompt grows an `EXTERNAL TOOLS AVAILABLE`
  section listing the live MCP actions.

### Changed

- ExecuteMode now folds narration text and tool plan markers into the new
  `[thought]` stream channel while the visible transcript stays the same.
- `lucid.actions.registry.reset_for_tests()` now drops every cached module
  under `lucid.actions.*` (except `registry` and `schemas`) so re-discovery
  reloads optional sub-packages cleanly.

### New stream prefixes

- `[step] <session_dir>|<id>|<action>|<thumb>|<outcome>` - Step Journal record.
- `[thought] <text>` - narration or `🛠 plan: ...` line for ThoughtChain.
- `[halo] <action>|<x>,<y>` - Cursor Halo flash request.

### Settings

- `settings.journal.{enabled, max_sessions, thumb_width, webp_quality}`
- `settings.overlay.{show_thoughts, thought_history, cursor_halo, halo_duration_ms, halo_radius_px}`
- `settings.browser.{enabled, headless, viewport_width, viewport_height, default_timeout_ms, user_agent, locale}`
- `settings.mcp.{enabled, servers_file, call_timeout_seconds, initialize_timeout_seconds}`

### Tests

26 new tests across the four feature areas plus an end-to-end ExecuteMode
stream test that exercises `[step]`, `[thought]`, and `[halo]` together with
on-disk journal verification. Real Chromium and real MCP-server-over-stdio
paths are exercised by the existing test runner; opt-in flags keep them
silent when the extras are missing.

## [0.5.0] - 2026-05-19

First public open-source release.

### Highlights

- **3 modes**: Answer (vision Q&A), Teach (record & replay), Execute (autonomous computer use).
- **4 backends**: Anthropic API, Claude Code CLI, LM Studio (offline), and third-party plugin support via the `lucid.llm.providers` entry-point group.
- **Multi-monitor aware**: `focus_monitor` action + per-monitor screenshot routing.
- **Profile injection**: per-user `data/profile.yaml` (name, email, signatures, frequent folders, pinned apps, knowledge sources) feeds the agent's prompts.
- **Named workflows**: `lucid run <slug>` with aliases, natural-language phrase matching, and variable substitution (`--var customer=Acme`).
- **Scheduled tasks**: cron / every-N / one-shot / relative-delay (`lucid schedule add --in 30m`).
- **Settings dialog**: in-app provider picker (Anthropic / CLI / LM Studio), overlay opacity + dock corner + click-through.
- **Safety layer**: destructive action confirmation modal, Ctrl+Shift+K kill switch, per-action timeout, retry escalation with loop detector.
- **Reference image attachments**: `lucid exec --image foo.png` injects visual context.
- **i18n**: English + Turkish UI/CLI/prompts via Project Fluent.
- **Resilient long-task mode**: `--resilient` raises step/timeout budgets and tells the agent to persist until every sub-goal is complete.
- **Auto-updater**: `lucid update --check` polls GitHub Releases.
- **OmniParser-v2 grounding** (optional extra): numbered-element overlay for click precision.
- **175+ tests**, GitHub Actions CI (lint, test, build), pre-commit hooks (ruff, black, codespell).

### Architecture

- Action registry (`lucid.actions`) with entry-point + user-plugin discovery (`LUCID_USER_PLUGINS=1`).
- LLM provider registry mirroring the same plugin pattern.
- Anthropic streaming hardening: classifies SDK errors into retriable vs fatal, retries with exponential backoff + full jitter.
- Hybrid capture mode (`settings.capture.mode = vision | a11y_only | hybrid`).
- Multi-agent router: planner/verifier split across two models, low-confidence verifier replies escalate.
- Hardcoded-string CI guard (`scripts/check_no_hardcoded_text.py`).

### Notes

- Python 3.10+ required (3.12 tested).
- Windows 10/11 primary platform (UI Automation backbone is Windows-only); Linux/macOS partial via direct mouse/keyboard.
- MIT licensed.

## [Unreleased - pre-public history]

### Added (v1.0 roadmap, 2026-05-03)
- **i18n with Project Fluent**: full English + Turkish locale bundles for UI,
  CLI help, mode prompts, and error messages. Resolution order is
  ``LUCID_LOCALE`` env -> ``settings.locale`` -> OS locale -> English.
  System prompts moved out of code into ``locales/<lang>/prompts.ftl`` so
  reviewers can edit model guidance without touching Python.
- **Settings expansion**: ``Settings.locale``, ``SchedulerSettings.poll_interval_seconds``,
  ``ExecutorSettings.resilient_min_timeout``, ``ExecutorSettings.resilient_min_max_steps``,
  ``CaptchaSettings.max_per_hour`` (Field validators), plus four new config
  sections: ``GroundingSettings``, ``CaptureSettings``, ``UpdaterSettings``,
  ``SchedulerSettings``. ``backend.lm_studio_model`` now defaults to ""
  (auto-pick first loaded model on the local server).
- **Typer-based CLI**: ``lucid.__main__`` delegates to a Typer app with
  subcommands ``run, exec, replay, workflows, forget, templates, status,
  schedule, profile, doctor, actions list, update check``. Help text is
  pulled from the active locale.
- **``lucid doctor`` self-diagnostic**: 5 checks (API key, hotkey, DPI
  awareness, data-dir writability, model reachability) with both human
  and ``--json`` output.
- **Action registry** (``lucid.actions``): decorator-based, with
  entry-point and user-plugin discovery (``LUCID_USER_PLUGINS=1`` opts
  in). Five built-in actions migrated to the registry pattern:
  ``focus_window, click_element, type_text, file_dialog_paste, wait``.
  ``lucid actions list`` prints registered actions + schemas.
- **LLM provider registry** (``lucid.llm.registry``): four built-in
  backends (Anthropic, Claude Code CLI, LM Studio, Kimi) registered via
  the same pattern; third-party providers can extend the
  ``lucid.llm.providers`` entry-point group.
- **Anthropic streaming hardening**: classifies SDK errors into
  retriable (rate limit, network, server, timeout) vs fatal (auth,
  bad request, not found, permission). Retriable errors retry with
  exponential backoff + full jitter, capped at 3 attempts.
- **LM Studio probe**: confirms the local server is reachable and
  auto-selects a model when ``lm_studio_model`` is blank; warns when
  the requested model is not in the listing.
- **Set-of-Mark grounding** (``lucid.grounding``): UIA tree walk for
  numbered-element overlay; OmniParser-v2 fallback gated behind the
  ``lucid[omniparser]`` extra. ``settings.grounding.mode`` selects
  ``off | uia | uia+omniparser``.
- **Hybrid capture** (``settings.capture.mode``): ``vision``,
  ``a11y_only``, or ``hybrid`` (skips screenshots when the a11y tree
  is substantial). ``capture.cheap_mode`` forces text-only for the
  current turn.
- **Multi-agent router** (``lucid.llm.router``): planner/verifier
  split across two models (Sonnet/Opus + Haiku). Low-confidence
  verifier replies escalate to the planner.
- **Auto-updater** (``lucid.updater``): ``lucid update --check`` polls
  the GitHub Releases API and reports newer Windows installers. Never
  modifies the running install -- the user downloads and runs the
  installer manually.
- **Examples**: ``examples/01_answer_screenshot.py``,
  ``examples/02_custom_action_plugin.py``,
  ``examples/03_lm_studio_offline.py``.
- **Hardcoded-string CI guard**: ``scripts/check_no_hardcoded_text.py``
  fails when watched modules (UI, agent, ``__main__``) contain
  user-facing strings outside ``_("...")``, comments, or docstrings.
- **New tests**: i18n bootstrap (12), action registry (10), LLM
  provider registry (6), grounding (9), capture modes (8), router (5),
  updater (11) -- all green.

### Added (initial)
- Initial project skeleton.
- Global hotkey listener (Ctrl+Shift+J).
- Frameless translucent Spotlight overlay (PySide6).
- Screenshot capture with multi-monitor support (mss).
- Active window and process detection (pygetwindow + pywin32).
- Optional UI Automation accessibility tree snapshot.
- Anthropic Claude provider with streaming and computer_use tool.
- Mode A (Answer): vision prompt returns a direct textual answer.
- Mode B (Teach): input and accessibility recorder, workflow JSON schema, semantic replayer.
- Mode C (Execute): Claude computer_use loop with safety guard and kill switch.
- Backend strategy: direct Anthropic API or Claude Code CLI subprocess.
- Keyring-backed secret storage for API keys.
- Opt-in anonymous telemetry.
- Windows installer (PyInstaller + NSIS).
- GitHub Actions CI (lint, test, build).
