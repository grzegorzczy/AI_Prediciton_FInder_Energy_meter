"""E4-k1: kalendarz zakładu i taryfa z config/site.yaml (bez bazy). Dzień kontrolny 25.11.2026, zmiany stawek, doby 23/25 h."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import yaml

from analytics.calendar import BREAK, OFF_HOURS, SATURDAY, SUNDAY_HOLIDAY, WORK, WORKDAY
from analytics.config import load_site
from analytics.tariff import coverage_warnings
from dbtools import REPO

TZ = ZoneInfo("Europe/Warsaw")


@pytest.fixture(scope="module")
def site():
    with open(REPO / "config" / "site.yaml", encoding="utf-8") as handle:
        return load_site(yaml.safe_load(handle))


def local(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


def easter(year: int) -> date:
    """Niezależne źródło dat ruchomych: algorytm Meeusa/Jonesa/Butchera (kalendarz gregoriański)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def polish_holidays(year: int) -> set[date]:
    """Dni ustawowo wolne (ustawa z 18.01.1951 z późn. zm.; Wigilia od 2025)."""
    e = easter(year)
    fixed = [(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)]
    return {date(year, m, d) for m, d in fixed} | {e, e + timedelta(days=1), e + timedelta(days=49), e + timedelta(days=60)}


def test_holidays_match_an_independent_computation(site):
    assert site.calendar.holidays == polish_holidays(2026) | polish_holidays(2027)
    assert site.calendar.holidays_until == date(2027, 12, 31)
    assert easter(2026) == date(2026, 4, 5) and easter(2027) == date(2027, 3, 28)


@pytest.mark.parametrize("moment, expected", [
    (local(2026, 11, 25, 5, 59), (OFF_HOURS, None)),
    (local(2026, 11, 25, 6, 0), (WORK, "I")),
    (local(2026, 11, 25, 10, 0), (BREAK, "I")), (local(2026, 11, 25, 10, 14), (BREAK, "I")),
    (local(2026, 11, 25, 10, 15), (WORK, "I")),
    (local(2026, 11, 25, 13, 30), (BREAK, "I")), (local(2026, 11, 25, 13, 59), (BREAK, "I")),
    (local(2026, 11, 25, 14, 0), (WORK, "II")),
    (local(2026, 11, 25, 18, 0), (BREAK, "II")), (local(2026, 11, 25, 18, 15), (WORK, "II")),
    (local(2026, 11, 25, 21, 59), (WORK, "II")), (local(2026, 11, 25, 22, 0), (OFF_HOURS, None)),
    (local(2026, 11, 28, 13, 45), (BREAK, "I")),             # sobota: tylko zmiana I
    (local(2026, 11, 28, 14, 0), (OFF_HOURS, None)), (local(2026, 11, 28, 18, 5), (OFF_HOURS, None)),
    (local(2026, 11, 29, 10, 0), (OFF_HOURS, None)),         # niedziela
    (local(2026, 11, 11, 10, 30), (OFF_HOURS, None)),        # święto w dzień roboczy (D12)
])
def test_time_categories(site, moment, expected):
    assert site.calendar.category(moment) == expected


def test_day_types(site):
    cal = site.calendar
    assert cal.day_type(date(2026, 11, 25)) == WORKDAY and cal.day_type(date(2026, 11, 28)) == SATURDAY
    assert cal.day_type(date(2026, 11, 29)) == SUNDAY_HOLIDAY and cal.day_type(date(2026, 11, 11)) == SUNDAY_HOLIDAY
    assert cal.day_type(date(2026, 8, 15)) == SUNDAY_HOLIDAY                       # święto w sobotę


# Ceny godzinowe dnia kontrolnego 25.11.2026 (e4-decyzje.md, „Taryfa 2026”) i dnia wolnego.
WORKDAY_NOV = {0: 0.8671, 6: 0.8671, 7: 1.0865, 8: 1.2322, 10: 1.2322, 11: 1.0865, 15: 1.0865, 16: 1.2322, 20: 1.2322,
               21: 1.0865, 22: 0.8671, 23: 0.8671}
FREE_NOV = {7: 0.8671, 8: 1.0128, 10: 1.0128, 11: 0.8671, 16: 1.0128, 20: 1.0128, 21: 0.8671}


@pytest.mark.parametrize("hour, price", sorted(WORKDAY_NOV.items()))
def test_control_day_hourly_prices(site, hour, price):
    p = site.tariff.price(local(2026, 11, 25, hour, 30), site.calendar)
    assert p.total == pytest.approx(price, abs=1e-9) and not p.provisional
    assert p.total == pytest.approx(sum(p.components.values()), abs=1e-9)                        # K0-U3: suma = cena
    assert p.zone == ("peak" if hour in (8, 9, 10, 16, 17, 18, 19, 20) else "offpeak")


@pytest.mark.parametrize("day", [date(2026, 11, 28), date(2026, 11, 29), date(2026, 11, 11)])
@pytest.mark.parametrize("hour, price", sorted(FREE_NOV.items()))
def test_saturday_sunday_and_holiday_have_no_capacity_fee(site, day, hour, price):
    p = site.tariff.price(datetime(day.year, day.month, day.day, hour, 0, tzinfo=TZ), site.calendar)
    assert p.total == pytest.approx(price, abs=1e-9) and "capacity" not in p.components


def test_component_keys_and_labels(site):
    assert [c.key for c in site.tariff.components] == ["energy", "distribution", "quality", "res", "chp", "capacity"]
    assert all(c.label.strip() for c in site.tariff.components)                         # etykiety po polsku dla Grafany
    assert all(v.source.strip() for c in site.tariff.components for v in c.versions)    # każda stawka ze źródłem
    assert site.tariff.zone_labels == {"peak": "szczyt", "offpeak": "pozaszczyt"}


def test_rate_changes(site):
    price = site.tariff.price
    jan, feb = price(local(2026, 1, 31, 23, 59), site.calendar), price(local(2026, 2, 1, 0, 0), site.calendar)
    assert jan.components["quality"] == 0.0331 and feb.components["quality"] == 0.0332            # 1.02.2026 o 00:00
    dec, new_year = price(local(2026, 12, 31, 23, 59), site.calendar), price(local(2027, 1, 1, 0, 0), site.calendar)
    assert dec.components["res"] == 0.0073 and new_year.components["res"] == 0.0064                # 1.01.2027 o 00:00
    assert not dec.provisional and new_year.provisional
    y27 = price(local(2027, 1, 4, 9), site.calendar)                                               # poniedziałek, szczyt
    assert y27.components["capacity"] == 0.1925 and y27.components["res"] == 0.0064 and y27.components["chp"] == 0.00383
    assert y27.components["distribution"] == 0.2758 and y27.provisional        # D16: brak stawki 2027 -> ostatnia, tymczasowa
    q1, q2 = price(local(2027, 3, 31, 9), site.calendar), price(local(2027, 4, 1, 9), site.calendar)
    assert q1.components["capacity"] == 0.1925 and q2.components["capacity"] == 0.2141             # 1.04.2027
    assert not price(local(2026, 12, 31, 9), site.calendar).provisional


def _local_minutes(site, day: date) -> list[datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=TZ).astimezone(timezone.utc)
    nxt = day + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=TZ).astimezone(timezone.utc)
    return [(start + timedelta(minutes=i)).astimezone(TZ) for i in range(int((end - start).total_seconds() // 60))]


@pytest.mark.parametrize("day, minutes", [(date(2026, 3, 29), 23 * 60), (date(2026, 10, 25), 25 * 60), (date(2026, 11, 25), 1440)])
def test_dst_days_have_23_or_25_hours_and_every_minute_has_a_price(site, day, minutes):
    grid = _local_minutes(site, day)
    assert len(grid) == minutes
    prices = [site.tariff.price(m, site.calendar) for m in grid]
    assert all(p.total > 0 and p.zone in ("peak", "offpeak") for p in prices)
    if day == date(2026, 10, 25):                                  # godzina 2:00–3:00 dwa razy: obie pozaszczyt, poza pracą
        repeated = [m for m in grid if m.hour == 2]
        assert len(repeated) == 120 and {site.tariff.price(m, site.calendar).zone for m in repeated} == {"offpeak"}
        assert {site.calendar.category(m) for m in repeated} == {(OFF_HOURS, None)}
    if day == date(2026, 3, 29):                                   # 2:00–3:00 nie istnieje
        assert not any(m.hour == 2 for m in grid)


def test_coverage_warnings(site):
    assert coverage_warnings(site.tariff, site.calendar, date(2026, 11, 29)) == []
    # granica reguły ≤ (D16, review k5): koniec stawek 31.12.2026 – 30 dni przed (1.12) świeci, 31 dni przed (30.11) nie
    assert coverage_warnings(site.tariff, site.calendar, date(2026, 11, 30)) == []
    first = coverage_warnings(site.tariff, site.calendar, date(2026, 12, 1))
    assert any("distribution" in w for w in first) and any("quality" in w for w in first)
    # lista dni wolnych do 31.12.2027: 1.12.2027 świeci, 30.11.2027 nie
    assert not any("dni wolne" in w for w in coverage_warnings(site.tariff, site.calendar, date(2027, 11, 30)))
    assert any("dni wolne" in w for w in coverage_warnings(site.tariff, site.calendar, date(2027, 12, 1)))
    warnings = coverage_warnings(site.tariff, site.calendar, date(2026, 12, 5))
    assert any("distribution" in w for w in warnings) and any("quality" in w for w in warnings)
    late = coverage_warnings(site.tariff, site.calendar, date(2027, 12, 10))
    assert any("dni wolne" in w for w in late)
