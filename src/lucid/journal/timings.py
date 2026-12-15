"""Read step timings out of a journal session and summarise them.

Every step the Execute loop records since 0.7.0 carries four numbers: how long
Lucid waited for the model, how long the safety check took, how long the
action itself took and how long observing the result took. ``lucid timings``
prints them per step and per phase, so "why was that slow" has an answer that
is measured on this machine instead of guessed.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import StepRecord
from .store import iter_sessions, read_session

PHASES = ("model_ms", "safety_ms", "action_ms", "observe_ms")


@dataclass(frozen=True)
class PhaseSummary:
    phase: str
    total_ms: float
    share: float
    median_ms: float
    p95_ms: float


@dataclass(frozen=True)
class SessionTimings:
    session: str
    steps: list[StepRecord] = field(default_factory=list)
    untimed: int = 0
    phases: list[PhaseSummary] = field(default_factory=list)
    total_ms: float = 0.0


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile; 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return float(ordered[min(rank, len(ordered)) - 1])


def step_total(record: StepRecord) -> float:
    return float(sum(record.timings.get(phase, 0.0) for phase in PHASES))


def summarise(session_dir: Path) -> SessionTimings:
    records = read_session(session_dir)
    timed = [record for record in records if record.timings]
    total = sum(step_total(record) for record in timed)
    phases: list[PhaseSummary] = []
    for phase in PHASES:
        # The model is asked once per turn and its time is charged to the
        # turn's first action; later actions of the turn hold 0 and would
        # drag the model's median down, so they are left out of its statistics.
        values = [float(record.timings.get(phase, 0.0)) for record in timed]
        if phase == "model_ms":
            values = [value for value in values if value > 0.0]
        phase_total = sum(values)
        phases.append(
            PhaseSummary(
                phase=phase,
                total_ms=phase_total,
                share=(phase_total / total) if total else 0.0,
                median_ms=percentile(values, 0.5),
                p95_ms=percentile(values, 0.95),
            )
        )
    return SessionTimings(
        session=session_dir.name,
        steps=timed,
        untimed=len(records) - len(timed),
        phases=phases,
        total_ms=total,
    )


def _loose(name: str) -> str:
    """Folder names spell a goal with underscores; let "my task" and "my-task" find it."""
    return re.sub(r"[\s_-]+", "_", name.strip().lower())


def find_session(journals_dir: Path, name: str | None = None) -> Path | None:
    """The newest session, or the newest one whose folder name contains ``name``."""
    wanted = _loose(name or "")
    for session in iter_sessions(journals_dir):
        if not wanted or wanted in _loose(session.name):
            return session
    return None


def render(summary: SessionTimings) -> str:
    lines = [
        f"session {summary.session}: {len(summary.steps)} timed step(s), "
        f"{summary.total_ms / 1000.0:.1f} s"
    ]
    if summary.untimed:
        lines.append(f"  {summary.untimed} step(s) have no timing data (recorded before 0.7.0)")
    if not summary.steps:
        return "\n".join(lines)
    lines.append("")
    lines.append(
        f"  {'#':>3}  {'action':<24}{'model':>8}{'safety':>8}{'action':>8}{'observe':>9}{'total':>9}"
    )
    for record in summary.steps:
        cells = [record.timings.get(phase, 0.0) for phase in PHASES]
        lines.append(
            f"  {record.id:>3}  {record.action_name[:23]:<24}"
            f"{cells[0]:>8.0f}{cells[1]:>8.0f}{cells[2]:>8.0f}{cells[3]:>9.0f}"
            f"{step_total(record):>9.0f}"
        )
    lines.append("")
    lines.append(f"  {'phase':<10}{'total ms':>10}{'share':>8}{'median':>9}{'p95':>9}")
    for phase in summary.phases:
        lines.append(
            f"  {phase.phase.removesuffix('_ms'):<10}{phase.total_ms:>10.0f}"
            f"{phase.share * 100:>7.0f}%{phase.median_ms:>9.0f}{phase.p95_ms:>9.0f}"
        )
    return "\n".join(lines)


def as_json(summary: SessionTimings) -> dict[str, Any]:
    return {
        "session": summary.session,
        "total_ms": round(summary.total_ms, 1),
        "untimed_steps": summary.untimed,
        "steps": [
            {
                "id": record.id,
                "action": record.action_name,
                **{phase: record.timings.get(phase, 0.0) for phase in PHASES},
                "total_ms": round(step_total(record), 1),
            }
            for record in summary.steps
        ],
        "phases": [
            {
                "phase": phase.phase,
                "total_ms": round(phase.total_ms, 1),
                "share": round(phase.share, 4),
                "median_ms": round(phase.median_ms, 1),
                "p95_ms": round(phase.p95_ms, 1),
            }
            for phase in summary.phases
        ],
    }
