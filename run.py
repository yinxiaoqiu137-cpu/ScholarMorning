"""Convenient entry point that works from any working directory, including silent pythonw.exe runs."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ensure_streams_for_pythonw() -> None:
    """Redirect None stdout/stderr under Windows pythonw.exe to logs/background.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = ROOT / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = open(log_dir / "background.log", "a", encoding="utf-8")
    except OSError:
        fh = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh


_ensure_streams_for_pythonw()

from q1_digest.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
