"""Open the input device without freezing the caller.

Some audio drivers never return from opening a stream (a webcam microphone
in a bad state did this on every Windows host API). Opening it on the Qt
main thread would freeze the whole overlay, so ``open_within`` opens it on
a helper thread and gives up after ``timeout`` seconds. If the device opens
after the caller has given up, it is closed at once, so the microphone is
never left on without the user knowing.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger("lucid.voice.device")

# Seconds to wait for the input device to open before reporting an error.
OPEN_TIMEOUT = 5.0


def open_within(
    start: Callable[[], None],
    close: Callable[[], None],
    timeout: float = OPEN_TIMEOUT,
) -> None:
    """Run ``start`` on a helper thread; raise ``TimeoutError`` if it is not done in time.

    An exception from ``start`` is raised here. When ``start`` finishes only
    after the timeout, ``close`` is called on the helper thread.
    """
    done = threading.Event()
    lock = threading.Lock()
    state: dict[str, object] = {"finished": False, "abandoned": False, "error": None}

    def run() -> None:
        error: BaseException | None = None
        try:
            start()
        except BaseException as exc:
            error = exc
        with lock:
            state["finished"] = True
            state["error"] = error
            late = bool(state["abandoned"])
        if late and error is None:
            log.warning("input device opened after the timeout; closing it")
            try:
                close()
            except Exception as exc:
                log.warning("late input device could not be closed (%s)", type(exc).__name__)
        done.set()

    threading.Thread(target=run, name="lucid-voice-open", daemon=True).start()
    done.wait(timeout)
    with lock:
        if not state["finished"]:
            state["abandoned"] = True
            raise TimeoutError(f"input device did not open within {timeout:g} s")
        error = state["error"]
    if isinstance(error, BaseException):
        raise error
