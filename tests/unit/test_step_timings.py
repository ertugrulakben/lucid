"""Per-step timings: recorded by the Execute loop, summarised by ``lucid timings``."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from lucid.journal import StepJournal
from lucid.journal.models import StepRecord
from lucid.journal.timings import (
    PHASES,
    as_json,
    find_session,
    percentile,
    render,
    step_total,
    summarise,
)

from .test_execute_stream_protocol import _run_one_step


def _session(journals: Path, goal: str, rows: list[dict[str, float] | None]) -> Path:
    journal = StepJournal.open_session(journals, goal)
    for index, timings in enumerate(rows, start=1):
        journal.record(
            action_name=f"action_{index}",
            params={},
            before_image=None,
            after_image=None,
            outcome="ok",
            timings=timings,
        )
    return journal.session_dir


def test_rows_written_before_timings_existed_still_load() -> None:
    old_row = {"id": 1, "ts": 1.0, "action_name": "key", "params": {"keys": ["ctrl", "t"]}}
    record = StepRecord.model_validate(old_row)
    assert record.timings == {}
    assert step_total(record) == 0.0


def test_the_execute_loop_records_where_each_step_spent_its_time(tmp_path, monkeypatch) -> None:
    _chunks, session_dir = _run_one_step(tmp_path, monkeypatch)
    rows = [
        json.loads(line)
        for line in (session_dir / "index.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 1
    timings = rows[0]["timings"]
    assert set(timings) == set(PHASES)
    assert all(isinstance(value, float) and value >= 0.0 for value in timings.values())


def test_percentile_is_nearest_rank() -> None:
    assert percentile([], 0.5) == 0.0
    assert percentile([7.0], 0.95) == 7.0
    values = [float(n) for n in range(1, 11)]
    assert percentile(values, 0.5) == 5.0
    assert percentile(values, 0.95) == 10.0
    assert percentile(list(reversed(values)), 0.1) == 1.0


def test_summary_adds_up(tmp_path) -> None:
    session = _session(
        tmp_path / "journals",
        "open the report",
        [
            {"model_ms": 2000.0, "safety_ms": 1.0, "action_ms": 100.0, "observe_ms": 400.0},
            # Second action of the same model turn: no model time of its own.
            {"model_ms": 0.0, "safety_ms": 1.0, "action_ms": 50.0, "observe_ms": 300.0},
            {"model_ms": 4000.0, "safety_ms": 2.0, "action_ms": 150.0, "observe_ms": 500.0},
            None,
        ],
    )
    summary = summarise(session)

    assert len(summary.steps) == 3
    assert summary.untimed == 1
    assert summary.total_ms == 7504.0
    phases = {phase.phase: phase for phase in summary.phases}
    assert list(phases) == list(PHASES)
    assert phases["model_ms"].total_ms == 6000.0
    # The zero of the second action is not a measurement of the model.
    assert phases["model_ms"].median_ms == 2000.0
    assert phases["model_ms"].p95_ms == 4000.0
    assert phases["action_ms"].median_ms == 100.0
    assert phases["observe_ms"].total_ms == 1200.0
    assert round(sum(phase.share for phase in summary.phases), 6) == 1.0


def test_a_session_without_timings_is_reported_as_such(tmp_path) -> None:
    session = _session(tmp_path / "journals", "old run", [None, None])
    summary = summarise(session)

    assert summary.steps == []
    assert summary.untimed == 2
    assert summary.total_ms == 0.0
    assert all(phase.share == 0.0 for phase in summary.phases)
    text = render(summary)
    assert "0 timed step(s)" in text
    assert "2 step(s) have no timing data" in text


def test_render_and_json_carry_the_same_numbers(tmp_path) -> None:
    session = _session(
        tmp_path / "journals",
        "two steps",
        [
            {"model_ms": 1500.0, "safety_ms": 0.5, "action_ms": 80.0, "observe_ms": 420.0},
            {"model_ms": 2500.0, "safety_ms": 0.5, "action_ms": 120.0, "observe_ms": 380.0},
        ],
    )
    summary = summarise(session)
    text = render(summary)
    payload = as_json(summary)

    assert f"session {session.name}: 2 timed step(s), 5.0 s" in text
    assert "action_1" in text and "action_2" in text
    for word in ("model", "safety", "action", "observe", "median", "p95"):
        assert word in text
    assert payload["session"] == session.name
    assert payload["total_ms"] == 5001.0
    assert [step["action"] for step in payload["steps"]] == ["action_1", "action_2"]
    assert payload["steps"][0]["total_ms"] == 2000.5
    assert {phase["phase"] for phase in payload["phases"]} == set(PHASES)
    json.dumps(payload)


def _run_cli(*args: str) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "lucid", *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return result.returncode, result.stdout


def test_cli_with_no_sessions() -> None:
    rc, out = _run_cli("timings")
    assert rc == 2
    assert "no recorded session" in out

    rc, out = _run_cli("timings", "--list")
    assert rc == 0
    assert "No recorded sessions yet." in out

    rc, out = _run_cli("timings", "--list", "--json")
    assert rc == 0
    assert json.loads(out) == {"sessions": []}


def test_cli_prints_the_latest_session(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "cli-data"
    monkeypatch.setenv("LUCID_DATA_DIR", str(data_dir))
    session = _session(
        data_dir / "journals",
        "cli run",
        [{"model_ms": 900.0, "safety_ms": 0.0, "action_ms": 60.0, "observe_ms": 40.0}],
    )

    rc, out = _run_cli("timings")
    assert rc == 0
    assert f"session {session.name}: 1 timed step(s), 1.0 s" in out

    rc, out = _run_cli("timings", "cli-run", "--json")
    assert rc == 0
    assert json.loads(out)["total_ms"] == 1000.0

    rc, out = _run_cli("timings", "--list")
    assert rc == 0
    assert out.split() == [session.name]

    rc, out = _run_cli("--help")
    assert rc == 0
    assert "timings" in out.split()


def test_find_session_picks_the_newest_or_the_named_one(tmp_path) -> None:
    journals = tmp_path / "journals"
    assert find_session(journals) is None

    first = _session(journals, "alpha task", [None])
    second = _session(journals, "beta task", [None])
    newest = sorted([first, second], key=lambda path: path.name)[-1]

    assert find_session(journals) == newest
    assert find_session(journals, "alpha") == first
    assert find_session(journals, "Alpha Task") == first
    assert find_session(journals, "alpha-task") == first
    assert find_session(journals, second.name.upper()) == second
    assert find_session(journals, "no such session") is None
