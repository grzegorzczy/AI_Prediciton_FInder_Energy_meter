"""Wspólne elementy narzędzi T1–T11 (D3, k3).

Narzędzie dostaje wywołanie po `catalog.validate` (wartości domyślne uzupełnione, urządzenie sprawdzone) i kontekst:
połączenie rolą `app_chat` (tylko odczyt), config czatu i chwilę „teraz”. Zwraca `ToolResult` – same dane i metadane;
zdania po polsku składają szablony (`render.py`, k4). Zasady wspólne:
  * „teraz” przychodzi z kontekstu, nigdy z `now()` bazy – ta sama chwila co zapytanie referencyjne (D13 c) i zamrożony zegar testów;
  * zakres [od, do) liczy `periods.resolve`; do danych minutowych bierzemy pełne minuty wewnątrz zakresu;
  * brak danych ≠ zero (etap 4): pokrycie podajemy zawsze, puste sumy zostają None, nie 0;
  * pompa nie ma pomiaru energii (K0-D9) – T1–T3 zwracają status `no_energy_measurement` z listą mierzonych wielkości.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from .. import periods
from ..config import ChatConfig, Device
from ..periods import Range

UTC = ZoneInfo("UTC")
MINUTE = timedelta(minutes=1)


class ToolError(Exception):
    """Narzędzie nie może odpowiedzieć z przyczyny po stronie pytania (np. okres za długi) – komunikat po polsku dla użytkownika."""


@dataclass
class ToolResult:
    tool: str
    args: dict
    status: str = "ok"                 # ok | no_energy_measurement | empty_range | no_data | too_few_days
    period: dict | None = None         # {"kind", "from", "to"} – rozwiązany zakres (D2: odpowiedź zawsze go podaje)
    summary: dict = field(default_factory=dict)
    rows: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ToolContext:
    conn: psycopg.Connection
    cfg: ChatConfig
    now: datetime

    def __post_init__(self) -> None:
        if self.now.tzinfo is None:
            raise ValueError("now musi mieć strefę czasową")

    @property
    def tz(self) -> ZoneInfo:
        return self.cfg.timezone

    @property
    def tz_name(self) -> str:
        return self.cfg.timezone.key

    def query(self, sql: str, params: dict | None = None) -> list[dict]:
        cur = self.conn.execute(sql, params or {})
        return list(cur.fetchall()) if cur.description else []

    def one(self, sql: str, params: dict | None = None) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def device(self, device_id: str) -> Device:
        return self.cfg.devices[device_id]

    def limit(self, key: str) -> int:
        return int(self.cfg.limits[key])


# --- okresy ----------------------------------------------------------------------------------------------------------------------

def resolve(ctx: ToolContext, period: dict, max_days: int | None, what: str) -> Range:
    rng = periods.resolve(period, ctx.now, ctx.tz)
    if max_days is not None:
        periods.check_length(rng, max_days, what)        # PeriodTooLong → kod dopytuje o krótszy okres (D3)
    return rng


def period_info(rng: Range, tz: ZoneInfo) -> dict:
    return {"kind": rng.kind, "from": rng.start.astimezone(tz).isoformat(), "to": rng.end.astimezone(tz).isoformat()}


def full_minutes(rng: Range) -> tuple[datetime, datetime, int]:
    """Pełne minuty wewnątrz [od, do): (pierwsza minuta, koniec ostatniej, liczba). Wiaderka energy_state_1m są minutowe w UTC."""
    start = rng.start.astimezone(UTC)
    end = rng.end.astimezone(UTC)
    first = start.replace(second=0, microsecond=0)
    if first < start:
        first += MINUTE
    last = end.replace(second=0, microsecond=0)
    n = max(0, int((last - first).total_seconds() // 60))
    return first, (last if n else first), n


def is_day_aligned(rng: Range, tz: ZoneInfo) -> bool:
    """Zakres = pełne doby lokalne (od północy do północy) – wtedy wolno czytać energy_daily (limit 366 dni zamiast 92)."""
    s, e = rng.start.astimezone(tz), rng.end.astimezone(tz)
    midnight = lambda t: (t.hour, t.minute, t.second, t.microsecond) == (0, 0, 0, 0)   # noqa: E731
    return midnight(s) and midnight(e) and e.date() > s.date()


def local_days(rng: Range, tz: ZoneInfo) -> list[date]:
    """Doby lokalne, których część leży w zakresie [od, do)."""
    s = rng.start.astimezone(tz)
    e = rng.end.astimezone(tz)
    last = (e - timedelta(microseconds=1)).date() if e > s else s.date()
    out, d = [], s.date()
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


def day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(d, datetime.min.time(), tzinfo=tz)
    end = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def overlap_minutes(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> int:
    s, e = max(a0, b0), min(a1, b1)
    return max(0, int((e - s).total_seconds() // 60))


def day_types(ctx: ToolContext, rng: Range) -> dict:
    """L9: typ dnia jako dopisek – dla jednej doby nazwa, dla dłuższego okresu liczba dób każdego typu."""
    days = local_days(rng, ctx.tz) if rng.end > rng.start else [rng.start.astimezone(ctx.tz).date()]
    counts: dict[str, int] = {}
    for d in days:
        t = ctx.cfg.day_type(d)
        counts[t] = counts.get(t, 0) + 1
    out: dict[str, Any] = {"day_types": counts}
    if len(days) == 1:
        out["day_type"] = ctx.cfg.day_type(days[0])
    return out


# --- urządzenia -----------------------------------------------------------------------------------------------------------------

def energy_devices(ctx: ToolContext, device: str) -> tuple[list[str], list[dict]]:
    """Urządzenia z pomiarem energii dla `device` (id albo "all") i lista pominiętych (pompa – K0-D9)."""
    ids = sorted(ctx.cfg.devices) if device == "all" else [device]
    keep = [d for d in ids if ctx.device(d).has_energy]
    skipped = [{"device": d, "name": ctx.device(d).name, "reason": "no_energy_measurement"}
               for d in ids if not ctx.device(d).has_energy]
    return keep, skipped


def no_energy(tool: str, args: dict, ctx: ToolContext, device: str) -> ToolResult:
    dev = ctx.device(device)
    return ToolResult(tool, args, status="no_energy_measurement",
                      meta={"device": device, "name": dev.name, "source": dev.source,
                            "measured": sorted(dev.metrics)})


def sources(ctx: ToolContext, ids: list[str]) -> list[str]:
    return sorted({ctx.device(d).source for d in ids})


def kwh(wh: float | None) -> float | None:
    return None if wh is None else wh / 1000.0


def ratio(part: float | None, whole: float | None) -> float | None:
    if part is None or not whole:
        return None
    return part / whole


def diff_pct(now: float | None, before: float | None) -> float | None:
    if now is None or before in (None, 0):
        return None
    return (now - before) / before * 100.0
