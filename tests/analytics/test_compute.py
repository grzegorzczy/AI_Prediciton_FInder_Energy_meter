"""E4-k3: obliczenie minuty (bez bazy). Testy obowiązkowe z e4-decyzje.md (zasada nadrzędna, pkt 5) i U2 reviewera k2."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from analytics.compute import MINUTE, MinuteInput, compute_device, day_bounds, grid, mark_idle_waste, minute_row
from analytics.config import load_config
from dbtools import REPO

TZ = ZoneInfo("Europe/Warsaw")


@pytest.fixture(scope="module")
def cfg():
    return load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")


def utc(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=TZ).astimezone(timezone.utc)


def row(cfg, dev, bucket, samples, power_w, errors=0):
    return minute_row(MinuteInput(bucket, samples, samples * power_w, errors), cfg.devices[dev], cfg.site, 1.0, "t")


# --- obowiązkowe (e4-decyzje.md, zasada nadrzędna pkt 5) ---------------------------------------------------------------------

def test_four_second_error_episode_keeps_the_state(cfg):
    full = row(cfg, "finder_7m24_1", utc(2026, 11, 25, 10, 30), 60, 7.0)
    episode = row(cfg, "finder_7m24_1", utc(2026, 11, 25, 10, 31), 56, 7.0, errors=4)
    assert episode["state"] == full["state"] == "run"
    assert episode["coverage"] == pytest.approx(56 / 60) and episode["meter_error_s"] == 4 and episode["gap_s"] == 0
    assert episode["energy_wh"] == pytest.approx(56 * 7.0 / 3600)          # tylko obecne próbki, bez dopełniania


def test_minute_with_only_errors_is_no_data_with_null_energy(cfg):
    r = row(cfg, "finder_7m24_1", utc(2026, 11, 25, 10, 32), 0, 0.0, errors=60)
    assert r["state"] == "no_data" and r["energy_wh"] is None and r["cost_zl"] is None and r["power_avg_w"] is None
    assert r["meter_error_s"] == 60 and r["gap_s"] == 0 and r["coverage"] == 0


def test_plc_offline_is_a_gap_not_a_meter_error(cfg):
    r = minute_row(MinuteInput(utc(2026, 11, 25, 10, 33)), cfg.devices["finder_7m24_1"], cfg.site, 1.0, "t")
    assert r["state"] == "no_data" and r["gap_s"] == 60 and r["meter_error_s"] == 0 and r["energy_wh"] is None


# --- U2 (review k2): jitter próbek nie łamie CHECK meter_error_s + gap_s <= 60 --------------------------------------------------

@pytest.mark.parametrize("samples, errors", [(61, 0), (0, 61), (30, 31), (62, 3)])
def test_jitter_never_gives_more_than_60_missing_seconds(cfg, samples, errors):
    r = row(cfg, "finder_7m24_1", utc(2026, 11, 25, 11, 0), samples, 7.0, errors=errors)
    assert 0 <= r["meter_error_s"] <= 60 and 0 <= r["gap_s"] and r["meter_error_s"] + r["gap_s"] <= 60
    assert 0 <= r["coverage"] <= 1


# --- progi, pokrycie, kategorie, cena ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dev, power, state", [
    ("sim_pasteryzator", 150, "off"), ("sim_pasteryzator", 1299.9, "off"), ("sim_pasteryzator", 1300, "idle"),
    ("sim_pasteryzator", 2500, "idle"), ("sim_pasteryzator", 7500, "run"), ("sim_pasteryzator", 12600, "run"),
    ("sim_chlodnia", 400, "idle"), ("sim_chlodnia", 9500, "run"), ("sim_chlodnia", 100, "off"),
    ("finder_7m24_1", 7.0, "run"), ("finder_7m24_1", 2.9, "off"), ("finder_7m24_1", 3.0, "run"),
])
def test_thresholds(cfg, dev, power, state):
    assert row(cfg, dev, utc(2026, 11, 25, 9, 0), 60, power)["state"] == state


def test_half_coverage_is_not_no_data_and_less_is(cfg):
    assert row(cfg, "finder_7m24_1", utc(2026, 11, 25, 9, 0), 30, 7.0)["state"] == "run"
    low = row(cfg, "finder_7m24_1", utc(2026, 11, 25, 9, 1), 29, 7.0)
    assert low["state"] == "no_data" and low["energy_wh"] == pytest.approx(29 * 7 / 3600)   # energia z obecnych próbek liczona


def test_category_zone_price_and_cost(cfg):
    r = row(cfg, "sim_pasteryzator", utc(2026, 11, 25, 13, 30), 60, 12000)     # przerwa 13:30, zmiana I, pozaszczyt + mocowa
    assert (r["time_category"], r["shift"], r["day_type"], r["zone"]) == ("break", "I", "workday", "offpeak")
    assert r["price_zl_kwh"] == pytest.approx(1.0865) and r["local_day"] == date(2026, 11, 25)
    assert r["cost_zl"] == pytest.approx(12000 * 60 / 3600 / 1000 * 1.0865)
    assert r["price_zl_kwh"] == pytest.approx(sum(r["price_components"].values()))
    night = row(cfg, "sim_pasteryzator", utc(2026, 11, 25, 23, 30), 60, 150)
    assert (night["time_category"], night["shift"], night["price_zl_kwh"]) == ("off_hours", None, pytest.approx(0.8671))
    provisional = row(cfg, "sim_pasteryzator", utc(2027, 1, 4, 9, 0), 60, 12000)
    assert provisional["price_provisional"] is True                                     # D16: brak stawek dystrybucji 2027


# --- bieg jałowy jako strata (D7) ---------------------------------------------------------------------------------------------

def _idle_rows(cfg, dev, start, pattern):
    """pattern: 'i' idle, 'r' run; minuty od start (lokalnie czas pracy)."""
    power = {"i": 2500, "r": 12000} if dev == "sim_pasteryzator" else {"i": 400, "r": 9500}
    return [row(cfg, dev, start + i * MINUTE, 60, power[c]) for i, c in enumerate(pattern)]


def test_idle_longer_than_five_minutes_in_work_is_waste(cfg):
    rows = _idle_rows(cfg, "sim_pasteryzator", utc(2026, 11, 25, 8, 0), "riiiiiirriiiiir")   # 6 idle, potem 5 idle
    mark_idle_waste(rows, cfg.devices["sim_pasteryzator"])
    assert [r["idle_waste"] for r in rows] == [False] + [True] * 6 + [False] * 8


def test_idle_run_is_split_by_a_break_and_by_a_hole_in_the_grid(cfg):
    start = utc(2026, 11, 25, 9, 57)                                  # 9:57–10:02: przerwa od 10:00
    rows = _idle_rows(cfg, "sim_pasteryzator", start, "iiiiii")
    mark_idle_waste(rows, cfg.devices["sim_pasteryzator"])
    assert not any(r["idle_waste"] for r in rows)                     # 3 min pracy + przerwa: idle w przerwie to nie strata
    holed = _idle_rows(cfg, "sim_pasteryzator", utc(2026, 11, 25, 8, 0), "iiii") + \
        _idle_rows(cfg, "sim_pasteryzator", utc(2026, 11, 25, 8, 5), "iiii")
    mark_idle_waste(holed, cfg.devices["sim_pasteryzator"])
    assert not any(r["idle_waste"] for r in holed)


def test_always_devices_never_have_idle_waste(cfg):
    rows = _idle_rows(cfg, "sim_chlodnia", utc(2026, 11, 25, 8, 0), "i" * 20)
    mark_idle_waste(rows, cfg.devices["sim_chlodnia"])
    assert not any(r["idle_waste"] for r in rows)


# --- pełna siatka minut (K0-U1) i doby 23/25 h ----------------------------------------------------------------------------------

@pytest.mark.parametrize("day, minutes", [(date(2026, 3, 29), 1380), (date(2026, 10, 25), 1500), (date(2026, 11, 25), 1440)])
def test_full_grid_of_a_local_day(cfg, day, minutes):
    start, end = day_bounds(day, TZ)
    minutes_list = grid(start, end)
    assert len(minutes_list) == minutes
    rows = compute_device({}, minutes_list, cfg.devices["finder_7m24_1"], cfg.site, 1.0, "t")
    assert len(rows) == minutes and all(r["state"] == "no_data" and r["gap_s"] == 60 for r in rows)
    assert {r["local_day"] for r in rows} == {day}
