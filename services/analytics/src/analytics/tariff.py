"""Taryfa (D8–D10, D16): składniki z harmonogramami stref i wersjami stawek; cena minuty = suma składników (zł/kWh netto).

Harmonogram składnika: `zones` (strefy taryfy, np. C22a szczyt / pozaszczyt), `flat` (cała doba, strefa `all`) albo własne
reguły (miesiące × typ dnia × godziny); minuta poza regułami = składnik nie obowiązuje (np. opłata mocowa poza 7–22 w dni robocze).
Wersja stawki obowiązuje od `valid_from` do `valid_to` włącznie (daty lokalne). Brak wersji na dany dzień: ostatnia znana stawka
z flagą `provisional` (D16); wersja oznaczona `provisional: true` w configu też daje flagę.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from .calendar import DAY_TYPES, SiteCalendar
from .errors import ConfigError, day, integer, need, no_unknown, number

KEY = re.compile(r"^[a-z][a-z0-9_]*$")
FLAT_ZONE = "all"


@dataclass(frozen=True)
class Rule:
    months: frozenset[int]
    day_types: frozenset[str]
    hours: tuple[tuple[int, int], ...]
    zone: str

    def matches(self, month: int, day_type: str, hour: int) -> bool:
        return (month in self.months and day_type in self.day_types
                and any(start <= hour < end for start, end in self.hours))


@dataclass(frozen=True)
class Schedule:
    rules: tuple[Rule, ...]
    default: str | None             # strefa poza regułami; None = składnik nie obowiązuje

    def zone(self, month: int, day_type: str, hour: int) -> str | None:
        for rule in self.rules:
            if rule.matches(month, day_type, hour):
                return rule.zone
        return self.default

    def zone_names(self) -> set[str]:
        names = {rule.zone for rule in self.rules}
        if self.default is not None:
            names.add(self.default)
        return names


@dataclass(frozen=True)
class RateVersion:
    valid_from: date
    valid_to: date | None
    rates: dict[str, float]
    provisional: bool
    source: str


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    schedule: Schedule
    versions: tuple[RateVersion, ...]   # rosnąco po valid_from

    def version_for(self, d: date) -> tuple[RateVersion, bool]:
        """(wersja, tymczasowa?) dla doby `d`."""
        for v in self.versions:
            if v.valid_from <= d and (v.valid_to is None or d <= v.valid_to):
                return v, v.provisional
        earlier = [v for v in self.versions if v.valid_from <= d]
        return (earlier[-1] if earlier else self.versions[0]), True

    def known_until(self) -> date | None:
        """Ostatni dzień objęty wpisaną wersją stawki (None = bez końca). Wersja `provisional: true` też się liczy – jej minuty
        i tak mają flagę tymczasowości w cenie; ostrzeżenie 30 dni dotyczy braku JAKIEJKOLWIEK wpisanej stawki."""
        last = self.versions[-1]
        return None if last.valid_to is None else last.valid_to


@dataclass(frozen=True)
class Price:
    zone: str                        # strefa taryfy (np. peak / offpeak)
    total: float                     # zł/kWh netto
    components: dict[str, float]     # klucz składnika -> stawka zł/kWh (tylko obowiązujące w tej minucie)
    provisional: bool


@dataclass(frozen=True)
class Tariff:
    name: str
    zone_labels: dict[str, str]
    zones: Schedule
    components: tuple[Component, ...]

    def price(self, local: datetime, calendar: SiteCalendar) -> Price:
        """Cena minuty zaczynającej się o `local` (czas lokalny)."""
        d = local.date()
        month, day_type, hour = d.month, calendar.day_type(d), local.hour
        zone = self.zones.zone(month, day_type, hour)
        rates: dict[str, float] = {}
        provisional = False
        for comp in self.components:
            comp_zone = zone if comp.schedule is self.zones else comp.schedule.zone(month, day_type, hour)
            if comp_zone is None:
                continue
            version, prov = comp.version_for(d)
            rates[comp.key] = version.rates[comp_zone]
            provisional = provisional or prov
        return Price(zone=zone, total=round(sum(rates.values()), 6), components=rates, provisional=provisional)

    def known_until(self) -> date | None:
        ends = [c.known_until() for c in self.components if c.known_until() is not None]
        return min(ends) if ends else None


def coverage_warnings(tariff: Tariff, calendar: SiteCalendar, today: date, days: int = 30) -> list[str]:
    """Ostrzeżenia D16 / K0-U5: koniec znanych stawek lub listy dni wolnych w ciągu `days` dni, włącznie (koniec ≤ dziś + 30;
    decyzja Grzegorza z review k5: stawki do 31.12 ostrzegają od 1.12), albo już minął. Ta sama reguła w panelu Grafany."""
    out = []
    horizon = today + timedelta(days=days)
    for comp in tariff.components:
        end = comp.known_until()
        if end is not None and end <= horizon:
            state = "minął" if end < today else "mija"
            out.append(f"stawki składnika {comp.key} ({comp.label}): koniec znanych stawek {end} {state} – "
                       "po nim ostatnia stawka jako tymczasowa; dopisz nową wersję w config/site.yaml")
    if calendar.holidays_until <= horizon:
        state = "minął" if calendar.holidays_until < today else "mija"
        out.append(f"dni wolne: lista pełna do {calendar.holidays_until} ({state}) – dopisz kolejny rok w config/site.yaml")
    return out


def _hours(raw: Any, where: str) -> tuple[tuple[int, int], ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{where}: oczekiwana lista przedziałów [od, do) w pełnych godzinach")
    out = []
    for i, pair in enumerate(raw):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ConfigError(f"{where}[{i}]: oczekiwana para [od, do) w pełnych godzinach")
        start, end = integer(pair[0], f"{where}[{i}]", 0, 23), integer(pair[1], f"{where}[{i}]", 1, 24)
        if start >= end:
            raise ConfigError(f"{where}[{i}]: początek {start} musi być przed końcem {end}")
        out.append((start, end))
    out.sort()
    for (a0, a1), (b0, _) in zip(out, out[1:]):
        if b0 < a1:
            raise ConfigError(f"{where}: przedziały godzin nakładają się")
    return tuple(out)


def _schedule(raw: Any, where: str, zones: bool = False) -> Schedule:
    """Reguły stref; `zones` – harmonogram stref taryfy (wymaga `default` i `labels`), inaczej harmonogram składnika."""
    no_unknown(raw, {"rules", "default", "labels"} if zones else {"rules", "default"}, where)
    rules = []
    for i, item in enumerate(need(raw, "rules", where) or []):
        w = f"{where}.rules[{i}]"
        no_unknown(item, {"months", "day_types", "hours", "zone"}, w)
        months = item.get("months", list(range(1, 13)))
        if not isinstance(months, list) or not months:
            raise ConfigError(f"{w}.months: oczekiwana niepusta lista miesięcy 1–12")
        day_types = item.get("day_types", list(DAY_TYPES))
        if not isinstance(day_types, list) or not day_types or any(t not in DAY_TYPES for t in day_types):
            raise ConfigError(f"{w}.day_types: dozwolone {', '.join(DAY_TYPES)}")
        zone = str(need(item, "zone", w))
        if not KEY.match(zone):
            raise ConfigError(f"{w}.zone: {zone!r} – nazwa strefy: małe litery, cyfry, '_'")
        rules.append(Rule(frozenset(integer(m, f"{w}.months", 1, 12) for m in months), frozenset(day_types),
                          _hours(need(item, "hours", w), f"{w}.hours"), zone))
    for a_i, a in enumerate(rules):                     # jedna minuta = najwyżej jedna reguła (bez zależności od kolejności)
        for b in rules[a_i + 1:]:
            if a.months & b.months and a.day_types & b.day_types and any(
                    s0 < e1 and s1 < e0 for s0, e0 in a.hours for s1, e1 in b.hours):
                raise ConfigError(f"{where}.rules: reguły dla stref {a.zone} i {b.zone} nakładają się")
    default = None
    if raw.get("default") is not None:
        default = str(raw["default"])
        if not KEY.match(default):
            raise ConfigError(f"{where}.default: {default!r} – nazwa strefy: małe litery, cyfry, '_'")
    return Schedule(tuple(rules), default)


def _versions(raw: Any, zones: set[str], where: str) -> tuple[RateVersion, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{where}: wymagana co najmniej jedna wersja stawek")
    out = []
    for i, item in enumerate(raw):
        w = f"{where}[{i}]"
        no_unknown(item, {"valid_from", "valid_to", "provisional", "source"} | zones, w)
        start = day(need(item, "valid_from", w), f"{w}.valid_from")
        end = day(item["valid_to"], f"{w}.valid_to") if item.get("valid_to") is not None else None
        if end is not None and end < start:
            raise ConfigError(f"{w}: valid_to {end} przed valid_from {start}")
        rates = {z: number(need(item, z, w), f"{w}.{z}", minimum=0.0) for z in sorted(zones)}
        if any(r > 10 for r in rates.values()):
            raise ConfigError(f"{w}: stawka powyżej 10 zł/kWh – stawki podajemy w zł/kWh (nie zł/MWh)")
        provisional = item.get("provisional", False)
        if not isinstance(provisional, bool):
            raise ConfigError(f"{w}.provisional: oczekiwane true/false")
        source = str(need(item, "source", w)).strip()
        if not source:
            raise ConfigError(f"{w}.source: podaj źródło stawki")
        out.append(RateVersion(start, end, rates, provisional, source))
    out.sort(key=lambda v: v.valid_from)
    for a, b in zip(out, out[1:]):
        if a.valid_to is None or b.valid_from <= a.valid_to:
            raise ConfigError(f"{where}: wersje {a.valid_from} i {b.valid_from} nakładają się (starsza wersja potrzebuje valid_to)")
    return tuple(out)


def load_tariff(raw: Any, where: str = "site.tariff") -> Tariff:
    no_unknown(raw, {"name", "zones", "components"}, where)
    zones_raw = need(raw, "zones", where)
    zones = _schedule(zones_raw, f"{where}.zones", zones=True)
    if zones.default is None:
        raise ConfigError(f"{where}.zones: wymagana strefa domyślna (default) – każda godzina musi mieć strefę")
    labels = zones_raw.get("labels") or {}
    if not isinstance(labels, dict) or set(labels) != zones.zone_names():
        raise ConfigError(f"{where}.zones.labels: podaj polską etykietę dla każdej strefy {sorted(zones.zone_names())}")
    components = []
    keys = set()
    for i, item in enumerate(need(raw, "components", where) or []):
        w = f"{where}.components[{i}]"
        no_unknown(item, {"key", "label", "schedule", "rates"}, w)
        key = str(need(item, "key", w))
        if not KEY.match(key) or key in keys:
            raise ConfigError(f"{w}.key: {key!r} – klucz po angielsku (małe litery, '_'), bez powtórzeń")
        keys.add(key)
        label = str(need(item, "label", w)).strip()
        if not label:
            raise ConfigError(f"{w}.label: podaj polską etykietę składnika")
        sched_raw = need(item, "schedule", w)
        if sched_raw == "zones":
            schedule = zones
        elif sched_raw == "flat":
            schedule = Schedule((), FLAT_ZONE)
        elif isinstance(sched_raw, dict):
            schedule = _schedule(sched_raw, f"{w}.schedule")
        else:
            raise ConfigError(f"{w}.schedule: zones, flat albo słownik z regułami")
        components.append(Component(key, label, schedule,
                                    _versions(need(item, "rates", w), schedule.zone_names(), f"{w}.rates")))
    if not components:
        raise ConfigError(f"{where}.components: wymagany co najmniej jeden składnik")
    return Tariff(str(need(raw, "name", where)), {str(k): str(v) for k, v in labels.items()}, zones, tuple(components))
