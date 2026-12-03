"""Trend do progu (D4, P5, K0-U2, K2R-U2, K2R-U4): szacowana liczba dni (kalendarzowych) do przekroczenia progu z przedziałem
niepewności. Funkcje czyste, bez bazy.

Metoda: dobowe mediany drgań z minut do oceny; ostatnie `window_days` dób pracy; regresja liniowa ln(mediana) od dnia
(wzrost wykładniczy); przedział z bootstrapu reszt (percentyle (1 − interval)/2 i (1 + interval)/2). Bez wyniku („brak trendu”)
zamiast zmyślonej liczby: nachylenie ≤ 0, mniej niż `min_days` dób pracy albo R² < `min_r2`.
Przedział (kolejność ma znaczenie):
1. domknięty do wyniku dopasowania (percentyle bootstrapu nie muszą go zawierać) – `interval_clamped` (K2R-U4, W2);
2. poszerzony do ± max(min_interval_ratio × dni, min_interval_days), gdy węższy (P5, Grzegorz 1.12) – `interval_floor_applied`;
3. dolna granica przycięta do 0 (K2R-U2).
Górna granica może być nieskończona: część losowań bez wzrostu – przedział otwarty z góry.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from statistics import median
from typing import Iterable, Mapping
from zoneinfo import ZoneInfo

import numpy as np

from .condition import EvalMinute
from .condition_config import Trend


@dataclass(frozen=True)
class DayMedian:
    local_day: date
    median: float
    minutes: int


@dataclass(frozen=True)
class TrendResult:
    """Wiersz `trend_daily` (bez kolumn technicznych)."""
    local_day: date
    target: float
    day_median: float | None
    eval_minutes: int
    status: str                            # ok / no_trend / target_reached
    reason: str | None = None              # slope / too_few_days / weak_fit (tylko no_trend)
    window_from: date | None = None
    window_days: int = 0
    slope_per_day: float | None = None
    r2: float | None = None
    fitted: float | None = None
    days_to_target: float | None = None
    days_lower: float | None = None
    days_upper: float | None = None
    interval_floor_applied: bool = False
    interval_clamped: bool = False


def daily_medians(minutes: Iterable[EvalMinute], timezone: ZoneInfo, feature: str = "vibration") -> dict[date, DayMedian]:
    """Mediana doby lokalnej z surowych wartości minut do oceny (wszystkie doby, także z małą liczbą minut)."""
    days: dict[date, list[float]] = defaultdict(list)
    for m in minutes:
        days[m.bucket.astimezone(timezone).date()].append(m.values[feature])
    return {d: DayMedian(d, float(median(v)), len(v)) for d, v in sorted(days.items())}


def _quantile(values: np.ndarray, q: float) -> float:
    """Kwantyl bez interpolacji – działa też z nieskończonościami (losowania bez wzrostu)."""
    return float(np.quantile(values, q, method="inverted_cdf"))


def fit_trend(days: Mapping[date, DayMedian], asof: date, target: float, cfg: Trend, since: date | None = None) -> TrendResult:
    """Trend na koniec doby `asof` z dób ≤ asof. Liczba dni liczona od doby `asof` (x = 0), kalendarzowo (K0-U3).
    `since` (D12 [b], k7a): pierwsza doba po montażu łożyska – doby wcześniejsze (stare łożysko) nie wchodzą do okna."""
    today = days.get(asof)
    base = {"local_day": asof, "target": target, "day_median": today.median if today else None,
            "eval_minutes": today.minutes if today else 0}
    work = [d for d in sorted(days)                                       # mediana ≤ 0 przy pracy = błąd czujnika (D2)
            if d <= asof and (since is None or d >= since)
            and days[d].minutes >= cfg.min_eval_minutes and days[d].median > 0][-cfg.window_days:]
    if work and days[work[-1]].median >= target:                         # próg już osiągnięty: prognoza straciła sens
        return TrendResult(**base, status="target_reached", window_from=work[0], window_days=len(work))
    if len(work) < cfg.min_days:
        return TrendResult(**base, status="no_trend", reason="too_few_days", window_from=work[0] if work else None,
                           window_days=len(work))
    x = np.array([(d - asof).days for d in work], dtype=float)
    y = np.log([days[d].median for d in work])
    slope, icept = (float(v) for v in np.polyfit(x, y, 1))
    fit = icept + slope * x
    res = y - fit
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = max(0.0, min(1.0, 1.0 - float(np.sum(res ** 2)) / ss_tot)) if ss_tot > 0 else 0.0
    common = {"window_from": work[0], "window_days": len(work), "slope_per_day": slope, "r2": r2,
              "fitted": float(math.exp(icept))}
    if slope <= 0:
        return TrendResult(**base, status="no_trend", reason="slope", **common)
    if r2 < cfg.min_r2:
        return TrendResult(**base, status="no_trend", reason="weak_fit", **common)
    goal = math.log(target)
    days_to = max(0.0, (goal - icept) / slope)
    # bootstrap reszt: `bootstrap` losowań reszt ze zwracaniem dodanych do dopasowania, każde dopasowane od nowa (MNK – wzór
    # zamknięty, macierzowo); losowanie bez wzrostu (nachylenie ≤ 0) = nieskończenie wiele dni
    rng = np.random.default_rng(asof.toordinal())                        # deterministycznie: replay = na żywo
    ys = fit + res[rng.integers(0, res.size, size=(cfg.bootstrap, res.size))]
    xc = x - x.mean()
    bs = (ys - ys.mean(axis=1, keepdims=True)) @ xc / float(xc @ xc)
    bi = ys.mean(axis=1) - bs * x.mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        boots = np.where(bs > 0, (goal - bi) / np.where(bs > 0, bs, 1.0), math.inf)
    tail = (1.0 - cfg.interval) / 2.0
    lower, upper = _quantile(boots, tail), _quantile(boots, 1.0 - tail)
    if not math.isfinite(lower):                                         # większość losowań bez wzrostu – brak wyniku
        return TrendResult(**base, status="no_trend", reason="weak_fit", **common)
    clamped = bool(lower > days_to or upper < days_to)
    lower, upper = min(lower, days_to), max(upper, days_to)
    half = max(cfg.min_interval_ratio * days_to, cfg.min_interval_days)
    floor = bool(days_to - lower < half or upper - days_to < half)
    lower, upper = min(lower, days_to - half), max(upper, days_to + half)
    return TrendResult(**base, status="ok", **common, days_to_target=float(days_to), days_lower=float(max(0.0, lower)),
                       days_upper=float(upper), interval_floor_applied=floor, interval_clamped=clamped)


def trend_level(result: TrendResult, cfg: Trend) -> str | None:
    """D6: Alarm – dolna granica ≤ alarm_lower_days; Ostrzeżenie – górna granica ≤ warn_upper_days."""
    if result.status != "ok":
        return None
    if result.days_lower <= cfg.alarm_lower_days:
        return "alarm"
    if result.days_upper <= cfg.warn_upper_days:
        return "warning"
    return None


def trend_clear(result: TrendResult, cfg: Trend) -> bool:
    """K0-U2: doba „czysta” dla zamknięcia – brak trendu albo obie granice poza histerezą (dolna > close_alarm_lower_days
    i górna > close_warn_upper_days)."""
    if result.status == "no_trend":
        return True
    if result.status != "ok":
        return False
    return result.days_lower > cfg.close_alarm_lower_days and result.days_upper > cfg.close_warn_upper_days
