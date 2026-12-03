"""Zdarzenia z cyklem życia (D6, D7, K0-U1, K0-U2, D10, K1R-U3). Funkcje czyste, bez bazy: stan śledzenia (`Track`) wchodzi
i wychodzi jawnie – usługa (k4) zapisuje zdarzenia do `events` i odtwarza stan.

Reguły wspólne:
- jedno otwarte zdarzenie na urządzenie × rodzaj (indeks w 019); nowe zdarzenie dopiero po zamknięciu poprzedniego;
- eskalacja w tym samym zdarzeniu (K0-U1): `severity` tylko rośnie, przejścia w `details.transitions` (czas, poziom, wartość);
- zamknięcie z histerezą; `closed_at` = początek ciągu, który zamknął zdarzenie (wtedy problem ustał), a chwila potwierdzenia
  w `details.close_confirmed_at`; powód w `details.close_reason`;
- minuty i doby już przetworzone (≤ `Track.last`) są pomijane – dwa przebiegi dla tych samych danych nie dublują zdarzeń;
- kategoria `machine` tylko dla wielkości maszyny; brak danych i błędy komunikacji to kategoria `data` (D10) – nigdy anomalia.
Język (zasada 8): „szacowana liczba dni (kalendarzowych) do przekroczenia progu”, „odchylenie od stanu zdrowego”.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from .condition import SEVERITY_RANK, EvalMinute, level
from .condition_config import ConditionConfig, Diagnostics, Levels
from .trend import TrendResult, trend_clear, trend_level

MINUTE = timedelta(minutes=1)
SEVERITY_PL = {"info": "Informacja", "warning": "Ostrzeżenie", "alarm": "Alarm", "critical": "Alarm krytyczny"}
CATEGORY = {"vibration": "machine", "temperature": "machine", "trend": "machine", "anomaly": "machine",
            "model_unavailable": "data", "plc_offline": "data", "meter_errors": "data", "idle_waste": "data"}


def pl(x: float, digits: int = 1) -> str:
    """Liczba po polsku (przecinek dziesiętny)."""
    if x == float("inf"):
        return "∞"
    return f"{x:.{digits}f}".replace(".", ",")


@dataclass
class Event:
    """Wiersz `events` (id – nadaje baza)."""
    device_id: str
    kind: str
    severity: str
    opened_at: datetime
    updated_at: datetime
    message: str
    value_worst: float | None = None
    threshold: float | None = None
    unit: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    closed_at: datetime | None = None
    source: str = "live"
    id: int | None = None

    @property
    def category(self) -> str:
        return CATEGORY[self.kind]


@dataclass
class Track:
    """Stan śledzenia jednego rodzaju zdarzeń jednego urządzenia."""
    open: Event | None = None
    streak: int = 0                       # długość bieżącego ciągu: do otwarcia (bez zdarzenia) albo do zamknięcia (otwarte)
    streak_since: Any = None              # początek ciągu (minuta albo doba)
    last: Any = None                      # ostatnia przetworzona minuta / doba (idempotencja)
    note: Any = None                      # dodatkowy stan ciągu (np. przyczyna braku danych z PLC)
    changed: list[Event] = field(default_factory=list)   # zdarzenia nowe lub zmienione w ostatnim wywołaniu (do zapisu)

    @classmethod
    def restore(cls, ev: Event | None) -> "Track":
        """Stan po restarcie usługi z otwartego zdarzenia z bazy (W5 review k3): ostatnia przetworzona minuta / doba jest w
        `details.last`, więc ponownie podane dane nie podwoją liczników."""
        if ev is None:
            return cls()
        last = ev.details.get("last")
        if isinstance(last, str):
            last = date.fromisoformat(last) if len(last) == 10 else datetime.fromisoformat(last)
        return cls(open=ev, last=last)

    def touch(self, ev: Event) -> None:
        if not any(e is ev for e in self.changed):
            self.changed.append(ev)


def _begin(track: Track) -> None:
    track.changed = []


def _seen(track: Track, key: Any) -> bool:
    if track.last is not None and key <= track.last:
        return True
    track.last = key
    return False


def _mark_last(track: Track) -> None:
    """`Track.last` w otwartym zdarzeniu (W5 review k3) – tylko gdy zdarzenie i tak się zmieniło (D5 review k4: bez zapisu co
    przebieg); usługa trzyma stan w `condition_state`, `details.last` służy odtworzeniu z samego zdarzenia (`Track.restore`)."""
    if track.open is not None and track.last is not None and any(e is track.open for e in track.changed):
        track.open.details["last"] = track.last.isoformat()


def _finite(x: float | None) -> float | None:
    """jsonb nie przyjmuje Infinity (W1 review k3) – nieskończoność jako None z flagą."""
    return None if x is None or x == float("inf") else x


def _open(track: Track, ev: Event, value: float | None) -> Event:
    ev.details.setdefault("transitions", []).append({"at": ev.opened_at.isoformat(), "severity": ev.severity, "value": value})
    track.open, track.streak, track.streak_since = ev, 0, None
    track.touch(ev)
    return ev


def _escalate(track: Track, severity: str, at: datetime, value: float | None, threshold: float | None) -> None:
    ev = track.open
    if SEVERITY_RANK[severity] <= SEVERITY_RANK[ev.severity]:
        return
    ev.severity, ev.threshold, ev.updated_at = severity, threshold, max(ev.updated_at, at)
    ev.details["transitions"].append({"at": at.isoformat(), "severity": severity, "value": value})
    track.touch(ev)


def _close(track: Track, closed_at: datetime, confirmed_at: datetime, reason: str) -> None:
    ev = track.open
    ev.closed_at = max(closed_at, ev.opened_at)
    ev.updated_at = max(ev.updated_at, confirmed_at)
    ev.details["close_reason"] = reason
    ev.details["close_confirmed_at"] = confirmed_at.isoformat()
    track.touch(ev)
    track.open, track.streak, track.streak_since = None, 0, None


# --- progi drgań i temperatury (D1, D2, D6, D7, K0-U1) ----------------------------------------------------------------------

THRESHOLD_KINDS = {"vibration": ("vibration", "mm/s", "Drgania łożyska (mediana 15 min pracy)"),
                   "temperature": ("bearing_temperature", "°C", "Temperatura łożyska (mediana 15 min pracy)")}


def _threshold_message(kind: str, ev: Event, levels: Levels, norm: str) -> str:
    _, unit, label = THRESHOLD_KINDS[kind]
    lim = levels.crit if ev.severity == "critical" else levels.warn
    text = f"{SEVERITY_PL[ev.severity]}: {label} {pl(ev.value_worst, 2)} {unit} ≥ próg {pl(lim, 1)} {unit}"
    return text + (f" ({norm})" if kind == "vibration" else "")


def track_threshold(track: Track, minutes: Iterable[EvalMinute], kind: str, cfg: ConditionConfig,
                    source: str = "live") -> Track:
    """Zdarzenie progu z mediany 15 min minut do oceny. Otwarcie: mediana ≥ ostrzeżenie (albo od razu krytyczny). Zamknięcie
    (D7, K0-U1): mediana < close_ratio × próg OSTRZEŻENIA przez close_after_min minut pracy z rzędu (postój ciągu nie przerywa –
    liczą się tylko minuty do oceny)."""
    _begin(track)
    feature, unit, _ = THRESHOLD_KINDS[kind]
    levels = cfg.vibration if kind == "vibration" else cfg.temperature
    close_below = cfg.events.close_ratio * levels.warn
    for m in minutes:
        if m.medians is None or _seen(track, m.bucket):
            continue
        v = m.medians[feature]
        lvl = level(v, levels)
        ev = track.open
        if ev is None:
            if lvl:
                ev = _open(track, Event(cfg.device_id, kind, lvl, m.bucket, m.bucket, "", v,
                                        levels.crit if lvl == "critical" else levels.warn, unit,
                                        {"norm": cfg.norm} if kind == "vibration" else {}, source=source), v)
                ev.message = _threshold_message(kind, ev, levels, cfg.norm)
            continue
        if v > ev.value_worst:
            ev.value_worst, ev.updated_at = v, m.bucket
            track.touch(ev)
        if lvl:
            _escalate(track, lvl, m.bucket, v, levels.crit if lvl == "critical" else levels.warn)
        ev.message = _threshold_message(kind, ev, levels, cfg.norm)
        if v < close_below:
            if track.streak == 0:
                track.streak_since = m.bucket
            track.streak += 1
            if track.streak >= cfg.events.close_after_min:
                _close(track, track.streak_since, m.bucket + MINUTE, "below_hysteresis")
        else:
            track.streak, track.streak_since = 0, None
    _mark_last(track)
    return track


def critical_since(track: Track) -> datetime | None:
    """Chwila wejścia zdarzenia drgań w Alarm krytyczny (dla zamknięcia trendu, K0-U2)."""
    ev = track.open
    if ev is None or ev.severity != "critical":
        return None
    return next((datetime.fromisoformat(t["at"]) for t in ev.details["transitions"] if t["severity"] == "critical"), ev.opened_at)


# --- trend do progu (D4, D6, K0-U2, K0-U3) ----------------------------------------------------------------------------------

def _trend_message(ev: Event, r: TrendResult) -> str:
    rng = (f"od {pl(r.days_lower)} do {pl(r.days_upper)}" if r.days_upper != float("inf")
           else f"co najmniej {pl(r.days_lower)}, przedział otwarty z góry")
    return (f"{SEVERITY_PL[ev.severity]}: szacowana liczba dni (kalendarzowych) do przekroczenia progu {pl(r.target, 1)} mm/s: "
            f"{pl(r.days_to_target)} ({rng}), stan na {r.local_day.isoformat()}")


def track_trend(track: Track, results: Iterable[tuple[TrendResult, datetime]], cfg: ConditionConfig,
                vibration_critical_at: datetime | None = None, source: str = "live") -> Track:
    """Zdarzenie trendu z obliczeń dobowych (`at` – chwila obliczenia, koniec doby). Otwarcie: Alarm, gdy dolna granica ≤ 14 dni;
    Ostrzeżenie, gdy górna ≤ 30 dni. Zamknięcie (K0-U2): `close_after_runs` kolejnych dób „czystych” (brak trendu albo dolna
    > 15,5 i górna > 33); natychmiast, gdy drgania weszły w Alarm krytyczny albo mediana doby osiągnęła próg
    (`threshold_exceeded` – prognoza do progu straciła sens). Przy Alarmie krytycznym z drgań trend nie otwiera nowego zdarzenia."""
    _begin(track)
    t = cfg.trend
    for r, at in results:
        if _seen(track, r.local_day):
            continue
        exceeded = r.status == "target_reached" or (vibration_critical_at is not None and vibration_critical_at <= at)
        ev = track.open
        if exceeded:
            if ev is not None:
                when = vibration_critical_at if vibration_critical_at is not None and vibration_critical_at <= at else at
                _close(track, when, at, "threshold_exceeded")
            continue
        lvl = trend_level(r, t)
        if ev is None:
            if lvl:
                ev = _open(track, Event(cfg.device_id, "trend", lvl, at, at, "", r.days_to_target,
                                        t.alarm_lower_days if lvl == "alarm" else t.warn_upper_days, "d",
                                        {"opened_day": r.local_day.isoformat()}, source=source),
                           r.days_to_target)
                _trend_details(ev, r)
            continue
        if lvl:
            _escalate(track, lvl, at, r.days_to_target, t.alarm_lower_days if lvl == "alarm" else t.warn_upper_days)
        if r.status == "ok":
            if r.days_to_target < ev.value_worst:
                ev.value_worst = r.days_to_target
            _trend_details(ev, r)
            ev.updated_at = max(ev.updated_at, at)
            track.touch(ev)
        if trend_clear(r, t):
            if track.streak == 0:
                track.streak_since = at
            track.streak += 1
            if track.streak >= t.close_after_runs:
                _close(track, track.streak_since, at, "no_trend" if r.status == "no_trend" else "below_hysteresis")
        else:
            track.streak, track.streak_since = 0, None
    _mark_last(track)
    return track


def _trend_details(ev: Event, r: TrendResult) -> None:
    ev.details["local_day"] = r.local_day.isoformat()                 # K3R-U4: doba, z której policzono (otwarcie 00:00 następnej)
    ev.details["latest"] = {"local_day": r.local_day.isoformat(), "days_to_target": r.days_to_target,
                            "days_lower": r.days_lower, "days_upper": _finite(r.days_upper),
                            "upper_open": r.days_upper == float("inf"),
                            "interval_floor_applied": r.interval_floor_applied, "interval_clamped": r.interval_clamped}
    ev.message = _trend_message(ev, r)


# --- Isolation Forest (D5, D6) ----------------------------------------------------------------------------------------------

def track_anomaly(track: Track, scores: Iterable[Any], device_id: str, cfg: ConditionConfig, threshold: float,
                  model_version: str, source: str = "live") -> Track:
    """Informacja: odchylenie od stanu zdrowego (wynik poza progiem) przez info_after_min minut oceny z rzędu; zdarzenie
    zaczyna się z pierwszą minutą ciągu. Zamknięcie: close_after_min minut oceny z rzędu w progu. `scores` – anomaly.Score."""
    _begin(track)
    need, close_after = cfg.anomaly.info_after_min, cfg.events.close_after_min
    for s in scores:
        if _seen(track, s.bucket):
            continue
        ev = track.open
        if ev is None:
            if s.is_outside:
                if track.streak == 0:
                    track.streak_since = s.bucket
                track.streak += 1
                if track.streak >= need:
                    since = track.streak_since
                    _open(track, Event(device_id, "anomaly", "info", since, s.bucket,
                                       f"Informacja: odchylenie od stanu zdrowego (Isolation Forest) przez co najmniej "
                                       f"{need} min pracy", s.score, threshold, None,
                                       {"model_version": model_version, "minutes_outside": need}, source=source), s.score)
            else:
                track.streak, track.streak_since = 0, None
            continue
        if s.is_outside:
            ev.details["minutes_outside"] = ev.details.get("minutes_outside", 0) + 1
            if s.score < ev.value_worst:
                ev.value_worst = s.score
            ev.updated_at = s.bucket
            track.touch(ev)
            track.streak, track.streak_since = 0, None
        else:
            if track.streak == 0:
                track.streak_since = s.bucket
            track.streak += 1
            if track.streak >= close_after:
                _close(track, track.streak_since, s.bucket + MINUTE, "back_within_threshold")
    _mark_last(track)
    return track


def model_unavailable_event(device_id: str, at: datetime, train_minutes: int, expected: int, coverage_min: float,
                            version: str, source: str = "live", window: tuple[date, date] | None = None) -> Event:
    """K0-U4: brak danych do nauki modelu – zdarzenie diagnostyki danych (nie maszyny); IF wyłączony, progi i trend działają.
    `window` = [train_from, train_to) okna nauki, które jeszcze trwa (K7-U3, D12 [b]: po wymianie łożyska) – Informacja
    z przyczyną i datą, nie ostrzeżenie o brakach danych."""
    if window is not None:
        first, after = window
        d = lambda x: x.strftime("%d.%m.%Y")                          # noqa: E731
        return Event(device_id, "model_unavailable", "info", at, at,
                     f"Informacja: uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – okno nauki {d(first)}–"
                     f"{d(after - timedelta(days=1))}; ocena odchylenia od {d(after)}, progi i trend działają dalej",
                     None, None, None, {"model_version": version, "reason": "window_open", "train_from": first.isoformat(),
                                        "train_to": after.isoformat()}, source=source)
    share = train_minutes / expected if expected else 0.0
    return Event(device_id, "model_unavailable", "warning", at, at,
                 f"Ostrzeżenie: brak danych do nauki modelu odchylenia od stanu zdrowego – w oknie nauki {pl(100 * share)} % "
                 f"oczekiwanych minut (wymagane {pl(100 * coverage_min)} %); ocena progów i trendu działa dalej",
                 share, coverage_min, None,
                 {"model_version": version, "train_minutes": train_minutes, "expected_minutes": expected}, source=source)


# --- diagnostyka danych (D10, K1R-U3) – kategoria `data`, nigdy anomalia maszyny --------------------------------------------

PLC_CAUSES = {"link_status": "collector zgłasza brak połączenia z PLC (link_status)",
              "no_rows": "brak nowych wierszy w bazie (collector, broker albo ingest)"}


def track_plc(track: Track, minutes: Iterable[tuple[datetime, str]], device_id: str, diag: Diagnostics,
              source: str = "live") -> Track:
    """Brak danych z PLC: minuty (bucket, status) ze statusem ok / link_status / no_rows. Otwarcie po plc_offline_after_min
    minutach bez danych z rzędu (od pierwszej z nich); zamknięcie po tylu samych minutach z danymi (od pierwszej z nich).
    Komunikat nie twierdzi, że PLC nie działa – brak wierszy może wynikać z collectora, brokera albo ingestu (K1R-U3)."""
    _begin(track)
    n = diag.plc_offline_after_min
    for bucket, status in minutes:
        if _seen(track, bucket):
            continue
        ev = track.open
        if ev is None:
            if status != "ok":
                if track.streak == 0:
                    track.streak_since, track.note = bucket, status          # przyczyna z początku ciągu
                track.streak += 1
                if track.streak >= n:
                    cause = track.note or status
                    _open(track, Event(device_id, "plc_offline", "warning", track.streak_since, bucket,
                                       f"Ostrzeżenie: brak danych z PLC > {n} min – {PLC_CAUSES[cause]}", float(n), float(n),
                                       "min", {"cause": cause, "causes": [cause]}, source=source), None)
            else:
                track.streak, track.streak_since = 0, None
            continue
        if status != "ok":
            if status not in ev.details["causes"]:
                ev.details["causes"] = sorted(ev.details["causes"] + [status])
            ev.value_worst = (bucket - ev.opened_at) / MINUTE + 1          # czas bez danych [min]
            ev.updated_at = bucket
            track.touch(ev)
            track.streak, track.streak_since = 0, None
        else:
            if track.streak == 0:
                track.streak_since = bucket
            track.streak += 1
            if track.streak >= n:
                _close(track, track.streak_since, bucket + MINUTE, "data_back")
    _mark_last(track)
    return track


@dataclass(frozen=True)
class MeterDay:
    local_day: date
    error_s: float                 # sekundy błędu licznika w dobie (energy_daily.meter_error_s, E2-PLC1)
    day_s: float                   # długość doby [s] (23 / 24 / 25 h)
    day_start: datetime            # UTC
    observed_at: datetime          # chwila odczytu (koniec doby, gdy pełna)
    complete: bool                 # doba zakończona


def track_meter(track: Track, days: Iterable[MeterDay], device_id: str, diag: Diagnostics, source: str = "live") -> Track:
    """Udział błędów licznika > meter_error_share_max doby: otwarcie, gdy suma błędów doby (także niepełnej) przekroczy próg;
    zamknięcie po pierwszej pełnej dobie w normie (`closed_at` = początek tej doby). Doba pełna przetworzona – pomijana."""
    _begin(track)
    for d in days:
        if track.last is not None and d.local_day <= track.last:
            continue
        if d.complete:
            track.last = d.local_day
        share = d.error_s / d.day_s
        ev = track.open
        if share > diag.meter_error_share_max:
            if ev is None:
                _open(track, Event(device_id, "meter_errors", "warning", d.observed_at, d.observed_at,
                                   "", share, diag.meter_error_share_max, "share", {"opened_day": d.local_day.isoformat()},
                                   source=source), share)
                ev = track.open
            elif share > ev.value_worst:
                ev.value_worst, ev.updated_at = share, max(ev.updated_at, d.observed_at)
            ev.details["latest_day"] = d.local_day.isoformat()
            ev.message = (f"Ostrzeżenie: błędy odczytu licznika {pl(100 * ev.value_worst, 2)} % doby (próg "
                          f"{pl(100 * diag.meter_error_share_max, 1)} %) – stan toru danych, nie maszyny")
            track.touch(ev)
        elif ev is not None and d.complete:
            _close(track, d.day_start, d.observed_at, "day_within_limit")
    _mark_last(track)
    return track


def track_idle_waste(track: Track, minutes: Iterable[tuple[datetime, bool | None]], device_id: str, diag: Diagnostics,
                     source: str = "live") -> Track:
    """Bieg jałowy w czasie pracy (flaga `energy_state_1m.idle_waste`) dłużej niż idle_waste_info_after_min: Informacja od
    pierwszej minuty ciągu; zamknięcie na pierwszej minucie z danymi bez straty. Minuty bez danych (None) ciągu nie przerywają."""
    _begin(track)
    n = diag.idle_waste_info_after_min
    for bucket, waste in minutes:
        if waste is None or _seen(track, bucket):
            continue
        ev = track.open
        if waste:
            if ev is None:
                if track.streak == 0:
                    track.streak_since = bucket
                track.streak += 1
                if track.streak >= n:
                    _open(track, Event(device_id, "idle_waste", "info", track.streak_since, bucket, "", float(track.streak),
                                       float(n), "min", {}, source=source), float(track.streak))
                    ev = track.open
                    ev.details["minutes"] = n
            else:
                ev.details["minutes"] = ev.details.get("minutes", 0) + 1
                ev.value_worst, ev.updated_at = float(ev.details["minutes"]), bucket
                track.touch(ev)
            if ev is not None:
                ev.message = f"Informacja: bieg jałowy w czasie pracy {ev.details['minutes']} min (próg {n} min)"
        else:
            if ev is not None:
                _close(track, bucket, bucket, "work_resumed")
            track.streak, track.streak_since = 0, None
    _mark_last(track)
    return track
