"""Licznik limitów chmury (decyzja Grzegorza 7.12: wybór modelu Gemini i panel „Limity chmury dziś”).

Co liczymy: wyłącznie zapytania TEJ aplikacji (każde żądanie wysłane do Google, także zakończone błędem – licznik woli zatrzymać się
za wcześnie niż za późno). Google nie podaje pozostałego limitu w odpowiedziach i nie odpytujemy go o limity – dokładne dane są
w AI Studio (dopisek pod panelem).

Doba limitu = doba Google: od północy czasu pacyficznego (`America/Los_Angeles`). W Polsce to zwykle 9:00, ale w tygodniach,
gdy USA i Europa zmieniają czas w różne niedziele (marzec, przełom października i listopada), 8:00 – dlatego odnowienie liczymy
w strefie Los Angeles i dopiero pokazujemy w strefie zakładu.

Stan modelu (kolejność sprawdzania):
  * „wyczerpany wg Google” – HTTP 429 z limitem dobowym, choć nasz licznik był poniżej RPD; do najbliższej północy PT;
  * „wyczerpany” – nasz licznik doszedł do RPD; do najbliższej północy PT;
  * „limit minutowy” – w ostatnich 60 s wysłano RPM zapytań albo HTTP 429 minutowy / bez rozpoznanego rodzaju; do końca okna 60 s;
  * „dostępny”.
Model w stanie innym niż „dostępny” nie dostaje żądania (licznik blokuje przed wysłaniem).

Zapis: plik JSON w wolumenie usługi chat (przeżywa restart). Zapis atomowy (plik tymczasowy + os.replace). Uszkodzony albo
nieczytelny plik → licznik od zera z ostrzeżeniem w logu (panel działa dalej, Google i tak zwróci 429 przy wyczerpaniu).
Bez zmian w bazie i w migracji 021.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Mapping
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

GOOGLE_DAY_TZ = ZoneInfo("America/Los_Angeles")
MINUTE_S = 60.0
MAX_BLOCK_S = 2 * 86400.0             # blokada dłuższa niż doba Google = uszkodzony plik albo cofnięty zegar
FILE_VERSION = 1

AVAILABLE = "available"
MINUTE_LIMIT = "minute_limit"
EXHAUSTED = "exhausted"                       # nasz licznik doszedł do RPD
EXHAUSTED_GOOGLE = "exhausted_google"         # 429 dobowy przy liczniku poniżej RPD
STATE_TEXT = {AVAILABLE: "dostępny", MINUTE_LIMIT: "limit minutowy", EXHAUSTED: "wyczerpany do {reset}",
              EXHAUSTED_GOOGLE: "wyczerpany wg Google (do {reset})"}

KIND_DAY = "day"
KIND_MINUTE = "minute"
NOTE = "Liczone z zapytań tej aplikacji; dokładne dane w AI Studio"


@dataclass(frozen=True)
class ModelLimit:
    """Model z cloud.models (config/chat.yaml): id do adresu API, nazwa do okna czatu, limity darmowe z AI Studio."""
    id: str
    name: str
    rpm: int
    rpd: int


@dataclass(frozen=True)
class ModelStatus:
    """Wiersz panelu „Limity chmury dziś” (k6). reset_at – chwila odnowienia dobowego (UTC); available_at – kiedy model znów
    przyjmie zapytanie (None = teraz)."""
    id: str
    name: str
    used_today: int
    rpd: int
    used_minute: int
    rpm: int
    state: str
    reset_at: datetime
    available_at: datetime | None
    by_google: bool = False           # stan z odpowiedzi Google (HTTP 429), nie z licznika aplikacji

    @property
    def source_text(self) -> str:
        """Skąd ograniczenie (review k7, 7.12): z odpowiedzi Google albo z licznika tej aplikacji."""
        return "limit wg Google (HTTP 429)" if self.by_google else "limit wg licznika aplikacji"

    def text(self, tz: ZoneInfo) -> str:
        """Stan po polsku, godzina odnowienia w strefie zakładu (np. „wyczerpany do 9:00”)."""
        local = (self.available_at or self.reset_at).astimezone(tz)
        return STATE_TEXT[self.state].format(reset=f"{local.hour}:{local.minute:02d}")


def google_day(now: datetime) -> date:
    """Doba limitu Google, do której należy chwila `now` (ze strefą)."""
    return _aware(now).astimezone(GOOGLE_DAY_TZ).date()


def next_reset(now: datetime) -> datetime:
    """Najbliższa północ czasu pacyficznego po `now` – odnowienie limitów dobowych (UTC)."""
    following = google_day(now) + timedelta(days=1)
    return datetime.combine(following, time(0), GOOGLE_DAY_TZ).astimezone(timezone.utc)


def _aware(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("licznik limitów: wymagana chwila ze strefą czasu")
    return now


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class QuotaBook:
    """Licznik zapytań na model + blokady po HTTP 429. Bezpieczny wątkowo (jedna usługa chat, wiele zapytań HTTP naraz).
    clock – tylko dla testów (zamrożony zegar)."""

    def __init__(self, models: Iterable[ModelLimit], path: str | os.PathLike | None, *,
                 clock: Callable[[], datetime] = _utcnow):
        self.models = tuple(models)
        if not self.models:
            raise ValueError("licznik limitów: pusta lista modeli")
        ids = [m.id for m in self.models]
        if len(set(ids)) != len(ids):
            raise ValueError("licznik limitów: powtórzony model")
        self._by_id = {m.id: m for m in self.models}
        self._path = Path(path) if path is not None else None
        self._clock = clock
        self._lock = threading.Lock()
        self._day = ""
        self._count: dict[str, int] = {}
        self._sent: dict[str, list[float]] = {}            # chwile wysłania (epoka) z ostatnich 60 s
        self._blocked: dict[str, tuple[float, str]] = {}   # model → (do kiedy, rodzaj: day / minute)
        self._load()

    # --- odczyt ---------------------------------------------------------------------------------------------------------------

    def limit(self, model_id: str) -> ModelLimit:
        try:
            return self._by_id[model_id]
        except KeyError:
            raise ValueError(f"model {model_id!r} spoza cloud.models") from None

    def status(self, model_id: str) -> ModelStatus:
        with self._lock:
            return self._status(self.limit(model_id), self._now())

    def snapshot(self) -> list[ModelStatus]:
        """Panel „Limity chmury dziś”: wszystkie modele w kolejności z config/chat.yaml."""
        with self._lock:
            now = self._now()
            return [self._status(m, now) for m in self.models]

    def first_available(self, skip: Iterable[str] = ()) -> str | None:
        """Pierwszy dostępny model wg kolejności listy (tryb „Automatycznie”) albo None."""
        skip = set(skip)
        for s in self.snapshot():
            if s.id not in skip and s.state == AVAILABLE:
                return s.id
        return None

    # --- zapis ----------------------------------------------------------------------------------------------------------------

    def reserve(self, model_id: str) -> ModelStatus | None:
        """Sprawdzenie i policzenie żądania POD JEDNĄ BLOKADĄ, tuż przed wysłaniem (reviewer k7: przy kilku pytaniach naraz
        osobne sprawdzenie i zapis przepuszczały ponad limit). None – zarezerwowane, żądanie może wyjść; ModelStatus –
        model niedostępny, nic nie liczymy."""
        self.limit(model_id)
        with self._lock:
            now = self._now()
            status = self._status(self._by_id[model_id], now)
            if status.state != AVAILABLE:
                return status
            self._record(model_id, now)
            return None

    def record_sent(self, model_id: str) -> None:
        """Policzenie żądania bez sprawdzania stanu (testy, narzędzia). Droga wysyłania używa reserve()."""
        self.limit(model_id)
        with self._lock:
            self._record(model_id, self._now())

    def _record(self, model_id: str, now: datetime) -> None:
        self._count[model_id] = self._count.get(model_id, 0) + 1
        self._sent.setdefault(model_id, []).append(now.timestamp())
        self._save()

    def record_429(self, model_id: str, kind: str | None, retry_after_s: float | None = None) -> ModelStatus:
        """HTTP 429 od Google. kind: "day" (limit dobowy) → blokada do północy PT; "minute" albo None (nie da się rozpoznać)
        → 60 s (dłużej, jeśli Google podał czas ponowienia, ale nie dalej niż do odnowienia dobowego)."""
        self.limit(model_id)
        with self._lock:
            now = self._now()
            reset = next_reset(now).timestamp()
            if kind == KIND_DAY:
                self._blocked[model_id] = (reset, KIND_DAY)
            else:
                wait = max(MINUTE_S, float(retry_after_s or 0))
                self._blocked[model_id] = (min(now.timestamp() + wait, reset), KIND_MINUTE)
            self._save()
            return self._status(self._by_id[model_id], now)

    # --- wnętrze --------------------------------------------------------------------------------------------------------------

    def _now(self) -> datetime:
        """Bieżąca chwila; przy zmianie doby Google zeruje liczniki dobowe i blokady dobowe (powrót na pierwszy model)."""
        now = _aware(self._clock())
        day = google_day(now).isoformat()
        if day != self._day:
            self._day = day
            self._count = {}
            self._blocked = {m: b for m, b in self._blocked.items() if b[1] != KIND_DAY}
        ts = now.timestamp()
        for m, times in self._sent.items():                       # znaczniki z przyszłości (cofnięty zegar) odpadają
            self._sent[m] = [t for t in times if 0 <= ts - t < MINUTE_S]
        self._blocked = {m: b for m, b in self._blocked.items() if ts < b[0] <= ts + MAX_BLOCK_S}
        return now

    def _status(self, m: ModelLimit, now: datetime) -> ModelStatus:
        ts = now.timestamp()
        reset = next_reset(now)
        used = self._count.get(m.id, 0)
        minute = self._sent.get(m.id, [])
        blocked = self._blocked.get(m.id)
        state, until, by_google = AVAILABLE, None, False
        if used >= m.rpd:                                          # licznik aplikacji
            state, until = EXHAUSTED, reset
        elif blocked and blocked[1] == KIND_DAY:                   # 429 dobowy przy liczniku poniżej RPD
            state, until, by_google = EXHAUSTED_GOOGLE, reset, True
        else:
            own = sorted(minute)[len(minute) - m.rpm] + MINUTE_S if len(minute) >= m.rpm else None
            google = blocked[0] if blocked else None                # 429 minutowy (albo nierozpoznany)
            ends = [e for e in (own, google) if e is not None]
            if ends:
                end = max(ends)
                state, until = MINUTE_LIMIT, datetime.fromtimestamp(end, timezone.utc)
                by_google = google is not None and google == end
        return ModelStatus(m.id, m.name, used, m.rpd, len(minute), m.rpm, state, reset, until, by_google)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            self._now()
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != FILE_VERSION or not isinstance(data.get("day"), str):
                raise ValueError("nieznany format")
            models = data.get("models")
            if not isinstance(models, dict):
                raise ValueError("brak modeli")
            self._day = data["day"]
            for mid, row in models.items():
                if mid not in self._by_id or not isinstance(row, dict):
                    continue                                        # model usunięty z konfiguracji – pomijamy
                count = row.get("count", 0)
                if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
                    self._count[mid] = count
                sent = row.get("sent", [])
                if isinstance(sent, list):
                    self._sent[mid] = [float(t) for t in sent if _finite(t)]
                blocked = row.get("blocked")
                if (isinstance(blocked, list) and len(blocked) == 2 and _finite(blocked[0])
                        and blocked[1] in (KIND_DAY, KIND_MINUTE)):
                    self._blocked[mid] = (float(blocked[0]), blocked[1])
        except (OSError, ValueError, TypeError) as exc:
            log.warning("licznik limitów chmury: plik %s nieczytelny (%s) – liczę od zera", self._path, exc)
            self._day, self._count, self._sent, self._blocked = "", {}, {}, {}
        self._now()

    def _save(self) -> None:
        if self._path is None:
            return
        data = {"version": FILE_VERSION, "day": self._day, "models": {
            m.id: {"count": self._count.get(m.id, 0), "sent": self._sent.get(m.id, []),
                   "blocked": list(self._blocked[m.id]) if m.id in self._blocked else None}
            for m in self.models}}
        tmp = self._path.with_name(self._path.name + ".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:                                     # pełny dysk / brak wolumenu: licznik działa w pamięci
            log.warning("licznik limitów chmury: zapis %s nieudany (%s)", self._path, exc)


def _finite(v: object) -> bool:
    """Liczba skończona (json.loads przyjmuje Infinity i NaN – reviewer k7)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def limits_from_config(cloud: Mapping) -> list[ModelLimit]:
    """cloud.models z config/chat.yaml (po config._cloud) → ModelLimit w kolejności listy."""
    return [ModelLimit(m["id"], m["name"], m["rpm"], m["rpd"]) for m in cloud["models"]]
