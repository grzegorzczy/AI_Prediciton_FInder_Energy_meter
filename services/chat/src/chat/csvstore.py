"""Pliki CSV do pobrania z okna czatu (D8, D10, k6): raport T10 i pełna tabela odpowiedzi („reszta w CSV”).

* Katalog w wolumenie usługi chat (web.state_dir/csv) – przeżywa restart; nic poza tym katalogiem.
* Nazwa pliku na dysku = losowy token (secrets, 24 znaki base64url) – adres /api/csv/<token> nie da się zgadnąć ani nie zdradza
  pytania; nazwa do pobrania (Content-Disposition) – osobno, w pliku <token>.json, tylko znaki ASCII [A-Za-z0-9._-].
* Ważność: limits.csv_valid_days (7 dni) od zapisu. Po terminie plik znika (sprzątanie przy starcie i przy każdym
  zapisie); pobranie po terminie → „plik wygasł”, nawet gdyby sprzątanie jeszcze nie przeszło.
* Treść: tekst gotowy z narzędzia T10 (separator „;”, przecinek dziesiętny, UTF-8 z BOM – tools/reports.to_csv) albo tabela
  odpowiedzi tym samym formatem.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

TOKEN = re.compile(r"^[A-Za-z0-9_-]{24}$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
MAX_BYTES = 20 << 20                  # 20 MB – raport godzinowy z 31 dni dla kilku urządzeń to kilkaset kB


class CsvExpired(Exception):
    """Plik był, ale minął termin ważności (albo zniknął przy sprzątaniu)."""


@dataclass(frozen=True)
class CsvFile:
    token: str
    filename: str                     # nazwa do pobrania
    created: datetime
    expires: datetime
    path: Path


def safe_filename(name: str) -> str:
    base = _SAFE_NAME.sub("_", name or "").strip("._") or "odpowiedz"
    if not base.lower().endswith(".csv"):
        base += ".csv"
    return base[:100]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CsvStore:
    def __init__(self, directory: str | os.PathLike, valid_days: int, *, clock: Callable[[], datetime] = _utcnow):
        if int(valid_days) <= 0:
            raise ValueError("valid_days: dodatnia liczba dni")
        self.dir = Path(directory)
        self.valid = timedelta(days=int(valid_days))
        self.valid_days = int(valid_days)
        self._clock = clock
        self._lock = threading.Lock()

    def save(self, content: str, filename: str) -> CsvFile:
        data = content.encode("utf-8")
        if len(data) > MAX_BYTES:
            raise ValueError("plik CSV za duży")
        self.cleanup()
        self.dir.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(18)
        now = self._clock()
        name = safe_filename(filename)
        path = self.dir / f"{token}.csv"
        tmp = self.dir / f".{token}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, path)
        (self.dir / f"{token}.json").write_text(json.dumps({"filename": name, "created": now.isoformat()}), encoding="utf-8")
        return CsvFile(token, name, now, now + self.valid, path)

    def get(self, token: str) -> CsvFile:
        """Plik do pobrania; KeyError – nie ma takiego (albo zły token), CsvExpired – minął termin."""
        if not isinstance(token, str) or not TOKEN.match(token):
            raise KeyError(token)
        path, meta = self.dir / f"{token}.csv", self.dir / f"{token}.json"
        if not path.is_file():
            raise KeyError(token)
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            created = datetime.fromisoformat(m["created"])
            name = safe_filename(m.get("filename", ""))
        except (OSError, ValueError, KeyError, TypeError):
            created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
            name = "odpowiedz.csv"
        if self._clock() >= created + self.valid:
            self._remove(token)
            raise CsvExpired(token)
        return CsvFile(token, name, created, created + self.valid, path)

    def cleanup(self) -> int:
        """Usuwa pliki po terminie ważności (i osierocone opisy). Zwraca liczbę usuniętych plików CSV."""
        if not self.dir.is_dir():
            return 0
        removed = 0
        now = self._clock()
        with self._lock:
            for path in self.dir.glob("*.csv"):
                token = path.stem
                try:
                    m = json.loads((self.dir / f"{token}.json").read_text(encoding="utf-8"))
                    created = datetime.fromisoformat(m["created"])
                except (OSError, ValueError, KeyError, TypeError):
                    created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                if now >= created + self.valid:
                    self._remove(token)
                    removed += 1
            for meta in self.dir.glob("*.json"):
                if not (self.dir / f"{meta.stem}.csv").exists():
                    meta.unlink(missing_ok=True)
        if removed:
            log.info("CSV: usunięto %d plików po terminie ważności", removed)
        return removed

    def _remove(self, token: str) -> None:
        for suffix in (".csv", ".json"):
            try:
                (self.dir / f"{token}{suffix}").unlink(missing_ok=True)
            except OSError:
                log.warning("CSV: nie udało się usunąć %s%s", token, suffix)
