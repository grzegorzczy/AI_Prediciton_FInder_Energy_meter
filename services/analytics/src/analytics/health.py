"""Znacznik żywotności (jak w ingest, U4): plik aktualizowany w pętli; `healthy` = „pętla żyje”, nie „baza działa”.
`python -m analytics.health` kończy się kodem 0, gdy znacznik jest świeższy niż limit."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

DEFAULT_PATH = "/tmp/analytics.health"
MAX_AGE_S = 180.0          # pełny przebieg historii przy starcie trwa dłużej niż pętla – znacznik odświeżany w trakcie


def touch(path: str | Path = DEFAULT_PATH) -> None:
    path = Path(path)
    path.touch(exist_ok=True)
    os.utime(path, None)


def is_fresh(path: str | Path = DEFAULT_PATH, max_age_s: float = MAX_AGE_S) -> bool:
    try:
        return time.time() - os.path.getmtime(path) < max_age_s
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(0 if is_fresh(os.environ.get("HEALTH_FILE", DEFAULT_PATH)) else 1)
