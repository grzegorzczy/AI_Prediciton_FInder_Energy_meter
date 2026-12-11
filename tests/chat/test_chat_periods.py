"""E6-k1: okresy (D2) – zakres liczy kod w Europe/Warsaw; zamrożony zegar, doby 23 h i 25 h, tydzień od poniedziałku."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from chat.errors import PeriodError, PeriodTooLong
from chat.periods import check_length, previous, resolve

TZ = ZoneInfo("Europe/Warsaw")


def at(y, mo, d, h=0, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


def r(period, now):
    return resolve(period, now, TZ)


def hours(rng):
    return rng.duration.total_seconds() / 3600


def same(a, b):
    assert a.astimezone(ZoneInfo("UTC")) == b.astimezone(ZoneInfo("UTC")), (a, b)


NOW = at(2026, 12, 9, 14, 30)        # środa


def test_today_and_yesterday():
    t = r({"kind": "today"}, NOW)
    same(t.start, at(2026, 12, 9)); same(t.end, NOW)
    y = r({"kind": "yesterday"}, NOW)
    same(y.start, at(2026, 12, 8)); same(y.end, at(2026, 12, 9)); assert hours(y) == 24


def test_dst_days_have_23_and_25_hours():
    spring = r({"kind": "yesterday"}, at(2026, 3, 30, 12))             # 29.03.2026 – zmiana na czas letni
    assert hours(spring) == 23
    autumn = r({"kind": "yesterday"}, at(2026, 10, 26, 12))            # 25.10.2026 – zmiana na czas zimowy
    assert hours(autumn) == 25
    assert hours(r({"kind": "day", "date": "2026-10-25"}, NOW)) == 25
    assert hours(r({"kind": "days_ago", "n": 1}, at(2026, 3, 30, 8))) == 23


def test_week_starts_on_monday():
    w = r({"kind": "this_week"}, NOW)
    same(w.start, at(2026, 12, 7)); same(w.end, NOW)
    lw = r({"kind": "last_week"}, NOW)
    same(lw.start, at(2026, 11, 30)); same(lw.end, at(2026, 12, 7))
    monday = r({"kind": "this_week"}, at(2026, 12, 7, 0, 0))
    assert monday.duration == timedelta(0)                             # poniedziałek 00:00 – tydzień dopiero się zaczął
    sunday = r({"kind": "this_week"}, at(2026, 12, 13, 23, 0))
    same(sunday.start, at(2026, 12, 7))


def test_months():
    m = r({"kind": "this_month"}, NOW)
    same(m.start, at(2026, 12, 1)); same(m.end, NOW)
    lm = r({"kind": "last_month"}, NOW)
    same(lm.start, at(2026, 11, 1)); same(lm.end, at(2026, 12, 1))
    jan = r({"kind": "last_month"}, at(2027, 1, 15))
    same(jan.start, at(2026, 12, 1)); same(jan.end, at(2027, 1, 1))
    nov = r({"kind": "month", "date": "2026-11"}, NOW)
    same(nov.start, at(2026, 11, 1)); same(nov.end, at(2026, 12, 1))
    cur = r({"kind": "month", "date": "2026-12"}, NOW)
    same(cur.end, NOW)                                                  # bieżący miesiąc kończy się na „teraz”
    oct_ = r({"kind": "month", "date": "2026-10"}, NOW)
    assert hours(oct_) == 31 * 24 + 1                                   # październik z dobą 25 h


def test_last_n_is_rolling_like_grafana():
    d = r({"kind": "last_n_days", "n": 7}, NOW)
    same(d.end, NOW); assert d.duration == timedelta(days=7)
    h = r({"kind": "last_n_hours", "n": 24}, NOW)
    assert h.duration == timedelta(hours=24)
    across = r({"kind": "last_n_days", "n": 3}, at(2026, 10, 27, 12))  # przez zmianę czasu: bezwzględnie 72 h
    assert across.duration == timedelta(hours=72)
    same(across.start, at(2026, 10, 24, 13))                            # zegarowo 13:00 (w CEST), nie 12:00


def test_days_ago_and_day():
    d = r({"kind": "days_ago", "n": 2}, NOW)                            # „przedwczoraj”
    same(d.start, at(2026, 12, 7)); same(d.end, at(2026, 12, 8))
    ten = r({"kind": "days_ago", "n": 10}, NOW)
    same(ten.start, at(2026, 11, 29))
    day = r({"kind": "day", "date": "2026-12-01"}, NOW)
    same(day.start, at(2026, 12, 1)); same(day.end, at(2026, 12, 2))
    today = r({"kind": "day", "date": "2026-12-09"}, NOW)
    same(today.end, NOW)


@pytest.mark.parametrize("now, saturday", [
    (at(2026, 12, 7, 9), at(2026, 12, 5)),      # poniedziałek → miniony weekend 5–6.12
    (at(2026, 12, 9, 9), at(2026, 12, 5)),      # środa
    (at(2026, 12, 12, 9), at(2026, 12, 5)),     # sobota → poprzedni (zakończony) weekend
    (at(2026, 12, 13, 22), at(2026, 12, 5)),    # niedziela → poprzedni
    (at(2026, 12, 14, 0, 1), at(2026, 12, 12)), # poniedziałek po północy → właśnie zakończony
])
def test_last_weekend_is_the_last_completed_one(now, saturday):
    w = r({"kind": "last_weekend"}, now)
    same(w.start, saturday); same(w.end, saturday + timedelta(days=2))


def test_range_includes_the_end_date_and_is_clipped_to_now():
    g = r({"kind": "range", "from": "2026-12-01", "to": "2026-12-05"}, NOW)
    same(g.start, at(2026, 12, 1)); same(g.end, at(2026, 12, 6))       # „od 1 do 5 grudnia” = z 5.12
    t = r({"kind": "range", "from": "2026-12-08T06:00", "to": "2026-12-08 14:00"}, NOW)
    same(t.start, at(2026, 12, 8, 6)); same(t.end, at(2026, 12, 8, 14))
    c = r({"kind": "range", "from": "2026-12-01", "to": "2026-12-31"}, NOW)
    same(c.end, NOW)


@pytest.mark.parametrize("period, msg", [
    ({"kind": "day", "date": "2026-12-10"}, "przyszłości"),
    ({"kind": "month", "date": "2027-01"}, "przyszłości"),
    ({"kind": "range", "from": "2026-12-05", "to": "2026-12-01"}, "nie jest przed"),
    ({"kind": "range", "from": "2026-12-10", "to": "2026-12-12"}, "przyszłości"),
    ({"kind": "day", "date": "1.12.2026"}, "niepoprawna"),
    ({"kind": "month", "date": "2026-13"}, "niepoprawna"),
])
def test_bad_periods_are_rejected_with_a_polish_message(period, msg):
    with pytest.raises(PeriodError, match=msg):
        r(period, NOW)


def test_now_requires_timezone_and_now_kind_is_an_instant():
    n = r({"kind": "now"}, NOW)
    assert n.start == n.end == NOW
    with pytest.raises(ValueError):
        resolve({"kind": "today"}, datetime(2026, 12, 9, 12), TZ)


def p(period, now=NOW):
    return previous(period, r(period, now), TZ)


def test_compare_this_week_goes_to_the_same_weekday_and_hour():
    prev = p({"kind": "this_week"})
    same(prev.start, at(2026, 11, 30)); same(prev.end, at(2026, 12, 2, 14, 30))


def test_compare_calendar_periods():
    same(p({"kind": "today"}).start, at(2026, 12, 8)); same(p({"kind": "today"}).end, at(2026, 12, 8, 14, 30))
    y = p({"kind": "yesterday"})
    same(y.start, at(2026, 12, 7)); same(y.end, at(2026, 12, 8))
    lw = p({"kind": "last_week"})
    same(lw.start, at(2026, 11, 23)); same(lw.end, at(2026, 11, 30))
    lm = p({"kind": "last_month"})
    same(lm.start, at(2026, 10, 1)); same(lm.end, at(2026, 11, 1))
    m = p({"kind": "month", "date": "2026-11"})
    same(m.start, at(2026, 10, 1)); same(m.end, at(2026, 11, 1))
    we = p({"kind": "last_weekend"})
    same(we.start, at(2026, 11, 28)); same(we.end, at(2026, 11, 30))


def test_compare_this_month_clips_the_end_of_a_shorter_month():
    prev = p({"kind": "this_month"}, at(2026, 12, 31, 15))
    same(prev.start, at(2026, 11, 1)); same(prev.end, at(2026, 11, 30, 15))
    mar = p({"kind": "this_month"}, at(2027, 3, 31, 10))
    same(mar.end, at(2027, 2, 28, 10))


def test_compare_rolling_and_range_take_the_same_length_before():
    d = p({"kind": "last_n_days", "n": 7})
    same(d.end, NOW - timedelta(days=7)); assert d.duration == timedelta(days=7)
    h = p({"kind": "last_n_hours", "n": 24}, at(2026, 10, 25, 12))     # przez dobę 25 h – bezwzględnie 24 h wcześniej
    assert h.duration == timedelta(hours=24)
    g = p({"kind": "range", "from": "2026-12-01", "to": "2026-12-05"})
    same(g.start, at(2026, 11, 26)); same(g.end, at(2026, 12, 1))
    with pytest.raises(PeriodError):
        p({"kind": "now"})


def test_check_length_limits():
    check_length(r({"kind": "last_n_days", "n": 92}, NOW), 92, "danych minutowych")
    with pytest.raises(PeriodTooLong, match="krótszy"):
        check_length(r({"kind": "last_n_days", "n": 93}, NOW), 92, "danych minutowych")
    check_length(r({"kind": "month", "date": "2026-10"}, NOW), 31, "CSV godzinowego")   # 31 dni + 1 h (doba 25 h) mieści się
    with pytest.raises(PeriodTooLong):
        check_length(r({"kind": "range", "from": "2026-11-01", "to": "2026-12-02"}, NOW), 31, "CSV godzinowego")


def test_compare_partial_day_current_month_and_today_on_a_dst_day():
    d = p({"kind": "day", "date": "2026-12-09"})                            # dziś jako `day` – do tej samej godziny wczoraj
    same(d.start, at(2026, 12, 8)); same(d.end, at(2026, 12, 8, 14, 30))
    m = p({"kind": "month", "date": "2026-12"})                             # bieżący miesiąc jako `month`
    same(m.start, at(2026, 11, 1)); same(m.end, at(2026, 11, 9, 14, 30))
    t = p({"kind": "today"}, at(2026, 10, 26, 12))                          # wczoraj (25.10) miało 25 h – ta sama godzina zegara
    same(t.start, at(2026, 10, 25)); same(t.end, at(2026, 10, 25, 12))
    assert hours(t) == 13


@pytest.mark.parametrize("period", [
    {"kind": "day", "date": "0001-01-01"}, {"kind": "month", "date": "0999-01"},
    {"kind": "range", "from": "0001-01-01", "to": "2026-12-01"}, {"kind": "last_n_days", "n": 10**9},
    {"kind": "days_ago", "n": 10**7}, {"kind": "days_ago", "n": 0}, {"kind": "last_n_hours", "n": True},
])
def test_absurd_periods_give_period_error_not_overflow_w2(period):
    with pytest.raises(PeriodError):
        r(period, NOW)


def test_nonexistent_local_time_in_range_is_normalized_c1():
    g = r({"kind": "range", "from": "2026-03-29T02:30", "to": "2026-03-29T05:00"}, NOW)   # 02:30 nie istnieje (zmiana czasu)
    assert g.start.utcoffset() == timedelta(hours=2)                         # znormalizowane do 03:30 CEST
    prev = p({"kind": "range", "from": "2026-03-29T02:30", "to": "2026-03-29T05:00"})
    assert prev.start.astimezone(ZoneInfo("UTC")) < prev.end.astimezone(ZoneInfo("UTC"))
    assert prev.start.replace(tzinfo=None) < prev.end.replace(tzinfo=None)  # także na zegarze


# --- rok (E6 po powrocie) ------------------------------------------------------------------------------------------------------

YEAR_NOW = at(2026, 12, 11, 10)


def test_year_periods_ranges():
    ty = r({"kind": "this_year"}, YEAR_NOW)
    same(ty.start, at(2026, 1, 1)); same(ty.end, YEAR_NOW)
    ly = r({"kind": "last_year"}, YEAR_NOW)
    same(ly.start, at(2025, 1, 1)); same(ly.end, at(2026, 1, 1))
    assert ly.days == 365                                    # doba 23 h i 25 h znoszą się w roku
    cur = r({"kind": "year", "date": "2026"}, YEAR_NOW)      # rok bieżący jako `year` kończy się na „teraz”
    same(cur.start, ty.start); same(cur.end, ty.end)
    y25 = r({"kind": "year", "date": "2025"}, YEAR_NOW)
    same(y25.start, ly.start); same(y25.end, ly.end)
    leap = r({"kind": "year", "date": "2024"}, YEAR_NOW)
    assert leap.days == 366
    jan = r({"kind": "last_year"}, at(2027, 1, 1, 0, 30))    # pół godziny po północy nowego roku
    same(jan.start, at(2026, 1, 1)); same(jan.end, at(2027, 1, 1))


def test_year_periods_fit_the_daily_limit_but_not_the_minute_limit():
    for period in ({"kind": "this_year"}, {"kind": "last_year"}, {"kind": "year", "date": "2024"}):
        check_length(r(period, at(2026, 12, 31, 23, 59)), 366, "danych dobowych")
    with pytest.raises(PeriodTooLong):
        check_length(r({"kind": "last_year"}, YEAR_NOW), 92, "danych minutowych")
    check_length(r({"kind": "this_year"}, at(2026, 3, 1, 8)), 92, "danych minutowych")       # początek roku – mieści się


@pytest.mark.parametrize("period, message", [
    ({"kind": "year", "date": "2027"}, "przyszłości"),
    ({"kind": "year", "date": "26"}, "niepoprawna"),
    ({"kind": "year", "date": "2026-11"}, "niepoprawna"),
    ({"kind": "year", "date": "1999"}, "zbyt odległa"),
])
def test_year_period_errors(period, message):
    with pytest.raises(PeriodError, match=message):
        r(period, YEAR_NOW)


def test_compare_year_periods():
    ty = {"kind": "this_year"}
    prev = previous(ty, r(ty, YEAR_NOW), TZ)                  # do tego samego dnia i godziny rok wcześniej
    same(prev.start, at(2025, 1, 1)); same(prev.end, at(2025, 12, 11, 10))
    ly = {"kind": "last_year"}
    prev = previous(ly, r(ly, YEAR_NOW), TZ)
    same(prev.start, at(2024, 1, 1)); same(prev.end, at(2025, 1, 1))
    y = {"kind": "year", "date": "2026"}
    prev = previous(y, r(y, YEAR_NOW), TZ)
    same(prev.start, at(2025, 1, 1)); same(prev.end, at(2025, 12, 11, 10))
    leap_day = at(2028, 2, 29, 12)                           # 29 lutego → 28 lutego rok wcześniej
    prev = previous(ty, r(ty, leap_day), TZ)
    same(prev.end, at(2027, 2, 28, 12))
