"""Okresy (D2): rodzaj + liczba / data → zakres [od, do) w strefie zakładu (Europe/Warsaw z site.yaml).

Zakres liczy KOD, nigdy model (D1: arytmetyka dat to najczęstszy błąd małych modeli). Zasady:
  * doba = od północy do północy czasu lokalnego (23 h w dniu zmiany na czas letni, 25 h na zimowy);
  * tydzień od poniedziałku; miesiąc od 1. dnia;
  * okresy bieżące (today, this_week, this_month, this_year, bieżący `month` / `year`) kończą się na „teraz”;
  * rok (E6 po powrocie): this_year = od 1 stycznia do teraz, last_year = poprzedni rok kalendarzowy, `year` z datą „RRRR”;
  * „ostatnie N dni / godzin” – kroczące jak w Grafanie: teraz − N × 24 h (czas bezwzględny, także przez zmianę czasu);
  * last_weekend – ostatni ZAKOŃCZONY weekend (w sobotę i niedzielę: poprzedni); sobota 00:00 → poniedziałek 00:00;
  * range: data bez godziny w `to` obejmuje cały ten dzień („od 1 do 5 grudnia” = do 6.12 00:00); koniec przycinany do teraz;
  * compare previous: poprzedni okres tej samej długości; dla okresów bieżących – poprzedni dzień / tydzień / miesiąc do tego
    samego dnia i godziny zegara (D2), dla kroczących i `range` – tyle samo czasu bezpośrednio wcześniej.
Wejście `period` jest już po catalog.validate (rodzaj i wymagane pola są).
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .errors import PeriodError, PeriodTooLong

UTC = ZoneInfo("UTC")
EARLIEST = date(2000, 1, 1)          # starsze daty: błąd zamiast przesunięć LMT i przepełnień (dane mają ≤ 90 dni / rok)
MAX_N = 3660
PERIOD_N = ("last_n_hours", "last_n_days", "days_ago")


@dataclass(frozen=True)
class Range:
    start: datetime          # świadome strefy (tz zakładu)
    end: datetime            # wyłącznie; dla „now” start == end
    kind: str

    @property
    def duration(self) -> timedelta:
        # w UTC: odejmowanie dat z tą samą strefą w Pythonie liczy czas zegarowy (doba 25 h wyszłaby 24 h)
        return self.end.astimezone(UTC) - self.start.astimezone(UTC)

    @property
    def days(self) -> float:
        return self.duration.total_seconds() / 86400


def _midnight(d: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(d, time(0), tzinfo=tz)


def _month_start(year: int, month: int) -> date:
    return date(year, month, 1)


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _too_old(d: date) -> date:
    if d < EARLIEST:
        raise PeriodError(f"data {d.isoformat()} jest zbyt odległa (najwcześniej {EARLIEST.isoformat()})")
    return d


def _parse_date(text: str, what: str) -> date:
    try:
        d = date.fromisoformat(text)
    except ValueError:
        raise PeriodError(f"{what}: niepoprawna data {text!r} (oczekiwane RRRR-MM-DD)") from None
    return _too_old(d)


def _parse_month(text: str) -> tuple[int, int]:
    try:
        y, m = text.split("-")
        year, month = int(y), int(m)
        if len(y) != 4 or not 1 <= month <= 12:
            raise ValueError
    except ValueError:
        raise PeriodError(f"miesiąc: niepoprawna wartość {text!r} (oczekiwane RRRR-MM)") from None
    _too_old(date(year, month, 1))
    return year, month


def _parse_year(text: str) -> int:
    if not (isinstance(text, str) and len(text) == 4 and text.isdigit()):
        raise PeriodError(f"rok: niepoprawna wartość {text!r} (oczekiwane RRRR)")
    _too_old(date(int(text), 1, 1))
    return int(text)


def _parse_point(text: str, tz: ZoneInfo, is_end: bool) -> datetime:
    """Data albo data z godziną (czas lokalny). Sama data w `to` = koniec tego dnia (następna północ)."""
    t = text.strip().replace(" ", "T")
    if "T" not in t:
        d = _parse_date(t, "zakres")
        return _midnight(d + timedelta(days=1) if is_end else d, tz)
    try:
        dt = datetime.fromisoformat(t)
    except ValueError:
        raise PeriodError(f"zakres: niepoprawna data z godziną {text!r}") from None
    _too_old(dt.date())
    return dt.astimezone(tz) if dt.tzinfo else _norm(dt.replace(tzinfo=tz), tz)


def _norm(dt: datetime, tz: ZoneInfo) -> datetime:
    """Ujednolicenie przesunięcia strefy (czas nieistniejący przy zmianie na letni → właściwa chwila)."""
    return dt.astimezone(UTC).astimezone(tz)


def _shift_abs(dt: datetime, delta: timedelta, tz: ZoneInfo) -> datetime:
    """Przesunięcie o czas bezwzględny (w UTC), nie zegarowy."""
    return (dt.astimezone(UTC) + delta).astimezone(tz)


def _earlier(a: datetime, b: datetime) -> datetime:
    return a if a.astimezone(UTC) <= b.astimezone(UTC) else b


def resolve(period: dict, now: datetime, tz: ZoneInfo) -> Range:
    if now.tzinfo is None:
        raise ValueError("now musi mieć strefę czasową")
    now = now.astimezone(tz)
    today = now.date()
    kind = period["kind"]
    if kind in PERIOD_N:
        n = period.get("n")
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_N:
            raise PeriodError(f"okres {kind}: liczba musi być od 1 do {MAX_N}")
    if kind == "now":
        return Range(now, now, kind)
    if kind == "today":
        return Range(_midnight(today, tz), now, kind)
    if kind == "yesterday":
        return Range(_midnight(today - timedelta(days=1), tz), _midnight(today, tz), kind)
    if kind == "this_week":
        return Range(_midnight(today - timedelta(days=today.weekday()), tz), now, kind)
    if kind == "last_week":
        monday = today - timedelta(days=today.weekday())
        return Range(_midnight(monday - timedelta(days=7), tz), _midnight(monday, tz), kind)
    if kind == "this_month":
        return Range(_midnight(_month_start(today.year, today.month), tz), now, kind)
    if kind == "last_month":
        first = _month_start(today.year, today.month)
        return Range(_midnight(_add_months(first, -1), tz), _midnight(first, tz), kind)
    if kind == "this_year":
        return Range(_midnight(date(today.year, 1, 1), tz), now, kind)
    if kind == "last_year":
        return Range(_midnight(date(today.year - 1, 1, 1), tz), _midnight(date(today.year, 1, 1), tz), kind)
    if kind == "year":
        year = _parse_year(period["date"])
        if year > today.year:
            raise PeriodError(f"rok {year} jest w przyszłości")
        return Range(_midnight(date(year, 1, 1), tz), _earlier(_midnight(date(year + 1, 1, 1), tz), now), kind)
    if kind == "last_weekend":
        wd = today.weekday()                                    # pn = 0 … nd = 6
        saturday = today - timedelta(days=wd + 2) if wd <= 4 else today - timedelta(days=wd - 5 + 7)
        return Range(_midnight(saturday, tz), _midnight(saturday + timedelta(days=2), tz), kind)
    if kind == "last_n_hours":
        return Range(_shift_abs(now, -timedelta(hours=period["n"]), tz), now, kind)
    if kind == "last_n_days":
        return Range(_shift_abs(now, -timedelta(days=period["n"]), tz), now, kind)
    if kind == "days_ago":
        d = _too_old(today - timedelta(days=period["n"]))
        return Range(_midnight(d, tz), _midnight(d + timedelta(days=1), tz), kind)
    if kind == "day":
        d = _parse_date(period["date"], "dzień")
        if d > today:
            raise PeriodError(f"dzień {d.isoformat()} jest w przyszłości")
        return Range(_midnight(d, tz), _earlier(_midnight(d + timedelta(days=1), tz), now), kind)
    if kind == "month":
        year, month = _parse_month(period["date"])
        first = _month_start(year, month)
        if first > today:
            raise PeriodError(f"miesiąc {period['date']} jest w przyszłości")
        return Range(_midnight(first, tz), _earlier(_midnight(_add_months(first, 1), tz), now), kind)
    if kind == "range":
        start = _parse_point(period["from"], tz, is_end=False)
        end = _parse_point(period["to"], tz, is_end=True)
        if start.astimezone(UTC) >= now.astimezone(UTC):
            raise PeriodError("początek zakresu jest w przyszłości")
        end = _earlier(end, now)
        if start.astimezone(UTC) >= end.astimezone(UTC):
            raise PeriodError("początek zakresu nie jest przed końcem")
        return Range(start, end, kind)
    raise PeriodError(f"nieznany rodzaj okresu {kind!r}")


def _wall_shift(dt: datetime, tz: ZoneInfo, *, days: int = 0, months: int = 0) -> datetime:
    """Ta sama godzina zegara przesunięta o dni / miesiące (koniec miesiąca przycinany: 31.12 → 30.11)."""
    local = dt.astimezone(tz)
    d = _add_months(local.date(), months) + timedelta(days=days)
    return _norm(datetime.combine(d, local.timetz().replace(tzinfo=None), tzinfo=tz), tz)


def previous(period: dict, rng: Range, tz: ZoneInfo) -> Range:
    """compare: previous (D2). `rng` – wynik resolve dla tego samego `period`."""
    kind = period["kind"]
    if kind == "now":
        raise PeriodError("porównanie z poprzednim okresem nie dotyczy „teraz”")
    month_end = _midnight(_add_months(rng.start.date(), 1), tz)
    day_end = _midnight(rng.start.date() + timedelta(days=1), tz)
    is_current_month = kind == "month" and rng.end.astimezone(UTC) < month_end.astimezone(UTC)
    is_partial_day = kind == "day" and rng.end.astimezone(UTC) < day_end.astimezone(UTC)
    if kind in ("today", "yesterday", "days_ago", "day"):
        start = _midnight(rng.start.date() - timedelta(days=1), tz)
        end = _wall_shift(rng.end, tz, days=-1) if kind == "today" or is_partial_day else rng.start
        return Range(start, end, kind)
    if kind in ("this_week", "last_week", "last_weekend"):
        start = _midnight(rng.start.date() - timedelta(days=7), tz)
        end = _wall_shift(rng.end, tz, days=-7) if kind == "this_week" else _midnight(rng.end.date() - timedelta(days=7), tz)
        return Range(start, end, kind)
    if kind in ("this_month", "last_month", "month"):
        start = _midnight(_add_months(rng.start.date(), -1), tz)
        if kind == "this_month" or is_current_month:
            end = _earlier(_wall_shift(rng.end, tz, months=-1), rng.start)
        else:
            end = rng.start
        return Range(start, end, kind)
    if kind in ("this_year", "last_year", "year"):
        start = _midnight(_add_months(rng.start.date(), -12), tz)
        year_end = _midnight(_add_months(rng.start.date(), 12), tz)
        if rng.end.astimezone(UTC) < year_end.astimezone(UTC):            # rok bieżący: do tego samego dnia i godziny rok wcześniej
            end = _earlier(_wall_shift(rng.end, tz, months=-12), rng.start)
        else:
            end = rng.start
        return Range(start, end, kind)
    # kroczące (last_n_hours, last_n_days) i range: tyle samo czasu bezpośrednio wcześniej
    return Range(_shift_abs(rng.start, -rng.duration, tz), rng.start, kind)


def check_length(rng: Range, max_days: int, what: str) -> None:
    """Limit zakresu (D3): dane minutowe 92 dni, dobowe 366, CSV godzinowy i surowe pomiary 31 (U2)."""
    # tolerancja 1 h: miesiąc z dobą 25 h (październik) ma 31 dni kalendarzowych, choć bezwzględnie 31 × 24 h + 1 h
    if rng.duration > timedelta(days=max_days, hours=1):
        raise PeriodTooLong(f"okres {rng.days:.1f} dni jest dłuższy niż {max_days} dni dla {what} – podaj krótszy")
