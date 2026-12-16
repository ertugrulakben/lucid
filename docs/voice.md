# Voice mode

Talk to Lucid instead of typing. Speech is turned into text on your own
computer; only the text goes to the model, exactly like a typed prompt.

Voice mode is optional and off by default. It needs the `voice` extra and a
speech model downloaded once (see [Turning it on](#turning-it-on)).

## Two ways to talk

**Continuous listening** (`voice.mode: continuous`, the default). Click the
microphone button in the overlay or press the voice shortcut (`ctrl+alt+space`) to
turn listening on. Speak; when you pause, the sentence is turned into text and
sent to the selected mode (Answer, Teach or Execute) without pressing Enter.
The chat shows it as `You (voice): ...`, so you can always check what Lucid
heard. Click the button or press the shortcut again to stop listening.

**Push-to-talk** (`voice.mode: push_to_talk`). Hold the microphone button, or `F9`
while the overlay has focus, and speak. When you let go, the text lands in the
prompt and you press Enter yourself.

## While listening

- **Stop.** Say only "stop", "dur", "durdur" or "iptal": it works like the Stop
  button. A sentence that merely contains the word ("stop the music") is a new
  instruction. A very quick one-syllable "dur" can be too short to be picked up;
  "durdur" and "iptal" are recognized more reliably, and Esc twice always works.
  A spoken stop never sends the `auto_undo_on_stop` Ctrl+Z; Esc twice does.
- **Change course.** Any other sentence replaces the task that is running,
  the same way a typed prompt does.
- **Execute mode waits for Enter.** In Execute mode a spoken sentence is put in
  the prompt and sent only when you press Enter, so a voice from a video, a
  call or the next desk cannot start an action on its own. Turn on
  `voice.auto_send_execute` if you want hands-free Execute; the status line
  names this setting whenever a sentence is waiting.
- **Teach recordings** ignore speech: while you demonstrate a task, nothing
  you say is sent.
- **Always visible.** While the microphone is open the microphone button is
  highlighted and the tray icon carries a red dot, also when the overlay is
  hidden.

Listening stops when you:

- click the microphone button or press the voice shortcut again;
- press **Esc twice within a second**, anywhere (this also stops the running
  task);
- stay silent for `voice.idle_off_minutes` (10 by default; 0 keeps it on);
- quit Lucid.

The double-Esc watch is active only while listening. It reads the Esc key and
nothing else, and every Esc still reaches the window you are using.

## Spoken replies

When the last prompt was spoken, the first two sentences of the reply are read
aloud with your system's voices (code, links and log lines are skipped). The
microphone is muted while Lucid speaks, and for a moment afterwards, so Lucid
never takes its own voice for a command. Turn this off with
`voice.speak_replies: false`.

Lucid uses the voices installed in Windows. If there is no voice for the
language you spoke, the reply is not read and the status line says so. Extra
voices can be added under Settings, Time & language, Speech.

## Confirmations

Risky actions (destructive commands, typing into a password field) still open
the confirmation dialog, and dry run and the kill switch (`Ctrl+Shift+K`) work
as always. While the dialog is open:

- "no", "deny", "hayır", "reddet" or a stop word **denies** it (a stop word
  also stops the task);
- "yes" and similar words do **nothing** by default. A confirmation needs a
  click or a key press, because audio playing in the room (a video, a meeting,
  a podcast) can say "yes" too;
- with `voice.confirm_by_voice: true`, "yes", "evet", "onayla" or "izin ver"
  allows the action **once**. "Always this session" is never given by voice;
- every other sentence is dropped until the dialog is answered.

## Sound from speakers and the room

The microphone cannot tell your voice from a voice coming out of a speaker.
With listening on, a video, a call or a colleague nearby can be heard and sent
as a prompt. What limits the damage:

- in Execute mode spoken sentences wait for Enter unless you turned on
  `voice.auto_send_execute`;
- confirmations cannot be given by voice unless you turned on
  `voice.confirm_by_voice`, and then only once;
- every heard sentence is shown in the chat;
- Lucid's own voice is muted out;
- sentences the speech model typically makes up from noise ("thanks for
  watching" and the like) are dropped.

Use headphones when you play audio, and turn listening off in meetings or when
someone else is talking.

## Privacy

- Audio stays in memory. Lucid never writes it to disk, to the log, to the
  Step Gallery or to the workflow files. It holds only the sentence being
  spoken (plus 0.3 s before it) and sentences waiting to be turned into text,
  and lets go of each one once it is text.
- **Every sentence heard while listening is turned into text and sent to the
  selected model, like a typed prompt.** Turn listening off in meetings or
  when someone else is talking.
- The log records durations and text lengths, never what was said.
- Speech-to-text runs locally. Lucid opens the model from the local cache only
  and never downloads it on its own unless you set `voice.allow_download: true`.

## Turning it on

1. Install the extra (included in `uv sync --all-extras`):

   ```powershell
   uv sync --extra voice
   ```

2. Download a speech model once. `small` (484 MB) is the default; `medium`
   (1.53 GB) is more accurate, especially in Turkish, and slower:

   ```powershell
   uv run python -c "from faster_whisper.utils import download_model; download_model('small')"
   ```

   The model goes to the Hugging Face cache in your user folder.

3. Turn voice mode on in `data/settings.yaml` and restart Lucid:

   ```yaml
   voice:
     enabled: true
   ```

## Settings

```yaml
voice:
  enabled: false              # voice mode on/off
  mode: continuous            # continuous | push_to_talk
  toggle_hotkey: ctrl+alt+space   # continuous: listening on/off, anywhere
  push_to_talk_key: F9        # push-to-talk: hold while the overlay has focus
  language: ""                # "" follows the UI language (tr/en); "auto" detects;
                              # "tr,en" detects between Turkish and English only
  model: small                # small | medium | large-v3 (Systran faster-whisper models)
  end_silence_ms: 800         # pause that ends a sentence
  max_seconds: 60             # longest sentence (or push-to-talk press)
  idle_off_minutes: 10        # silence before listening turns off; 0 = never
  speak_replies: true         # read the short form of the reply aloud
  auto_send_execute: false    # Execute: send spoken sentences without Enter
  confirm_by_voice: false     # allow a confirmation once by voice
  device: cpu                 # cpu | cuda (NVIDIA card, see below)
  compute_type: int8          # int8 on CPU; int8_float16 or float16 on a card
  allow_download: false       # let Lucid download a missing model itself
```

Voice settings are read at start-up; restart Lucid after changing them.

If you speak more than one language, prefer a list such as `tr,en` over
`auto`: with `auto` the `small` model often takes a short command for a third
language. `medium` is more accurate in Turkish but about two and a half times
slower on the CPU.

## On an NVIDIA graphics card (Windows)

On a card the larger models answer faster than `small` does on the
processor. On one test computer (RTX 4080 SUPER) `large-v3` with
`int8_float16` turned a sentence into text in about a quarter of a second and
used about 1.7 GB of graphics memory; on the processor the same model took
about 4.7 seconds per sentence.

1. Install the CUDA libraries together with the voice extra:

   ```powershell
   uv sync --extra voice --extra voice-cuda
   ```

   `voice-cuda` adds NVIDIA's cuBLAS, and NVRTC which cuBLAS requires, as
   Python packages (about 0.9 GB on disk). They are under NVIDIA's own
   licence, not an open source one. Name both
   extras every time: `uv sync` removes packages of an extra you leave out. On
   Windows `uv sync --all-extras` installs them too. The NVIDIA driver must be
   installed; the CUDA Toolkit is not needed.

2. Download the model once (3.09 GB):

   ```powershell
   uv run python -c "from faster_whisper.utils import download_model; download_model('large-v3')"
   ```

3. Set the model and the card in `data/settings.yaml` and restart Lucid:

   ```yaml
   voice:
     model: large-v3
     device: cuda
     compute_type: int8_float16
   ```

   `float16` is also possible but needs at least the size of the model file in
   graphics memory; `int8_float16` needs about half of it.

With `device: cuda` Lucid puts the `bin` folders of these packages (and of
cuDNN, if you installed it by hand) on its own `PATH` before the model loads.
The system
`PATH`, the registry and other programs are not changed.

If the model cannot run on the card (no NVIDIA driver, the extra not
installed, not enough graphics memory), Lucid loads it on the processor with
`int8`, writes one line to the log with the error name and, if the error names
one, the missing library file, and says so once on the status line. `large-v3` is slow on the processor; until the card works, use
`small` or `medium` with `device: cpu`.

## Not in this version

- Interrupting Lucid by voice while it is speaking: the microphone is muted
  during spoken replies. Click the microphone button, press the shortcut or Esc twice instead.
- Taking over from a running Execute task by moving the mouse.
- A wake word: listening is turned on with the button or the shortcut.

## Troubleshooting

| Status line | What to do |
| --- | --- |
| Voice input is off | Set `voice.enabled: true` and restart. |
| Voice input needs the voice extra | `uv sync --extra voice` |
| The speech model is not on this computer | Download it (step 2 above) or set `voice.allow_download: true`. |
| The microphone could not be opened | Check Windows Settings, Privacy & security, Microphone, and the default input device. Lucid also shows this when the device does not open within five seconds, instead of freezing; unplugging and reconnecting a USB or webcam microphone usually helps. |
| No system voice for this language | Add a voice in Windows, or set `voice.speak_replies: false`. |
| The graphics card could not be used; speech runs on the processor | Install the libraries with `uv sync --extra voice --extra voice-cuda` and check the NVIDIA driver; the log line `could not run on cuda (...)` names the error and the missing library file. Until then set `voice.device: cpu` with `small` or `medium`, then restart Lucid. |
| The same, and the log line names a `cudnn` file (such as `cudnn_ops64_9.dll`) | This card needs cuDNN, which `voice-cuda` does not install. Install it by hand with `uv pip install nvidia-cudnn-cu12==9.10.2.21` and restart Lucid. `uv sync` removes it again: repeat the install after each sync, or sync with `uv sync --inexact`. |
| Speech could not be turned into text, with `device: cuda` | The card stopped working after the model loaded (for example, graphics memory ran out). Set `voice.device: cpu` and `voice.compute_type: int8`, then restart Lucid. |
