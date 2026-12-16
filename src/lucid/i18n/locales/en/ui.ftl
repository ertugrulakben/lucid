### Lucid UI strings (overlay, dialogs, status)

# Overlay shell
overlay-title = Lucid
overlay-placeholder = Type a request, paste an image, or press Tab to switch mode
overlay-mode-answer = Answer
overlay-mode-teach = Teach
overlay-mode-execute = Execute
overlay-hint-submit = Enter to send
overlay-hint-dismiss = Esc to close
overlay-hint-mode-cycle = Tab to switch mode

# Tray
tray-tooltip = Lucid is running. Press the global hotkey to open.
tray-menu-show = Show overlay
tray-menu-settings = Settings
tray-menu-pause = Pause hotkey
tray-menu-resume = Resume hotkey
tray-menu-quit = Quit Lucid

# Settings dialog
settings-title = Lucid Settings
settings-tab-general = General
settings-tab-backend = Model & Backend
settings-tab-overlay = Overlay
settings-tab-memory = Memory
settings-tab-safety = Safety
settings-tab-advanced = Advanced
settings-save = Save
settings-cancel = Cancel
settings-reset = Reset to defaults
settings-locale = Interface language
settings-hotkey = Global hotkey
settings-restart-required = Some changes take effect after restart.

# Modal confirmations
confirm-destructive-title = Confirm action
confirm-destructive-body = Lucid is about to perform an action that may be hard to undo. Continue?
confirm-button-yes = Continue
confirm-button-no = Stop

# Generic
button-ok = OK
button-cancel = Cancel
button-close = Close
button-retry = Retry
loading = Loading...

# Toolbar
toolbar-attach-image = 📎 Attach image
toolbar-attach-tooltip = Attach a reference image (PNG/JPG/WebP). Ctrl+V pastes from clipboard.
toolbar-workflows = 💾 Workflows
toolbar-workflows-tooltip = Named workflows you recorded in Teach mode — click to run.
toolbar-schedule = 🕘 Scheduled tasks
toolbar-schedule-tooltip = Cron / every-N / one-shot scheduled tasks — run now or open the file.
toolbar-actions = 📜 Actions
toolbar-actions-tooltip = Toggle the last-10-actions panel (Execute mode debug).
toolbar-steps = 🎞 Steps
toolbar-steps-tooltip = Toggle the Step Gallery -- visual before/after history for this Execute run.
toolbar-thoughts = 🧠 Thoughts
toolbar-thoughts-tooltip = Toggle the ThoughtChain panel -- live narration + plan markers as Lucid acts.

# Thought chain
thought-empty = ThoughtChain idle.
thought-active = ThoughtChain -- { $count } entry(ies)
thought-clear = Clear
toolbar-stop = ⏹ Stop  (Ctrl+Shift+K)

# Step gallery
step-gallery-empty = Step gallery -- run something in Execute mode to fill it.
step-gallery-active = Active session: { $name }
step-gallery-loaded = Loaded session { $name } -- { $count } step(s)
step-detail-before = Before
step-detail-after = After

# Window controls
window-minimize = ▁
window-minimize-tooltip = Minimize to tray (Ctrl+M). Hotkey reopens it.
window-dock = 🧷
window-dock-tooltip = Dock to a corner of the active screen (Ctrl+D).
window-close = ✕
window-close-tooltip = Close the overlay (Esc).

# Status / placeholders
status-shortcuts = Ctrl+N: new conversation   Esc: close   Ctrl+M: minimize   Ctrl+D: dock
status-working = Claude is working…  type a new prompt + Enter to redirect
status-error = Error
status-done = Done. Type the next step + Enter, or Esc to close.
status-new = New conversation. Ask away.
status-click-through-on = Click-through ON  (Ctrl+Alt+T to toggle)
status-click-through-off = Click-through OFF  (Ctrl+Alt+T to toggle)
status-working-mode = Working… ({ $mode })

placeholder-answer = Ask Lucid…  (Ctrl+1/2/3 switch modes, Tab cycles)
placeholder-teach = Describe what you will teach…  (overlay hides on Enter, hotkey stops recording)
placeholder-execute = Tell Lucid what to DO…  (it will take over mouse and keyboard)

# Workflow / schedule menus
menu-no-workflows = No saved workflows yet
menu-how-to-record = How to record? Ctrl+Alt+J → Ctrl+2 (Teach)
menu-no-tasks = No scheduled tasks yet
menu-add-task = Add one: lucid schedule add --cron "0 9 * * *" --prompt "…"
menu-open-schedule-file = Open scheduled_tasks.json

# Mode picker
mode-answer = Answer
mode-teach = Teach
mode-execute = Execute

# Tray menu
tray-tooltip-base = Lucid — { $hotkey }
tray-tooltip-recording = Lucid — RECORDING (press { $hotkey } to stop)
tray-tooltip-executing = Lucid — EXECUTING (press Ctrl+Shift+K to stop)
tray-open = Open
tray-new-conversation = New conversation
tray-saved-workflows = Saved workflows
tray-scheduled-tasks = Scheduled tasks
tray-no-workflows = (None — record with Teach mode)
tray-no-schedules = (None — lucid schedule add …)
tray-settings = Settings…
tray-open-settings-file = Open settings.yaml
tray-quit = Quit
tray-settings-saved-title = Lucid — Settings saved
tray-settings-saved-body = Backend changed. Quit and relaunch the tray to activate.
tray-persist-on-title = Lucid: screenshots are kept on disk
tray-persist-on-body =
    { $hours ->
        [0] screenshot.persist is on, so every captured screen is saved as a PNG and kept until you delete it. Set it to false in settings.yaml to stop; it is off by default since 0.6.2.
        [one] screenshot.persist is on, so every captured screen is saved as a PNG for { $hours } hour. Set it to false in settings.yaml to stop; it is off by default since 0.6.2.
       *[other] screenshot.persist is on, so every captured screen is saved as a PNG for { $hours } hours. Set it to false in settings.yaml to stop; it is off by default since 0.6.2.
    }
tray-tooltip-listening = Microphone on (voice mode; { $shortcut } turns it off)

# Voice mode
voice-button = 🎙
voice-button-tooltip = Hold and speak (or { $shortcut } in the prompt); on release the text lands in the prompt, Enter sends it.
voice-button-tooltip-continuous = Voice mode on/off ({ $shortcut }). While on, every sentence is sent when you pause.
voice-user-label = You (voice)
voice-disabled = Voice input is off. Set voice.enabled: true in settings.yaml.
voice-missing-extra = Voice input needs the voice extra: uv sync --extra voice
voice-engine-unknown = Unknown voice.engine; only faster-whisper is supported.
voice-status-listening = Listening… release to turn it into text.
voice-status-transcribing = Turning speech into text…
voice-status-on = Listening: speak, pause, it is sent. "stop" stops the task; { $shortcut } or Esc twice turns listening off.
voice-too-short = Too short; hold the button while you speak.
voice-no-speech = No speech heard.
voice-model-missing = The speech model is not on this computer. Download it once (docs/voice.md) or set voice.allow_download: true.
voice-mic-error = The microphone could not be opened.
voice-stt-error = Speech could not be turned into text; listening is off.
voice-cuda-fallback = The graphics card could not be used; speech runs on the processor (cpu, int8). See docs/voice.md.
voice-idle-off = Listening turned off after a quiet period (voice.idle_off_minutes).
voice-esc-off = Esc twice: listening and the running task stopped.
voice-no-tts-voice = No system voice for this language; the reply was not read aloud.
voice-execute-needs-enter = Execute mode: what you said is in the prompt, press Enter to send it. (voice.auto_send_execute is off)
