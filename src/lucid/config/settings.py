"""Portable settings loaded from YAML inside the Lucid project.

Everything Lucid writes — settings, profile, memory, logs, screenshots,
workflows — stays under ``<lucid_root>/data`` so the whole tool is a single
movable folder with no APPDATA footprint. Set ``LUCID_DATA_DIR`` env var
to override (useful for CI or shared installs).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class ScreenshotSettings(BaseModel):
    max_width: int = 1024
    # Keep every captured screen as a PNG in screenshots/. Off by default since
    # 0.6.2: Lucid itself never reads these files back.
    persist: bool = False
    # Hours to keep files in screenshots/; 0 keeps them. Retention is enforced at
    # app start and before every Execute run (lucid.privacy.apply_retention).
    retention_hours: int = 24
    # Save the final screenshot of each Execute run to proofs/ as evidence of
    # what the desktop looked like when the task ended, and how long to keep it.
    save_proof: bool = True
    proof_retention_hours: int = Field(default=24, ge=0)
    blacklist_titles: list[str] = Field(
        default_factory=lambda: [
            "Bitwarden",
            "1Password",
            "KeePass",
            "Incognito",
            "Private Browsing",
        ]
    )


class SafetySettings(BaseModel):
    destructive_confirm: bool = True
    kill_switch_hotkey: str = "ctrl+shift+k"
    failsafe: bool = True
    pause_seconds: float = 0.1


class TelemetrySettings(BaseModel):
    enabled: bool = False
    endpoint: str | None = None


class RecorderSettings(BaseModel):
    capture_video: bool = False
    video_fps: int = 4
    max_duration_seconds: int = 300


class ExecutorSettings(BaseModel):
    max_steps: int = Field(default=50, ge=1, le=2000)
    step_timeout_seconds: float = Field(default=30.0, gt=0.0)
    retry_max_attempts: int = Field(default=3, ge=0)
    resilient_min_timeout: int = Field(default=600, ge=60)
    resilient_min_max_steps: int = Field(default=200, ge=1)
    # Preview mode: every action reports what it would do and nothing is sent
    # to the mouse, the keyboard, the clipboard or a shell. Execute stops after
    # the model's first planned step. Also set per run by ``--dry-run``.
    dry_run: bool = False


class BackendSettings(BaseModel):
    """Which LLM drives Answer/Teach/Execute.

    mode="api"       → direct Anthropic SDK. Needs the key in the OS keyring
                       (``lucid setup``) or LUCID_ANTHROPIC_API_KEY.
    mode="cli"       → Claude Code CLI subprocess (uses existing subscription).
    mode="lm_studio" → local LM Studio / Ollama / any OpenAI-compatible endpoint.
                       Zero API cost, fully offline. Configure url + model.
    mode="openai"    → OpenAI API (Chat Completions). Needs the key in the OS
                       keyring, LUCID_OPENAI_API_KEY or secrets_env_file.

    Third-party providers can register themselves through the
    ``lucid.llm.providers`` entry-point group.
    """

    mode: str = "api"
    cli_path: str | None = None
    # LM Studio / OpenAI-compatible local server
    lm_studio_url: str = "http://localhost:1234/v1"
    lm_studio_model: str = ""  # empty -> use the first model the local server reports
    lm_studio_api_key: str = "lm-studio"  # placeholder (LM Studio ignores it)
    # OpenAI API (mode="openai"). Claude model names in `model` / `execute_model`
    # fall back to openai_model, so switching modes needs no other change.
    openai_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-6.1-terra"
    # Sent as reasoning_effort; "none" answers at once. Empty leaves it out.
    openai_reasoning_effort: str = "none"

    # Extra free-form fields are tolerated so plugin backends can attach their
    # own config without modifying core. Schema-strict providers should still
    # validate inputs themselves.
    model_config = {"extra": "allow"}


class OverlaySettings(BaseModel):
    """How the Spotlight overlay looks and behaves."""

    opacity: float = 0.78  # 0.0 fully transparent → 1.0 fully opaque
    dock_corner: str = "top-right"  # "top-right" | "top-left" | "bottom-right" | "bottom-left"
    click_through_on_dock: bool = (
        False  # Dock'tayken altındaki pencereye tıklamaya izin ver (Ctrl+Alt+T toggle)
    )
    # ThoughtChain panel -- collapsible "live reasoning" view next to the
    # transcript pane. Off-by-default visibility is the button state, not the
    # capture: thoughts are always streamed; the user just chooses whether to
    # show them.
    show_thoughts: bool = True
    thought_history: int = Field(default=200, ge=20, le=2000)
    # Cursor Halo -- a brief radial flash painted at the click target right
    # after Lucid executes a coordinate action. Pure visual cue, no input.
    cursor_halo: bool = True
    halo_duration_ms: int = Field(default=450, ge=100, le=2000)
    halo_radius_px: int = Field(default=48, ge=12, le=200)


class MemorySettings(BaseModel):
    enabled: bool = True
    auto_fact_extract: bool = False
    max_facts: int = 2000
    max_files: int = 500
    max_task_patterns: int = 500


class CaptchaSettings(BaseModel):
    enabled: bool = True
    max_per_hour: int = Field(default=10, ge=0, le=1000)
    try_checkbox: bool = True
    try_image_challenge: bool = True
    try_audio_challenge: bool = True


class SchedulerSettings(BaseModel):
    """Background scheduler daemon timings."""

    poll_interval_seconds: int = Field(default=20, ge=1, le=3600)
    log_retention_days: int = Field(default=14, ge=0)


class GroundingSettings(BaseModel):
    """Set-of-Mark element detection configuration.

    mode="uia"            -> use only the Windows accessibility tree (free, fast)
    mode="uia+omniparser" -> fall back to the OmniParser model when UIA is sparse
    mode="off"            -> no element overlay; the model gets the raw screenshot
    """

    mode: str = "uia"
    label_color: str = "#00C853"
    label_size: int = Field(default=14, ge=8, le=64)
    min_uia_elements: int = Field(default=3, ge=0)
    omniparser_model_id: str = "microsoft/OmniParser-v2.0"


class CaptureSettings(BaseModel):
    """How visible the model is to the screen.

    mode="vision"   -> always send a screenshot
    mode="a11y_only"-> never send a screenshot, only the accessibility text tree
    mode="hybrid"   -> a11y first; screenshot only when a11y is sparse or a vision
                       call is explicitly requested
    """

    mode: str = "hybrid"
    cheap_mode: bool = False
    a11y_max_chars: int = Field(default=12000, ge=500)


class UpdaterSettings(BaseModel):
    enabled: bool = True
    channel: str = "stable"
    check_interval_hours: int = Field(default=24, ge=1)


class OCRSettings(BaseModel):
    enabled: bool = False  # requires optional `lucid[ocr]` extras
    engine: str = "easyocr"
    languages: list[str] = Field(default_factory=lambda: ["tr", "en"])


class VoiceSettings(BaseModel):
    """Voice mode for the overlay (optional ``voice`` extra). Off by default.

    ``mode="continuous"``: the mic button or ``toggle_hotkey`` turns listening
    on and off. While on, every sentence is turned into text when the speaker
    pauses for ``end_silence_ms`` and sent to the active mode without Enter;
    the chat shows it as a spoken user message. A lone "stop" word ("dur",
    "durdur", "iptal", "stop") works like the Stop button; any other sentence
    replaces the running task, as a typed prompt does. Pressing Esc twice
    within a second stops listening and the running task. Listening turns
    itself off after ``idle_off_minutes`` without speech (0: never).

    ``mode="push_to_talk"``: hold the mic button, or ``push_to_talk_key`` while
    the overlay has focus; on release the text lands in the prompt and the
    user presses Enter.

    Safety: risky-action confirmations cannot be given by voice unless
    ``confirm_by_voice`` is on, and even then only "allow once". While a
    confirmation dialog is open, spoken sentences are dropped (a stop word
    denies it). In Execute mode a spoken sentence is sent on its own only
    when ``auto_send_execute`` is on (off by default): otherwise it lands in
    the prompt and waits for Enter, so voices from a speaker, a video or a
    meeting cannot start an action that needs no confirmation. Lucid mutes
    the microphone while it speaks.

    Privacy: audio stays in memory. It is never written to disk, the log or
    the step journal; the log keeps only durations and text lengths. What is
    heard becomes text and goes to the selected model like a typed prompt.

    ``model`` is a faster-whisper model name (``small`` is about 484 MB on
    disk). With ``allow_download`` false the model is loaded only from the
    local Hugging Face cache, so Lucid never downloads it on its own.
    ``language`` empty follows the UI language (tr or en); ``auto`` lets the
    model detect it; a list such as ``tr,en`` detects among those only, for
    people who speak both (short commands are otherwise often taken for a
    third language). ``speak_replies`` reads a short form of the reply to a
    spoken request aloud with the system voices.
    """

    enabled: bool = False
    mode: str = "continuous"  # "continuous" | "push_to_talk"
    engine: str = "faster-whisper"
    model: str = "small"
    language: str = ""
    toggle_hotkey: str = "ctrl+alt+space"
    push_to_talk_key: str = "F9"
    end_silence_ms: int = Field(default=800, ge=200, le=5000)
    max_seconds: int = Field(default=60, ge=1, le=600)
    idle_off_minutes: int = Field(default=10, ge=0, le=1440)
    speak_replies: bool = True
    confirm_by_voice: bool = False
    auto_send_execute: bool = False
    device: str = "cpu"
    compute_type: str = "int8"
    allow_download: bool = False


class McpSettings(BaseModel):
    """Model Context Protocol bridge.

    When enabled, Lucid spawns each server listed in ``servers_file`` as a
    stdio subprocess and registers each of its tools as a Lucid action with
    the prefix ``mcp_<server>_<tool>``. The ExecuteMode tool list then sees
    them next to the desktop automation actions.
    """

    enabled: bool = False
    servers_file: Path = Field(default_factory=lambda: Path("data") / "mcp_servers.yaml")
    call_timeout_seconds: int = Field(default=30, ge=1, le=600)
    initialize_timeout_seconds: int = Field(default=15, ge=1, le=120)


class BrowserSettings(BaseModel):
    """Playwright-backed `browser_*` action group.

    Disabled by default so a vanilla install never spins up a Chromium
    instance the user didn't ask for. When enabled, the runtime launches
    a single shared browser context that all `browser_*` actions reuse
    until ExecuteMode resets or AppController shuts down.
    """

    enabled: bool = False
    headless: bool = False
    viewport_width: int = Field(default=1280, ge=320, le=4096)
    viewport_height: int = Field(default=800, ge=240, le=4096)
    default_timeout_ms: int = Field(default=8000, ge=500, le=120_000)
    user_agent: str | None = None
    locale: str = "tr-TR"


class JournalSettings(BaseModel):
    """Execute mode step journal: per-session before/after thumbnails on disk.

    The journal is what powers the Step Gallery panel in the overlay. It also
    survives the run, so the user can revisit a finished task and see exactly
    what Lucid touched at each step.

    ``record_text`` stores the text Lucid typed, and MCP tool arguments whose
    name looks like a secret (``password``, ``api_key`` ...), verbatim in
    ``index.jsonl``. Off by default because Lucid types passwords too; the
    journal then keeps only the length of the text.

    ``retention_hours`` deletes sessions older than that many hours; 0 keeps
    them until ``max_sessions`` pushes them out.
    """

    enabled: bool = True
    max_sessions: int = Field(default=30, ge=1, le=500)
    thumb_width: int = Field(default=480, ge=120, le=1920)
    webp_quality: int = Field(default=70, ge=10, le=100)
    record_text: bool = False
    retention_hours: int = Field(default=0, ge=0)


class InstantSettings(BaseModel):
    """Instant commands: short requests carried out without a model call.

    A prompt that is exactly a known phrase ("scroll down", "new tab",
    "sekmeyi kapat") is mapped straight to the matching action, through the
    same safety checks as every other action. Anything else goes to the model
    as before. Prefix a prompt with ``noinstant:`` to skip the lookup once.

    ``repeat_window_seconds`` is how long "again" / "tekrar" keeps repeating
    the previous instant command. ``scroll_notches`` is the scroll distance
    when the request names none.
    """

    enabled: bool = True
    repeat_window_seconds: float = Field(default=15.0, ge=0.0, le=600.0)
    scroll_notches: int = Field(default=3, ge=1, le=50)


class Settings(BaseModel):
    hotkey: str = "ctrl+alt+j"
    locale: str = ""  # empty -> i18n.init() resolves from env / OS / English
    provider: str = "anthropic"
    model: str = "claude-sonnet-5-5"
    execute_model: str = "claude-sonnet-5-5"
    execute_subagent_model: str = "claude-haiku-5-5"
    capture_a11y: bool = True
    auto_undo_on_stop: bool = False
    # Extra names for the ``open_app`` action, on top of the built-in list:
    # name -> executable, document, folder or protocol (``obsidian:``). The
    # target is opened with the Windows shell, without arguments.
    apps: dict[str, str] = Field(default_factory=dict)
    # A dotenv file you already keep (one NAME=value per line), read only when neither
    # the OS keyring nor LUCID_ANTHROPIC_API_KEY / LUCID_OPENAI_API_KEY has the key.
    # Only the variable named for that key is read: ANTHROPIC_API_KEY, OPENAI_API_KEY,
    # or the name given in ``secrets_env_names`` (key -> variable). Empty: not used.
    secrets_env_file: str = ""
    secrets_env_names: dict[str, str] = Field(default_factory=dict)

    screenshot: ScreenshotSettings = ScreenshotSettings()
    safety: SafetySettings = SafetySettings()
    telemetry: TelemetrySettings = TelemetrySettings()
    recorder: RecorderSettings = RecorderSettings()
    executor: ExecutorSettings = ExecutorSettings()
    backend: BackendSettings = BackendSettings()
    overlay: OverlaySettings = OverlaySettings()
    memory: MemorySettings = MemorySettings()
    captcha: CaptchaSettings = CaptchaSettings()
    ocr: OCRSettings = OCRSettings()
    scheduler: SchedulerSettings = SchedulerSettings()
    grounding: GroundingSettings = GroundingSettings()
    capture: CaptureSettings = CaptureSettings()
    updater: UpdaterSettings = UpdaterSettings()
    journal: JournalSettings = JournalSettings()
    browser: BrowserSettings = BrowserSettings()
    mcp: McpSettings = McpSettings()
    instant: InstantSettings = InstantSettings()
    voice: VoiceSettings = VoiceSettings()

    config_path: Path = Field(default_factory=lambda: _default_config_path())
    data_dir: Path = Field(default_factory=lambda: _default_data_dir())

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def screenshot_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def workflows_dir(self) -> Path:
        return self.data_dir / "workflows"

    @property
    def journals_dir(self) -> Path:
        return self.data_dir / "journals"

    @property
    def memory_db_path(self) -> Path:
        return self.data_dir / "memory.db"

    @property
    def profile_path(self) -> Path:
        return self.data_dir / "profile.yaml"

    @property
    def profile_example_path(self) -> Path:
        return _lucid_root() / "profile.example.yaml"

    @property
    def templates_dir(self) -> Path:
        return _lucid_root() / "src" / "lucid" / "templates"

    model_config = ConfigDict(arbitrary_types_allowed=True)


def _lucid_root() -> Path:
    """Absolute path of the Lucid project root (where pyproject.toml lives).

    Walks up from this file: settings.py → config → lucid → src → <root>.
    """
    return Path(__file__).resolve().parents[3]


def _default_data_dir() -> Path:
    # Explicit override always wins.
    env_dir = os.environ.get("LUCID_DATA_DIR")
    if env_dir:
        return Path(env_dir)

    # Portable mode: prefer <lucid_root>/data if the install tree is writable.
    root_data = _lucid_root() / "data"
    try:
        root_data.mkdir(parents=True, exist_ok=True)
        probe = root_data / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return root_data
    except OSError:
        pass

    # Fallback for read-only installs (pip / pipx global install).
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "Lucid"
    return Path.home() / ".lucid"


def _default_config_path() -> Path:
    return _default_data_dir() / "settings.yaml"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    path = _default_config_path()
    if path.exists():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        data.pop("config_path", None)
        data.pop("data_dir", None)
        return Settings(**data)
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    write_settings(settings)
    return settings


def write_settings(settings: Settings) -> None:
    path = settings.config_path
    path.parent.mkdir(parents=True, exist_ok=True)
    dump = settings.model_dump(mode="json", exclude={"config_path", "data_dir"})
    path.write_text(yaml.safe_dump(dump, sort_keys=False, allow_unicode=True), encoding="utf-8")
