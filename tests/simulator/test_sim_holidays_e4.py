"""E4-k1 (D6): dni wolne w kalendarzu symulatora = dni wolne zakładu (config/site.yaml), ale dopiero od 24.12.2026 – wgrana
historia (pompa od 4.09, liczniki od 14.11; 11.11.2026 jest w historii pompy) nie może się zmienić."""
from __future__ import annotations

import copy
from datetime import date, datetime, timezone

import yaml

from dbtools import REPO
from simulator.config import load_config_dict
from simulator.samples import Simulator

FIRST_SIM_HOLIDAY = date(2026, 12, 24)


def test_simulator_holidays_equal_site_holidays_from_24_december(raw_file):
    with open(REPO / "config" / "site.yaml", encoding="utf-8") as handle:
        site = yaml.safe_load(handle)
    site_days = {date.fromisoformat(str(d)) for d in site["calendar"]["holidays"]}
    sim_days = {date.fromisoformat(str(d)) for d in raw_file["simulator"]["calendar"]["holidays"]}
    assert sim_days == {d for d in site_days if d >= FIRST_SIM_HOLIDAY}
    assert date(2026, 11, 11) not in sim_days


def _models(raw, holidays):
    raw = copy.deepcopy(raw)
    raw["simulator"]["calendar"]["holidays"] = holidays
    sim = Simulator(load_config_dict(raw))
    return {dev_id: meter for dev_id, (meter, _counter) in sim.meters.items()}, sim.pumps


def _at(models, t):
    meters, pumps = models
    out = {dev_id: meter.sample(t) for dev_id, meter in meters.items()}
    out.update({dev_id: pump.sample(t) for dev_id, pump in pumps.items()})
    return out


def test_history_before_24_december_is_unchanged_and_24_december_is_a_holiday(raw_file):
    old, new = _models(raw_file, []), _models(raw_file, raw_file["simulator"]["calendar"]["holidays"])
    for moment in (datetime(2026, 9, 7, 8, 0), datetime(2026, 11, 11, 9, 30), datetime(2026, 11, 25, 9, 0),
                   datetime(2026, 12, 23, 13, 0), datetime(2026, 12, 23, 20, 59)):
        t = int(moment.replace(tzinfo=timezone.utc).timestamp())
        assert _at(old, t) == _at(new, t), moment
    t = int(datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc).timestamp())       # czwartek 10:00 lokalnie: w pracy -> wolne
    before, after = _at(old, t), _at(new, t)
    assert after["sim_pasteryzator"]["active_power"] < before["sim_pasteryzator"]["active_power"]
    assert after["sim_pump_p101"]["speed"] == 0 < before["sim_pump_p101"]["speed"]
