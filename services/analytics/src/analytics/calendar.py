"""Kalendarz zakładu (D6, D12): zmiany, przerwy, dni wolne, typ dnia. Czas lokalny strefy z config/site.yaml.

Minuta należy do zmiany, przerwy i typu dnia wg lokalnego czasu swojego początku. Dni wolne = poza pracą (także w dzień roboczy).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .errors import ConfigError, clock, day, integer, need, no_unknown

WORK, BREAK, OFF_HOURS = "work", "break", "off_hours"
WORKDAY, SATURDAY, SUNDAY_HOLIDAY = "workday", "saturday", "sunday_holiday"
DAY_TYPES = (WORKDAY, SATURDAY, SUNDAY_HOLIDAY)


@dataclass(frozen=True)
class Shift:
    name: str
    days: frozenset[int]          # ISO: 1 = poniedziałek … 7 = niedziela
    start_min: int
    end_min: int


@dataclass(frozen=True)
class Break:
    start_min: int
    end_min: int


@dataclass(frozen=True)
class SiteCalendar:
    shifts: tuple[Shift, ...]
    breaks: tuple[Break, ...]
    holidays: frozenset[date]
    holidays_until: date

    def is_holiday(self, d: date) -> bool:
        return d in self.holidays

    def day_type(self, d: date) -> str:
        if d in self.holidays or d.isoweekday() == 7:
            return SUNDAY_HOLIDAY
        return SATURDAY if d.isoweekday() == 6 else WORKDAY

    def category(self, local: datetime) -> tuple[str, str | None]:
        """(work | break | off_hours, nazwa zmiany albo None) dla minuty zaczynającej się o `local` (czas lokalny)."""
        d = local.date()
        if d in self.holidays:
            return OFF_HOURS, None
        minute = local.hour * 60 + local.minute
        for shift in self.shifts:
            if d.isoweekday() in shift.days and shift.start_min <= minute < shift.end_min:
                if any(b.start_min <= minute < b.end_min for b in self.breaks):
                    return BREAK, shift.name
                return WORK, shift.name
        return OFF_HOURS, None


def load_calendar(raw: Any, where: str = "site.calendar") -> SiteCalendar:
    no_unknown(raw, {"shifts", "breaks", "holidays", "holidays_until"}, where)
    shifts = []
    names = set()
    for i, item in enumerate(need(raw, "shifts", where) or []):
        w = f"{where}.shifts[{i}]"
        no_unknown(item, {"name", "days", "start", "end"}, w)
        name = str(need(item, "name", w))
        if not name or name in names:
            raise ConfigError(f"{w}: nazwa zmiany pusta albo powtórzona ({name!r})")
        names.add(name)
        days = need(item, "days", w)
        if not isinstance(days, list) or not days:
            raise ConfigError(f"{w}.days: oczekiwana niepusta lista dni 1–7")
        days = frozenset(integer(x, f"{w}.days", 1, 7) for x in days)
        start, end = clock(need(item, "start", w), f"{w}.start"), clock(need(item, "end", w), f"{w}.end")
        if start >= end:
            raise ConfigError(f"{w}: start {item['start']} musi być przed końcem {item['end']} (zmiana w obrębie doby)")
        shifts.append(Shift(name, days, start, end))
    if not shifts:
        raise ConfigError(f"{where}.shifts: wymagana co najmniej jedna zmiana")
    for a_i, a in enumerate(shifts):
        for b in shifts[a_i + 1:]:
            if a.days & b.days and a.start_min < b.end_min and b.start_min < a.end_min:
                raise ConfigError(f"{where}.shifts: zmiany {a.name} i {b.name} nakładają się")
    breaks = []
    for i, item in enumerate(raw.get("breaks") or []):
        w = f"{where}.breaks[{i}]"
        no_unknown(item, {"start", "minutes"}, w)
        start = clock(need(item, "start", w), f"{w}.start")
        minutes = integer(need(item, "minutes", w), f"{w}.minutes", 1, 240)
        breaks.append(Break(start, min(start + minutes, 24 * 60)))
    holidays = set()
    for i, item in enumerate(need(raw, "holidays", where) or []):
        d = day(item, f"{where}.holidays[{i}]")
        if d in holidays:
            raise ConfigError(f"{where}.holidays: powtórzona data {d}")
        holidays.add(d)
    until = day(need(raw, "holidays_until", where), f"{where}.holidays_until")
    late = sorted(d for d in holidays if d > until)
    if late:
        raise ConfigError(f"{where}.holidays: daty po holidays_until {until}: {late}")
    return SiteCalendar(tuple(shifts), tuple(sorted(breaks, key=lambda b: b.start_min)), frozenset(holidays), until)
