# Instant commands

Some requests do not need a model. "Scroll down", "new tab" and "copy" mean one
keyboard shortcut or one turn of the wheel, and waiting several seconds for a
screenshot to travel to a model and back is the slow way to press `Ctrl+T`.

When a request is, as a whole, one of the phrases below, Lucid carries it out
directly, without calling a model. What remains is the keystroke itself and
Lucid's usual pause after an action (`safety.pause_seconds`). Anything else
goes to the model exactly as before.

`lucid do` goes one step further: it takes no screenshot and needs no API key.
The overlay and `lucid exec` start up as they always do (the screen is
captured when a prompt is submitted, and `lucid exec` needs a configured
provider); an instant command simply sends none of it anywhere.

```
> new tab
[instant] new tab (ctrl+t)
[done] instant command, <elapsed> ms, no model call
```

## Where they work

- **In the overlay.** Type the phrase in Execute mode. A prompt with an
  attached image always goes to the model.
- **From a terminal or a script**, with no API key configured:

  ```powershell
  lucid do "scroll down 5"
  lucid do "yeni sekme aç"
  lucid do --list                    # every phrase Lucid understands
  lucid do --dry-run "close tab"     # say what would be sent, send nothing
  lucid do --window "Chrome" "new tab"
  lucid do --delay 3 "paste"         # act in 3 seconds
  lucid do --json "open notepad"     # one JSON object on stdout
  ```

  Exit codes: `0` the command ran, `1` it was recognised but could not run,
  `2` the text is not an instant command. That makes `lucid do` easy to bind
  to a hotkey tool, a macro pad or a voice shortcut.
- **In `lucid exec`**, where a prompt that is exactly one of these phrases
  takes the same shortcut.

## The whole request must match

`scroll down` is an instant command. `scroll down until you see the pricing
table` is a task, and goes to the model. Matching ignores case, Turkish
diacritics (`aç`, `ac` and `AÇ` are the same) and a final `.` or `!`.

A workflow you recorded comes first. In the overlay and in `lucid exec`, if
the prompt is exactly the name or an alias of a saved workflow (say you taught
Lucid one called `save`), the workflow runs and the instant command of the
same name steps aside. `lucid do` runs instant commands only and never looks
at saved workflows; use `lucid run <slug>` for those.

To send a known phrase to the model anyway, put `noinstant:` in front of it.
To switch the feature off, set `instant.enabled: false`.

## Phrases

English and Turkish are built in. Each row shows one example; most commands
accept a few natural variants (`lucid do --list` prints the examples,
`src/lucid/instant/lexicon.py` holds every pattern).

| English | Turkish | What Lucid does |
| --- | --- | --- |
| `scroll down` / `scroll up` | `aşağı kaydır` / `yukarı kaydır` | wheel, 3 notches (`instant.scroll_notches`) |
| `scroll down 5` | `5 kez aşağı kaydır` | wheel, that many notches (1 to 100) |
| `scroll down a little` | `biraz aşağı kaydır` | wheel, 1 notch |
| `scroll down a lot` | `çok aşağı kaydır` | wheel, 10 notches |
| `page down` / `page up` | `sayfa aşağı` / `sayfa yukarı` | PageDown / PageUp |
| `go to the top` / `go to the bottom` | `en başa git` / `en sona git` | Ctrl+Home / Ctrl+End |
| `new tab` | `yeni sekme aç` | Ctrl+T |
| `close tab` | `sekmeyi kapat` | Ctrl+W |
| `reopen closed tab` | `kapanan sekmeyi geri aç` | Ctrl+Shift+T |
| `next tab` / `previous tab` | `sonraki sekme` / `önceki sekme` | Ctrl+Tab / Ctrl+Shift+Tab |
| `select all` | `hepsini seç` | Ctrl+A |
| `copy` / `cut` / `paste` | `kopyala` / `seçimi kes` / `yapıştır` | Ctrl+C / Ctrl+X / Ctrl+V |
| `undo` / `redo` | `geri al` / `yinele` | Ctrl+Z / Ctrl+Y |
| `save` | `kaydet` | Ctrl+S |
| `find` | `bul` | Ctrl+F |
| `refresh` | `yenile` | F5 |
| `go back` / `go forward` | `geri git` / `ileri git` | Alt+Left / Alt+Right |
| `zoom in` / `zoom out` / `reset zoom` | `yakınlaştır` / `uzaklaştır` / `yakınlaştırmayı sıfırla` | Ctrl+Plus / Ctrl+Minus (numeric pad) / Ctrl+0 |
| `minimize` | `pencereyi küçült` | Win+Down (a maximized window is restored first; `again` minimizes it) |
| `maximize` | `pencereyi büyüt` | Win+Up |
| `show desktop` | `masaüstünü göster` | Win+D |
| `switch window` | `pencere değiştir` | Alt+Tab |
| `take a screenshot` | `ekran görüntüsü al` | screenshot straight to the clipboard |
| `click` / `double click` / `right click` / `middle click` | `tıkla` / `çift tıkla` / `sağ tıkla` / `orta tıkla` | mouse button where the pointer is |
| `click "Save"` | `"Kaydet" düğmesine tıkla` | clicks the one control with exactly that name inside the target window |
| `type "hello"` | `"merhaba" yaz` | pastes the quoted text |
| `press ctrl+shift+t` | `ctrl+s tuşlarına bas` | exactly those keys (up to four, at most one of them not a modifier) |
| `switch to chrome` | `chrome'a geç` | brings the open window with that name in its title forward |
| `open notepad` | `not defterini aç` | starts a known app or folder (see below) |
| `again` | `tekrar` | repeats the last command |
| `a little more` | `biraz daha` | after a scroll, one more notch; after anything else, the same as `again` |

Text to type and names to click must be in double quotes. Without them
`type up my meeting notes` would be ambiguous, so it is left to the model.

Keys are named in ASCII (`ctrl+s`, `f5`, `enter`) or by their Turkish names
(`boşluk`, `sağ`, `aşağı`). A Turkish letter is not accepted as a key:
`ctrl+ş` is not `Ctrl+S`, and where that key sits depends on the keyboard
layout.

### Follow-ups

`again` (`more`, `once more`, `tekrar`, `bir daha`) repeats the last instant
command if it is one that makes sense to repeat (scrolling, paging, switching
tabs or windows, undo and redo, zoom, back and forward, a plain click, a
single key pressed with `press ...`) and if it ran less than
`instant.repeat_window_seconds` ago (15 by default).

When there is nothing it may repeat, what happens depends on who did the last
piece of work:

- If the last request went to the model, `again` goes to the model too. It
  knows what it just did.
- If the last request was an instant command (one that is not repeated, such
  as `close tab` or `press alt+f4`, one that ran too long ago, or one that was
  refused), `again` is refused with `nothing to repeat`. The model never saw
  that command, so given `again` it would repeat whatever it did before it.
  Say the command in full. A refused command also does not let `again` reach
  back to the command before it.

For the same reason a repeat that fails (the keystroke or the wheel could not
be sent) is refused and not handed to the model, and leaves nothing to repeat.

Each `lucid do` call stands alone, so `lucid do "again"` has nothing to refer
to and exits with `2`.

### Apps and folders

`open <name>` and the model's `open_app` action start only what is in a fixed
table (Notepad, Calculator, Paint, File Explorer, Task Manager, Settings,
Control Panel, Snipping Tool, Command Prompt, PowerShell, Windows Terminal,
Chrome, Edge, Firefox, Word, Excel, PowerPoint, Outlook, and the Downloads,
Documents, Desktop, Pictures, Music, Videos and Recycle Bin folders; the
Windows ones also by their Turkish names) plus the names you add yourself:

```yaml
apps:
  figma: "C:\\Users\\you\\AppData\\Local\\Figma\\Figma.exe"
  invoices: "D:\\Work\\Invoices"
```

The target is handed to the Windows shell with no arguments. A bare name
(`notepad.exe` in the built-in table, `code` or `tool.cmd` in yours) is turned
into a full path first: Windows' own folders, then the program's App Paths
registration, then the absolute folders on `PATH`. The folder Lucid was
started from is never searched, so a file called `notepad.exe` lying in a
project folder cannot be started in Notepad's place. For the same reason a
relative path in `apps` (`tools\editor.exe`) or a `file:` address is not
opened; write the full path. Full paths, protocols (`ms-settings:`,
`https://...`) and `shell:` folders are used as written. A program that is
not installed, and an entry that is not opened, give `could not find <name>
on this computer`.

A name that is in neither table is refused, so neither a prompt nor a model
can turn this action into "run this command line". The table does include
terminals: opening one runs nothing, and whatever is typed into it afterwards
is a separate action that passes the safety check like any other.

## Which window gets the keys

When you press Enter in the overlay, the keyboard focus is on Lucid, not on
the browser you were reading. The same is true of the terminal you typed
`lucid do` into. Lucid therefore works out where the command belongs before it
sends anything:

1. If the foreground window is one of Lucid's own, the command goes to the
   window you were using before: the next ordinary window in Z-order.
   Minimized, hidden, zero-size and tool windows, the desktop and the taskbar
   are skipped, and always-on-top windows of other apps are only a last
   resort.
2. Lucid switches to that window and checks that the switch really happened.
   If it cannot switch, or cannot tell which window has the focus at all, it
   sends nothing and says so.
3. Otherwise the foreground window is the target and focus is left alone.

Lucid's own windows are the windows of the Lucid process and, for `lucid do`
and `lucid exec`, the terminal window the command was typed into (the editor
window, when it was typed into an editor's built-in terminal). Nothing else
counts. A terminal that merely started the overlay is an ordinary window: a
command typed in the overlay while you work in that terminal goes to it.

One known limit follows from rule 1. If the window you were using is pinned
always-on-top (a picture-in-picture video, a sticky note) and an ordinary
window is open as well, the command goes to the ordinary window. From a
terminal, `lucid do --window` names the window; in the overlay, unpin it.

Commands that act at the pointer follow one more rule. If the pointer rests on
one of Lucid's own windows, or Lucid cannot tell what is under it, a click is
refused (it would land in the wrong place), and a scroll is moved to the
centre of the target window. If another window covers that centre, the scroll
is refused as well.

`click "<name>"` looks for the control only inside the target window. The
name has to match as a whole (case and Turkish diacritics aside): `click
"Save"` never presses "Don't save" or "Save as". Lucid reads the window's
whole accessibility tree, passing over controls scrolled out of view, and the
name has to be there exactly once, however deep it sits. A label drawn
inside a button of the same name counts as that button; a folder listed under
a folder of the same name is a second control. If the name is there in more
than one place (a "Close" button in the title bar and another in a dialog),
or the window cannot be read in full (more than 2,000 controls, or a control
that does not answer), Lucid does not guess: the request is left to the
model, which can look at the screen. Lucid clicks the centre of the control it found and refuses when
another window covers that spot.

`switch to <name>` picks from the open windows. The name has to start at a
word of the title (`chrome` finds "Docs - Google Chrome"), minimized windows
count, and of several matches the one used most recently wins.

`lucid do --window "<name>"` skips the guesswork: the window is found the same
way and brought forward first. If no window matches, nothing is sent and the
exit code is `1`. With `--window`, a command that acts at the pointer acts in
that window only: a click is refused unless the pointer is over it, and a
scroll is moved to its centre.

Windows does not let a program send input to a window that runs as
administrator unless the program is elevated as well. A command aimed at such
a window may have no effect, and Lucid cannot always tell.

## Safety

Instant commands are ordinary executor actions. Each one passes the same
safety check as an action planned by the model: typing into a password field
or pressing a destructive key combination asks for confirmation in the
overlay, and is refused where no confirmation dialog exists (`lucid do`,
scheduled runs). After a confirmation Lucid gives the focus back to the target
window before it sends anything, and sends nothing if it cannot.
`executor.dry_run` and `--dry-run` apply to instant commands as well.

The fixed phrases are everyday commands: none of them quits an app, deletes a
file, sends or submits. Some still cannot be taken back everywhere (`close
tab` on a page with a half-filled form). Two commands take their content from
you and do whatever that content does: `press ...` sends exactly the keys you
name, and `click "..."` presses the control with that name.

The lines Lucid writes about an instant command (`[instant]`, the action log,
`--json`) carry the length of typed text, not the text. The request itself is
not hidden: it stays where you typed it, for example in your shell history.
Lines about switching windows name the window by its title.

Instant commands do not open a Step Gallery session and save no proof
screenshot, because they take none.

## When a command cannot run

- `[error] instant command not run: ...` means nothing was sent (no target
  window, focus could not be handed over, pointer over Lucid or not over the
  window named with `--window`, the named control or the middle of the target
  window covered by another window, confirmation denied, `again` with nothing
  to repeat or with a repeat that failed).
- If the first action could not be carried out at all (`switch to <name>`
  finds no such window, `click "<name>"` finds no control of that name in the
  target window, more than one, or a window it cannot read in full, an app is
  not installed), Lucid says so and, in the overlay and in `lucid exec`, hands
  the request to the model, which can look at the screen. `lucid do` exits
  with `1` instead.

## Settings

```yaml
instant:
  enabled: true                # false: every prompt goes to the model
  repeat_window_seconds: 15    # how long "again" remembers the last command
  scroll_notches: 3            # default amount for "scroll down" / "scroll up"

apps: {}                       # extra names for "open <name>" and open_app
```
