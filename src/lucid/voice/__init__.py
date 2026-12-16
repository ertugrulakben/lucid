"""Voice mode: continuous listening, push-to-talk, local speech-to-text.

- ``listener`` + ``segmenter``: open microphone, sentence boundaries by silence.
- ``recorder``: push-to-talk capture.
- ``device``: opens the input device with a time limit, so a hung driver
  cannot freeze the overlay.
- ``stt``: faster-whisper, run locally on an in-memory array.
- ``intents``: the spoken stop word and (only when allowed) confirm/deny.
- ``speaker``: short replies read aloud with the operating system's voices.

Capture and speech-to-text need the optional ``voice`` extra
(``uv sync --extra voice``). Without it ``recorder.is_available()`` /
``stt.is_available()`` return False and the overlay keeps its mic button
disabled; nothing else changes.
"""
