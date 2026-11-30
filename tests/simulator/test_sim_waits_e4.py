"""E4-k4b (K4R-U1): pakowaczka czeka na produkt – postoje 10–25 min, 3 na 8 h zmiany, od doby `waits_from`; analityka liczy je jako
stratę biegu jałowego (D7). Historia sprzed `waits_from` bez zmian."""
from __future__ import annotations

import copy
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from simulator.config import ConfigError, load_config_dict
from simulator.samples import Simulator

TZ = ZoneInfo("Europe/Warsaw")
DEV = "sim_pakowaczka"
FIRST = date(2026, 12, 1)


def _model(raw):
    raw["simulator"]["devices"] = [d for d in raw["simulator"]["devices"] if d["id"] in (DEV,)]
    return Simulator(load_config_dict(raw)).meters[DEV][0]


def _packer(raw):
    return next(d for d in raw["simulator"]["devices"] if d["id"] == DEV)


def _without_waits(raw):
    raw = copy.deepcopy(raw)
    for k in ("waits_per_8h", "wait_min_minutes", "wait_max_minutes", "waits_from"):
        _packer(raw)["model"].pop(k)
    return raw


def epoch(y, m, d, hh=0, mm=0):
    return int(datetime(y, m, d, hh, mm, tzinfo=TZ).timestamp())


def waits_of_day(meter, day: date) -> list[tuple[int, int]]:
    """Ciągłe odcinki z mocą modelu = p_idle_kw w stanie pracy (nie przerwa) – postoje w oczekiwaniu na produkt."""
    idle = meter.p["p_idle_kw"] * 1000.0
    start = epoch(day.year, day.month, day.day)
    out, run = [], None
    for t in range(start, start + 86400):
        waiting = meter.cal.state(t) == "work" and meter.model_power(t)[0] == idle
        if waiting and run is None:
            run = t
        elif not waiting and run is not None:
            out.append((run, t))
            run = None
    return out


def test_config_has_three_waits_per_shift_from_1_december(raw_file):
    model = _packer(raw_file)["model"]
    assert (model["waits_per_8h"], model["wait_min_minutes"], model["wait_max_minutes"], str(model["waits_from"])) == \
        (3, 10, 25, "2026-12-01")


def test_history_before_waits_from_is_unchanged(raw_file):
    with_waits, without = _model(copy.deepcopy(raw_file)), _model(_without_waits(raw_file))
    for day in (date(2026, 11, 14), date(2026, 11, 25), date(2026, 11, 30)):
        start = epoch(day.year, day.month, day.day)
        assert all(with_waits.model_power(t) == without.model_power(t) for t in range(start, start + 86400, 7)), day
    assert waits_of_day(with_waits, date(2026, 11, 30)) == []


@pytest.mark.parametrize("day, shifts", [(date(2026, 12, 2), 2), (date(2026, 12, 5), 1), (date(2026, 12, 6), 0)])
def test_three_waits_per_8_hours_of_shift_of_10_to_25_minutes(raw_file, day, shifts):
    """`shifts` = liczba 8-godzinnych zmian zakładu w dobie (blok symulatora 06–22 = 2, sobota 06–14 = 1)."""
    meter = _model(copy.deepcopy(raw_file))
    waits = waits_of_day(meter, day)
    lengths = [(e - s) / 60 for s, e in waits]
    # postój przecięty przerwą liczy się jako dwa odcinki pracy – dopuszczamy krótsze kawałki, ale suma na postój ≤ 25 min
    assert 3 * shifts <= len(waits) <= 3 * shifts + 3, waits
    assert all(l <= 25 for l in lengths)
    total = sum(lengths)
    assert (10 * 3 * shifts * 0.8 if shifts else 0) <= total <= 25 * 3 * shifts
    again = _model(copy.deepcopy(raw_file))
    assert waits_of_day(again, day) == waits                                        # powtarzalność (ziarno, nie zegar)


@pytest.mark.parametrize("mutate, message", [
    (lambda m: m.pop("wait_max_minutes"), "wszystkich parametrów"),
    (lambda m: m.update(wait_min_minutes=30), "wait_min_minutes 30 > wait_max_minutes 25"),
    (lambda m: m.update(waits_per_8h=0), "waits_per_8h"),
    (lambda m: m.update(waits_per_8h=2.5), "waits_per_8h"),
    (lambda m: m.update(waits_from="1.12.2026"), "nie jest datą"),
    (lambda m: m.update(waits_from="20261201"), "nie jest datą"),
    (lambda m: m.update(waits_per_8h=11), "waits_per_8h"),
    (lambda m: m.update(waits_per_8h=True), "waits_per_8h"),
    (lambda m: m.update(wait_max_minutes=90), "za długie"),
    (lambda m: m.update(schedule="always"), "schedule: shifts"),
])
def test_wait_parameters_are_validated(raw_file, mutate, message):
    raw = copy.deepcopy(raw_file)
    mutate(_packer(raw)["model"])
    with pytest.raises(ConfigError, match=message):
        load_config_dict(raw)


def test_analytics_counts_the_waits_as_idle_waste(raw_file):
    """Minuty dnia z postojami przez obliczenie analityki (progi z configu): strata ≈ suma postojów (ciągi > 5 min, D7)."""
    from analytics.compute import MinuteInput, compute_device, day_bounds, grid
    from analytics.config import load_config
    from dbtools import REPO

    meter = _model(copy.deepcopy(raw_file))
    cfg = load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    day = date(2026, 12, 2)
    start, end = day_bounds(day, TZ)
    minutes = grid(start, end)
    inputs = {}
    for m in minutes:
        t0 = int(m.timestamp())
        total = sum(meter.power(t)[0] for t in range(t0, t0 + 60))
        inputs[m] = MinuteInput(m, 60, total, 0)
    rows = compute_device(inputs, minutes, cfg.devices[DEV], cfg.site, 1.0, "t")
    waste = [r for r in rows if r["idle_waste"]]
    wait_minutes = sum(e - s for s, e in waits_of_day(meter, day)) / 60
    assert waste and 0.7 * wait_minutes <= len(waste) <= wait_minutes + 6, (len(waste), wait_minutes)
    assert all(r["time_category"] == "work" and r["state"] == "idle" for r in waste)
    assert sum(r["cost_zl"] for r in waste) > 0
