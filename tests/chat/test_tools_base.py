"""k3: pomocniki narzędzi bez bazy – pełne minuty zakresu, doby lokalne (23/25 h), typ dnia z site.yaml (L9), urządzenia z energią."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from chat.periods import Range
from chat.tools import base

TZ = ZoneInfo("Europe/Warsaw")


def rng(a, b):
    return Range(a, b, "range")


def test_full_minutes_rounds_start_up_and_end_down():
    first, last, n = base.full_minutes(rng(datetime(2026, 12, 2, 8, 0, 30, tzinfo=TZ), datetime(2026, 12, 2, 8, 5, 10, tzinfo=TZ)))
    assert (first.astimezone(TZ).minute, last.astimezone(TZ).minute, n) == (1, 5, 4)
    assert base.full_minutes(rng(datetime(2026, 12, 2, 0, 0, tzinfo=TZ), datetime(2026, 12, 2, 0, 0, 40, tzinfo=TZ)))[2] == 0


def test_day_alignment_and_local_days_over_dst():
    r = rng(datetime(2026, 10, 25, tzinfo=TZ), datetime(2026, 10, 26, tzinfo=TZ))
    assert base.is_day_aligned(r, TZ) and base.local_days(r, TZ) == [date(2026, 10, 25)]
    assert base.full_minutes(r)[2] == 1500                                     # doba 25 h
    assert base.full_minutes(rng(datetime(2026, 3, 29, tzinfo=TZ), datetime(2026, 3, 30, tzinfo=TZ)))[2] == 1380
    assert not base.is_day_aligned(rng(datetime(2026, 10, 25, tzinfo=TZ), datetime(2026, 10, 25, 12, tzinfo=TZ)), TZ)
    assert base.local_days(rng(datetime(2026, 11, 25, 10, 17, tzinfo=TZ), datetime(2026, 12, 2, 10, 17, tzinfo=TZ)), TZ) == \
        [date(2026, 11, d) for d in range(25, 31)] + [date(2026, 12, 1), date(2026, 12, 2)]


@pytest.mark.parametrize("d,expected", [(date(2026, 11, 11), "sunday_holiday"), (date(2026, 11, 28), "saturday"),
                                        (date(2026, 11, 29), "sunday_holiday"), (date(2026, 12, 1), "workday"),
                                        (date(2026, 12, 24), "sunday_holiday")])
def test_day_type_from_site_calendar(cfg, d, expected):
    assert cfg.day_type(d) == expected


def test_energy_devices_skip_pump(cfg):
    class Ctx:
        def __init__(self, cfg):
            self.cfg = cfg

        def device(self, d):
            return self.cfg.devices[d]

    ids, skipped = base.energy_devices(Ctx(cfg), "all")
    assert "sim_pump_p101" not in ids and [s["device"] for s in skipped] == ["sim_pump_p101"]
    assert base.energy_devices(Ctx(cfg), "sim_pump_p101") == ([], [{"device": "sim_pump_p101", "name": cfg.devices[
        "sim_pump_p101"].name, "reason": "no_energy_measurement"}])


def test_diff_and_ratio_keep_missing_as_none():
    assert base.diff_pct(110, 100) == pytest.approx(10) and base.diff_pct(5, 0) is None and base.diff_pct(None, 3) is None
    assert base.ratio(None, 10) is None and base.ratio(1, 0) is None and base.kwh(None) is None
