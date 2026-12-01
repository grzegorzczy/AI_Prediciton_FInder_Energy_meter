"""Ocena stanu maszyny (etap 5, E5-k3): minuty do oceny, mediana krocząca, poziomy progów. Funkcje czyste, bez bazy.

Zasada nadrzędna (dziedziczona z etapu 4): brak danych ≠ postój ≠ stan zdrowy. Minuta wchodzi do oceny tylko wtedy, gdy:
- pompa pracuje (wszystkie próbki obrotów > 0, jak `pump_1m_calc.running`),
- od startu minęło co najmniej `warmup_skip_min` minut (D3: rozgrzewanie, τ ≈ 25 min),
- są wszystkie potrzebne wielkości (minuta niepełna nie wchodzi).
Brak wiersza `pump_1m` (luka) i minuta bez próbek obrotów nie są ani postojem, ani startem (K1R-U2): krótka luka w pracy nie odcina kolejnych 30 min.
Luka dłuższa niż okno rozgrzewania może zawierać postój, którego nie widać – wtedy start liczymy od nowa (ostrożnie: mniej minut
oceny zamiast oceny łożyska tuż po zimnym starcie).

Kontrakt dla usługi (k4, W4 review k3): mediana krocząca i luki liczą się w obrębie jednego wywołania – usługa podaje minuty od
początku bieżącej pracy (co najmniej rozgrzewanie + okno mediany przed pierwszą nową minutą), a powtórki odfiltrowuje
`events.Track.last`; wynik dla minut z zapasu jest taki sam jak w poprzednim wywołaniu.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Iterable, Mapping

from .condition_config import ConditionConfig, Levels

MINUTE = timedelta(minutes=1)
THRESHOLD_FEATURES = ("vibration", "bearing_temperature")     # progi D1, D2
SEVERITY_RANK = {"info": 1, "warning": 2, "alarm": 3, "critical": 4}


@dataclass(frozen=True)
class PumpMinute:
    """Wiersz `pump_1m_calc` jednej minuty (brak wiersza = brak obiektu na liście)."""
    bucket: datetime                       # UTC, początek minuty
    speed_n: int                           # liczba próbek obrotów
    run_n: int                             # próbki obrotów > 0
    values: Mapping[str, float | None]     # cecha (nazwa z FEATURES) -> średnia minuty; None = brak próbek

    @property
    def state(self) -> str:
        """run – praca całą minutę; stop – postój; partial – start/stop w środku minuty; unknown – brak próbek obrotów."""
        if self.speed_n <= 0:
            return "unknown"
        if self.run_n == self.speed_n:
            return "run"
        return "stop" if self.run_n == 0 else "partial"


@dataclass(frozen=True)
class EvalMinute:
    """Minuta do oceny (D3) z medianą kroczącą (pytanie 4 review k0: cechy IF i progi z tej samej mediany)."""
    bucket: datetime
    run_started: datetime                  # start pracy, od którego liczono rozgrzewanie
    values: Mapping[str, float]            # surowe średnie minuty (trend dobowy D4 liczy medianę z nich)
    medians: Mapping[str, float] | None    # mediana z ostatnich N minut oceny tej pracy; None – okno jeszcze niepełne


def required_features(cfg: ConditionConfig) -> tuple[str, ...]:
    return tuple(dict.fromkeys(THRESHOLD_FEATURES + cfg.anomaly.features))


def evaluation_minutes(minutes: Iterable[PumpMinute], cfg: ConditionConfig,
                       run_started_at: datetime | None = None) -> list[EvalMinute]:
    """Minuty do oceny w kolejności czasu. `run_started_at` – start pracy trwającej przed pierwszą minutą (z poprzedniego
    przebiegu); bez niego praca trwająca od pierwszej minuty liczy się od tej minuty (ostrożnie – z rozgrzewaniem)."""
    warmup = timedelta(minutes=cfg.evaluation.warmup_skip_min)
    window = cfg.evaluation.median_window_min
    need = required_features(cfg)
    out: list[EvalMinute] = []
    run_start = run_started_at
    recent: deque[Mapping[str, float]] = deque(maxlen=window)
    prev: datetime | None = None
    for m in sorted(minutes, key=lambda x: x.bucket):
        state = m.state
        if state == "unknown":                                          # bez obrotów: nie start, nie postój, nie ocena –
            continue                                                    # i nie dowód pracy (W3 review k3: jak luka)
        if prev is not None and m.bucket - prev > warmup + MINUTE:       # luka dłuższa niż rozgrzewanie: mógł być postój
            run_start = None
            recent.clear()
        prev = m.bucket
        if state in ("stop", "partial"):
            run_start = None
            recent.clear()
            continue
        if run_start is None:
            run_start = m.bucket
            recent.clear()
        if m.bucket - run_start < warmup:
            continue
        if any(m.values.get(f) is None for f in need):                  # minuta niepełna – nie wchodzi, pracy nie przerywa
            continue
        vals = {f: float(m.values[f]) for f in need}
        recent.append(vals)
        meds = {f: float(median(v[f] for v in recent)) for f in need} if len(recent) == window else None
        out.append(EvalMinute(m.bucket, run_start, vals, meds))
    return out


def level(value: float, levels: Levels) -> str | None:
    """D6: poziom z mediany 15 min – None (poniżej ostrzeżenia), warning (≥ warn), critical (≥ crit)."""
    if value >= levels.crit:
        return "critical"
    if value >= levels.warn:
        return "warning"
    return None
