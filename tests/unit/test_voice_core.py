"""Voice mode core: sentence boundaries, control words, speech-to-text filter,
microphone capture and the privacy rules. No real microphone or model: the
audio library and faster-whisper are replaced with stand-ins."""

from __future__ import annotations

import os
import re
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

from lucid.voice import intents, stt
from lucid.voice.device import open_within
from lucid.voice.listener import ContinuousListener, _level
from lucid.voice.recorder import Recorder
from lucid.voice.segmenter import Segmenter, SegmenterConfig

QUIET = 0.002
SPEECH = 0.2


def _feed(seg: Segmenter, kind: str, count: int, level: float) -> list[list]:
    """Feed ``count`` frames tagged (kind, i); return every finished utterance."""
    out = []
    for i in range(count):
        done = seg.feed((kind, i), level)
        if done is not None:
            out.append(done)
    return out


# ---------- segmenter ----------


def test_sentence_ends_after_the_configured_silence() -> None:
    seg = Segmenter(SegmenterConfig(end_silence_ms=300))
    assert _feed(seg, "q", 20, QUIET) == []
    assert _feed(seg, "s", 20, SPEECH) == []
    assert seg.in_speech
    done = _feed(seg, "e", 10, QUIET)
    assert len(done) == 1
    frames = done[0]
    # Pre-roll kept (the frames just before speech), all speech, then the silence.
    assert ("s", 0) in frames and ("s", 19) in frames
    assert frames[0][0] == "q"
    assert frames[-1] == ("e", 9)
    assert not seg.in_speech


def test_a_click_shorter_than_min_speech_is_dropped() -> None:
    seg = Segmenter(SegmenterConfig(end_silence_ms=300, min_speech_ms=300))
    _feed(seg, "q", 20, QUIET)
    _feed(seg, "s", 4, SPEECH)  # 120 ms
    assert _feed(seg, "e", 20, QUIET) == []
    assert not seg.in_speech


def test_a_quick_stop_word_is_kept_by_default() -> None:
    """A short "dur" (about 180 ms of voice) must reach the speech model."""
    seg = Segmenter(SegmenterConfig())
    _feed(seg, "q", 20, QUIET)
    _feed(seg, "s", 6, SPEECH)  # 180 ms
    assert len(_feed(seg, "e", 30, QUIET)) == 1


def test_a_knock_is_still_dropped_by_default() -> None:
    seg = Segmenter(SegmenterConfig())
    _feed(seg, "q", 20, QUIET)
    _feed(seg, "s", 3, SPEECH)  # 90 ms
    assert _feed(seg, "e", 30, QUIET) == []


def test_one_loud_frame_does_not_start_a_sentence() -> None:
    seg = Segmenter(SegmenterConfig(start_frames=2))
    _feed(seg, "q", 10, QUIET)
    seg.feed(("s", 0), SPEECH)
    seg.feed(("q", 99), QUIET)
    assert not seg.in_speech


def test_a_long_sentence_is_cut_at_max_seconds() -> None:
    seg = Segmenter(SegmenterConfig(max_seconds=1.0))
    _feed(seg, "q", 10, QUIET)
    done = _feed(seg, "s", 100, SPEECH)
    assert done, "speech longer than max_seconds must come back without a pause"
    assert len(done[0]) == 1000 // 30


def test_a_steady_hum_stops_counting_as_speech() -> None:
    """A fan or air conditioning louder than min_level from the very start."""
    seg = Segmenter(SegmenterConfig())
    found = _feed(seg, "h", 3000, 0.05)  # 90 s of hum
    assert len(found) <= 1
    assert not seg.in_speech
    assert seg.threshold() > 0.05
    # The last minute of hum produced nothing.
    assert _feed(seg, "h2", 2000, 0.05) == []


def test_speech_after_the_hum_stops_is_heard() -> None:
    seg = Segmenter(SegmenterConfig(end_silence_ms=300))
    _feed(seg, "h", 3000, 0.05)
    _feed(seg, "q", 20, QUIET)  # hum gone: the floor drops at once
    _feed(seg, "s", 20, SPEECH)
    assert len(_feed(seg, "e", 15, QUIET)) == 1


def test_reset_drops_the_sentence_in_progress() -> None:
    seg = Segmenter()
    _feed(seg, "q", 10, QUIET)
    _feed(seg, "s", 10, SPEECH)
    seg.reset()
    assert not seg.in_speech
    assert seg.flush() is None


def test_flush_returns_a_long_enough_sentence() -> None:
    seg = Segmenter()
    _feed(seg, "q", 10, QUIET)
    _feed(seg, "s", 20, SPEECH)
    assert seg.flush() is not None


def test_level_is_rms() -> None:
    assert _level(np.zeros(480, dtype=np.float32)) == 0.0
    assert _level(np.full((480, 1), 0.5, dtype=np.float32)) == pytest.approx(0.5)
    assert _level(np.zeros(0, dtype=np.float32)) == 0.0


# ---------- control words ----------


@pytest.mark.parametrize("text", ["dur", "Dur.", "DURDUR!", "iptal", "Stop", "  stop  "])
def test_stop_words(text: str) -> None:
    assert intents.is_stop(text)


@pytest.mark.parametrize("text", ["dur ve kaydet", "durum ne", "stop the music", "", "iptal et"])
def test_sentences_containing_a_stop_word_are_instructions(text: str) -> None:
    assert not intents.is_stop(text)


def test_turkish_capital_i_folds_correctly() -> None:
    assert intents.normalize("İPTAL") == "iptal"
    assert intents.normalize("HAYIR") == "hayır"
    assert intents.is_deny("HAYIR!")
    assert intents.is_confirm("Onaylıyorum.")
    assert intents.is_confirm("İzin ver")


def test_stop_words_also_deny_but_never_confirm() -> None:
    for word in intents.STOP_PHRASES:
        assert intents.is_deny(word)
        assert not intents.is_confirm(word)
    assert not (intents.CONFIRM_PHRASES & intents.DENY_PHRASES)


# ---------- speech-to-text ----------


def test_language_follows_the_ui_unless_set() -> None:
    assert stt.resolve_language("", "tr") == "tr"
    assert stt.resolve_language("", "en-US") == "en"
    assert stt.resolve_language("", "de") is None
    assert stt.resolve_language("auto", "tr") is None
    assert stt.resolve_language("DE", "tr") == "de"
    assert stt.resolve_language("TR, en", "de") == "tr,en"


class _Seg:
    def __init__(self, text: str, no_speech: float = 0.0, logprob: float = -0.2) -> None:
        self.text = text
        self.no_speech_prob = no_speech
        self.avg_logprob = logprob


class _FakeModel:
    def __init__(self, segments: list[_Seg], language: str = "tr", probs=None) -> None:
        self.segments = segments
        self.language = language
        self.probs = probs
        self.calls: list[dict] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append({"audio": audio, **kwargs})
        asked = kwargs.get("language")
        if asked:
            return iter(self.segments), types.SimpleNamespace(
                language=asked, all_language_probs=None
            )
        return iter(self.segments), types.SimpleNamespace(
            language=self.language, all_language_probs=self.probs
        )


def _transcriber(model: _FakeModel) -> stt.Transcriber:
    tr = stt.Transcriber()
    tr._model = model  # noqa: SLF001 -- skip loading a real model
    return tr


def test_transcribe_joins_segments_and_reports_the_language() -> None:
    model = _FakeModel([_Seg(" Not defterini "), _Seg("aç. ")])
    result = _transcriber(model).transcribe_detail(np.zeros(16000, np.float32), None)
    assert result.text == "Not defterini aç."
    assert result.language == "tr"
    call = model.calls[0]
    assert isinstance(call["audio"], np.ndarray), "audio goes in as an array, never a path"
    assert call["vad_filter"] is True


def test_a_language_list_keeps_a_detected_listed_language() -> None:
    model = _FakeModel([_Seg("Open notepad")], language="en")
    result = _transcriber(model).transcribe_detail(np.zeros(10, np.float32), "tr,en")
    assert result.language == "en"
    assert [c["language"] for c in model.calls] == [None]


def test_a_language_list_redoes_a_sentence_taken_for_another_language() -> None:
    """Short Turkish commands were detected as Romanian or Japanese in the measurement."""
    probs = [("ja", 0.41), ("tr", 0.33), ("en", 0.08)]
    model = _FakeModel([_Seg("Sesi biraz kıs.")], language="ja", probs=probs)
    result = _transcriber(model).transcribe_detail(np.zeros(10, np.float32), "tr,en")
    assert result.language == "tr"
    assert [c["language"] for c in model.calls] == [None, "tr"]


def test_a_one_language_list_is_a_fixed_language() -> None:
    model = _FakeModel([_Seg("aç")])
    _transcriber(model).transcribe_detail(np.zeros(10, np.float32), "tr,")
    assert [c["language"] for c in model.calls] == ["tr"]


def test_segments_the_model_marks_as_noise_are_dropped() -> None:
    model = _FakeModel([_Seg("gerçek söz"), _Seg("uydurma", no_speech=0.9, logprob=-1.5)])
    assert _transcriber(model).transcribe(np.zeros(10, np.float32), "tr") == "gerçek söz"


@pytest.mark.parametrize(
    "text", ["İzlediğiniz için teşekkürler.", "Thanks for watching!", "Altyazı M.K.", "..."]
)
def test_well_known_invented_sentences_are_dropped(text: str) -> None:
    model = _FakeModel([_Seg(text)])
    assert _transcriber(model).transcribe(np.zeros(10, np.float32), "tr") == ""


def test_missing_model_without_download_raises_model_not_available(monkeypatch) -> None:
    calls: list[dict] = []

    class _Whisper:
        def __init__(self, name, **kwargs):
            calls.append({"name": name, **kwargs})
            raise OSError("not in cache")

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=_Whisper))
    tr = stt.Transcriber(model="small", allow_download=False)
    with pytest.raises(stt.ModelNotAvailable):
        tr.preload()
    assert calls[0]["local_files_only"] is True


# ---------- speech-to-text on an NVIDIA card ----------


def _nvidia(monkeypatch, root: Path, libraries=stt.CUDA_LIBRARIES) -> list[str]:
    """A stand-in ``nvidia`` package under ``root`` with the given ``bin`` folders."""
    folders = []
    for name in libraries:
        folder = root / "nvidia" / name / "bin"
        folder.mkdir(parents=True)
        folders.append(str(folder))
    package = types.ModuleType("nvidia")
    package.__path__ = [str(root / "nvidia")]
    monkeypatch.setitem(sys.modules, "nvidia", package)
    return folders


def _on(monkeypatch, platform: str) -> None:
    monkeypatch.setattr(stt, "sys", types.SimpleNamespace(platform=platform))


def test_cuda_folders_go_on_this_process_path_once(monkeypatch, tmp_path) -> None:
    folders = _nvidia(monkeypatch, tmp_path)
    _on(monkeypatch, "win32")
    monkeypatch.setenv("PATH", "earlier")
    assert stt.add_cuda_library_dirs("cuda") == folders
    assert os.environ["PATH"] == os.pathsep.join([*folders, "earlier"])
    assert stt.add_cuda_library_dirs("cuda") == [], "a second load adds nothing"
    assert os.environ["PATH"].count(folders[0]) == 1


def test_a_cuda_folder_already_on_path_is_not_added_again(monkeypatch, tmp_path) -> None:
    folders = _nvidia(monkeypatch, tmp_path)
    _on(monkeypatch, "win32")
    monkeypatch.setenv("PATH", os.pathsep.join(["earlier", folders[0]]))
    assert stt.add_cuda_library_dirs("cuda") == folders[1:]


def test_only_cuda_folders_that_exist_are_added(monkeypatch, tmp_path) -> None:
    folders = _nvidia(monkeypatch, tmp_path, libraries=("cublas",))
    _on(monkeypatch, "win32")
    monkeypatch.setenv("PATH", "earlier")
    assert stt.add_cuda_library_dirs("cuda") == folders


def test_other_nvidia_packages_stay_off_the_path(monkeypatch, tmp_path) -> None:
    folders = _nvidia(monkeypatch, tmp_path, libraries=("cublas", "cuda_nvrtc", "cufft"))
    _on(monkeypatch, "win32")
    monkeypatch.setenv("PATH", "earlier")
    assert stt.add_cuda_library_dirs("cuda") == folders[:2], "only the libraries Lucid names"
    assert folders[2] not in os.environ["PATH"]


@pytest.mark.parametrize(("platform", "device"), [("win32", "cpu"), ("linux", "cuda")])
def test_path_is_left_alone_off_windows_or_off_the_card(
    monkeypatch, tmp_path, platform: str, device: str
) -> None:
    _nvidia(monkeypatch, tmp_path)
    _on(monkeypatch, platform)
    monkeypatch.setenv("PATH", "earlier")
    assert stt.add_cuda_library_dirs(device) == []
    assert os.environ["PATH"] == "earlier"


def test_without_the_cuda_extra_path_is_left_alone(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "nvidia", None)  # import fails
    _on(monkeypatch, "win32")
    monkeypatch.setenv("PATH", "earlier")
    assert stt.add_cuda_library_dirs("cuda") == []
    assert os.environ["PATH"] == "earlier"


def _whisper(monkeypatch, *, cuda_error=None, warm_up_error=None, missing=False):
    """Stand-in faster_whisper; returns the list of calls the model received."""
    calls: list[dict] = []

    class _Whisper:
        def __init__(self, name, **kwargs):
            calls.append({"load": kwargs["device"], **kwargs})
            if missing:
                raise OSError("not in cache")
            if kwargs["device"] == "cuda" and cuda_error is not None:
                raise cuda_error

        def detect_language(self, audio):
            calls.append({"warm_up": len(audio)})
            if warm_up_error is not None:
                raise warm_up_error
            return "en", 1.0, []

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=_Whisper))
    monkeypatch.setattr(stt, "add_cuda_library_dirs", lambda device: calls.append({"path": device}))
    return calls


def test_a_working_card_keeps_the_settings(monkeypatch, caplog) -> None:
    calls = _whisper(monkeypatch)
    caplog.set_level("INFO")
    tr = stt.Transcriber(model="large-v3", device="cuda", compute_type="int8_float16")
    tr.preload()
    assert calls[0] == {"path": "cuda"}, "PATH is prepared before the model loads"
    assert [c.get("load") for c in calls if "load" in c] == ["cuda"]
    assert {"warm_up": 16000} in calls
    assert (tr.device, tr.compute_type, tr.fallback_reason) == ("cuda", "int8_float16", None)
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


@pytest.mark.parametrize("where", ["load", "warm_up"])
def test_a_card_that_fails_falls_back_to_cpu_int8(monkeypatch, caplog, where: str) -> None:
    error = RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
    if where == "load":
        calls = _whisper(monkeypatch, cuda_error=error)
    else:
        calls = _whisper(monkeypatch, warm_up_error=error)
    caplog.set_level("INFO")
    tr = stt.Transcriber(model="large-v3", device="cuda", compute_type="int8_float16")
    tr.preload()
    loads = [(c["load"], c["compute_type"]) for c in calls if "load" in c]
    assert loads == [("cuda", "int8_float16"), ("cpu", "int8")]
    assert (tr.device, tr.compute_type, tr.fallback_reason) == ("cpu", "int8", "RuntimeError")
    lines = [r.getMessage() for r in caplog.records if r.name == "lucid.voice.stt"]
    assert lines == [
        "speech model large-v3 could not run on cuda (RuntimeError: cublas64_12.dll); using cpu int8"
    ]
    assert "is not found" not in caplog.text, "the error name and the library file, not the text"


@pytest.mark.parametrize(
    ("message", "logged"),
    [
        (
            r"Could not load C:\Users\someone\.venv\nvidia\cudnn\bin\cudnn_ops64_9.dll (error 126)",
            "RuntimeError: cudnn_ops64_9.dll",
        ),
        (
            "/home/someone/.venv/nvidia/cudnn/lib/libcudnn_ops.so.9: cannot open",
            "RuntimeError: libcudnn_ops.so.9",
        ),
        ("CUDA failed with error out of memory", "RuntimeError"),
    ],
)
def test_the_fallback_line_names_the_library_file_but_no_folder(
    monkeypatch, caplog, message: str, logged: str
) -> None:
    _whisper(monkeypatch, warm_up_error=RuntimeError(message))
    caplog.set_level("INFO")
    stt.Transcriber(model="large-v3", device="cuda", compute_type="int8_float16").preload()
    lines = [r.getMessage() for r in caplog.records if r.name == "lucid.voice.stt"]
    assert lines == [f"speech model large-v3 could not run on cuda ({logged}); using cpu int8"]
    assert "someone" not in caplog.text
    assert "out of memory" not in caplog.text


def test_a_missing_model_on_the_card_is_still_model_not_available(monkeypatch) -> None:
    calls = _whisper(monkeypatch, missing=True)
    tr = stt.Transcriber(model="large-v3", device="cuda", compute_type="int8_float16")
    with pytest.raises(stt.ModelNotAvailable):
        tr.preload()
    assert tr.fallback_reason is None
    assert all(c["local_files_only"] is True for c in calls if "load" in c)


def test_the_cpu_path_has_no_warm_up_and_no_second_try(monkeypatch) -> None:
    calls = _whisper(monkeypatch)
    stt.Transcriber(model="small").preload()
    assert [c for c in calls if "load" in c or "warm_up" in c] == [
        {"load": "cpu", "device": "cpu", "compute_type": "int8", "local_files_only": True}
    ]

    failing = _whisper(monkeypatch, missing=True)
    with pytest.raises(OSError, match="not in cache"):
        stt.Transcriber(model="small", allow_download=True).preload()
    assert len([c for c in failing if "load" in c]) == 1


def test_the_transcript_never_reaches_the_log(caplog) -> None:
    caplog.set_level("DEBUG")
    said = "kredi kartı numaram bir iki üç"
    _transcriber(_FakeModel([_Seg(said)])).transcribe(np.zeros(10, np.float32), "tr")
    assert said not in caplog.text
    assert "chars=" in caplog.text


# ---------- capture ----------


class _FakeStream:
    instances: list[_FakeStream] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.started = False
        self.closed = False
        _FakeStream.instances.append(self)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_sounddevice(monkeypatch):
    _FakeStream.instances = []
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=_FakeStream))
    return _FakeStream


def test_recorder_caps_audio_at_max_seconds(fake_sounddevice) -> None:
    rec = Recorder(max_seconds=1.0, sample_rate=100)
    rec.start()
    stream = fake_sounddevice.instances[0]
    assert stream.kwargs["samplerate"] == 100 and stream.kwargs["channels"] == 1
    for _ in range(3):
        rec._on_audio(np.ones((60, 1), np.float32), 60, None, None)  # noqa: SLF001
    audio, seconds = rec.stop()
    assert rec.truncated
    assert seconds == pytest.approx(1.0)
    assert audio.shape == (100,)
    assert stream.closed and not rec.recording


def test_recorder_discard_drops_the_audio(fake_sounddevice) -> None:
    rec = Recorder(max_seconds=1.0, sample_rate=100)
    rec.start()
    rec._on_audio(np.ones((50, 1), np.float32), 50, None, None)  # noqa: SLF001
    rec.discard()
    audio, seconds = rec.stop()
    assert seconds == 0 and audio.size == 0


def _frame(level: float, n: int = 480) -> np.ndarray:
    return np.full((n, 1), level, dtype=np.float32)


def test_listener_hands_over_one_sentence(fake_sounddevice) -> None:
    heard: list[tuple] = []
    listener = ContinuousListener(
        lambda audio, secs: heard.append((audio, secs)), SegmenterConfig(end_silence_ms=300)
    )
    listener.start()
    stream = fake_sounddevice.instances[0]
    assert stream.kwargs["blocksize"] == 480 and stream.kwargs["samplerate"] == 16000
    for level, count in ((QUIET, 20), (SPEECH, 20), (QUIET, 15)):
        for _ in range(count):
            listener._on_audio(_frame(level), 480, None, None)  # noqa: SLF001
    assert len(heard) == 1
    audio, secs = heard[0]
    assert audio.ndim == 1 and audio.dtype == np.float32
    assert secs == pytest.approx(len(audio) / 16000)
    listener.stop()
    assert stream.closed and not listener.listening


def test_listener_ignores_everything_while_muted(fake_sounddevice) -> None:
    now = [100.0]
    heard: list = []
    listener = ContinuousListener(
        lambda a, s: heard.append(a),
        SegmenterConfig(end_silence_ms=300),
        mute_tail_ms=400,
        clock=lambda: now[0],
    )
    listener.start()
    listener.mute()
    for level, count in ((QUIET, 20), (SPEECH, 20), (QUIET, 15)):
        for _ in range(count):
            listener._on_audio(_frame(level), 480, None, None)  # noqa: SLF001
    assert heard == []
    listener.unmute()
    assert listener.muted, "the tail after Lucid stops talking is still muted"
    now[0] += 0.5
    assert not listener.muted


# ---------- opening the device ----------


def test_open_within_returns_once_the_device_is_open() -> None:
    calls: list[str] = []
    open_within(lambda: calls.append("start"), lambda: calls.append("close"), timeout=2)
    assert calls == ["start"]


def test_open_within_raises_the_device_error() -> None:
    def start() -> None:
        raise OSError("no input device")

    closed: list[bool] = []
    with pytest.raises(OSError, match="no input device"):
        open_within(start, lambda: closed.append(True), timeout=2)
    assert closed == []


def test_open_within_gives_up_and_closes_a_late_device() -> None:
    release, closed = threading.Event(), threading.Event()

    def start() -> None:
        release.wait(5)

    with pytest.raises(TimeoutError):
        open_within(start, closed.set, timeout=0.1)
    assert not closed.is_set()
    release.set()
    assert closed.wait(2), "a device that opens after the timeout is closed at once"


def test_open_within_does_not_close_a_device_that_failed_late() -> None:
    release, finished = threading.Event(), threading.Event()
    closed: list[bool] = []

    def start() -> None:
        release.wait(5)
        finished.set()
        raise OSError("gone")

    with pytest.raises(TimeoutError):
        open_within(start, lambda: closed.append(True), timeout=0.1)
    release.set()
    assert finished.wait(2)
    time.sleep(0.05)
    assert closed == []


# ---------- privacy ----------

VOICE_SOURCES = [
    Path(__file__).parents[2] / "src" / "lucid" / "voice",
    Path(__file__).parents[2] / "src" / "lucid" / "ui" / "voice_input.py",
    Path(__file__).parents[2] / "src" / "lucid" / "hotkey" / "esc_watch.py",
]


def _voice_files() -> list[Path]:
    files: list[Path] = []
    for item in VOICE_SOURCES:
        files.extend(sorted(item.glob("*.py")) if item.is_dir() else [item])
    return files


def test_voice_code_has_no_way_to_write_audio_to_disk() -> None:
    """Static guard: no file writes, no audio file libraries in the voice code."""
    forbidden = re.compile(
        r"\bopen\(|write_bytes|write_text|\bwave\b|soundfile|scipy\.io|tempfile|np\.save|\.tofile\("
    )
    files = _voice_files()
    assert len(files) >= 8
    for path in files:
        source = path.read_text(encoding="utf-8")
        assert not forbidden.search(source), f"{path.name} may write to disk"
