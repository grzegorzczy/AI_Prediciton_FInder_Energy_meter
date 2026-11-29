"""E4-k1: config analityki – progi urządzeń (D5) i walidacja site.yaml / bloków analytics (każdy błąd = ConfigError z miejscem)."""
from __future__ import annotations

import copy
import subprocess
import sys

import pytest
import yaml

from analytics.config import load_config, load_config_dicts, main
from analytics.errors import ConfigError
from dbtools import REPO

DEVICES = REPO / "config" / "devices.yaml"
SITE = REPO / "config" / "site.yaml"


@pytest.fixture(scope="module")
def raws():
    with open(DEVICES, encoding="utf-8") as a, open(SITE, encoding="utf-8") as b:
        return yaml.safe_load(a), yaml.safe_load(b)


def test_repo_config_loads_with_the_approved_thresholds():
    cfg = load_config(DEVICES, SITE)
    got = {d.device_id: (d.source, d.calendar, d.off_below_w, d.run_above_w, d.idle_waste_after_min) for d in cfg.devices.values()}
    assert got == {                                                       # e4-k0-plan, tabela progów (zatwierdzona w K0 review)
        "finder_7m24_1": ("real", "always", 3, 3, None),
        "sim_pasteryzator": ("sim", "shifts", 1300, 7500, 5),
        "sim_chlodnia": ("sim", "always", 200, 5000, None),
        "sim_mieszalnik": ("sim", "shifts", 180, 3000, 5),
        "sim_pakowaczka": ("sim", "shifts", 500, 1800, 5),
    }
    assert "sim_pump_p101" not in cfg.devices                                       # pompa poza etapem 4 (K0-D9)
    assert len(cfg.fingerprint) == 16


def test_fingerprint_changes_with_thresholds_and_tariff(raws):
    devices, site = raws
    base = load_config_dicts(devices, site).fingerprint
    d2 = copy.deepcopy(devices)
    d2["devices"][0]["analytics"]["run_above_w"] = 4
    s2 = copy.deepcopy(site)
    s2["tariff"]["components"][0]["rates"][0]["peak"] = 0.7
    assert len({base, load_config_dicts(d2, site).fingerprint, load_config_dicts(devices, s2).fingerprint}) == 3


def _sim(raw, dev_id):
    return next(d for d in raw["simulator"]["devices"] if d["id"] == dev_id)


DEVICE_ERRORS = [
    ("brak bloku", lambda d: d["devices"][0].pop("analytics"), "devices.finder_7m24_1: brak pola 'analytics'"),
    ("zły kalendarz", lambda d: d["devices"][0]["analytics"].update(calendar="24/7"), "calendar"),
    ("run < off", lambda d: _sim(d, "sim_mieszalnik")["analytics"].update(run_above_w=100), "run_above_w 100 < off_below_w 180"),
    ("tekst zamiast liczby", lambda d: _sim(d, "sim_pakowaczka")["analytics"].update(off_below_w="500"), "off_below_w"),
    ("ujemny próg", lambda d: _sim(d, "sim_pakowaczka")["analytics"].update(off_below_w=-1), "off_below_w"),
    ("shifts bez idle_waste", lambda d: _sim(d, "sim_pasteryzator")["analytics"].pop("idle_waste_after_min"), "idle_waste_after_min"),
    ("always z idle_waste", lambda d: _sim(d, "sim_chlodnia")["analytics"].update(idle_waste_after_min=5), "tylko dla calendar: shifts"),
    ("literówka", lambda d: _sim(d, "sim_chlodnia")["analytics"].update(off_below=1), "nieznane klucze"),
    ("pompa z blokiem", lambda d: _sim(d, "sim_pump_p101").update(analytics={"calendar": "shifts"}), "tylko dla liczników energii"),
    ("idle_waste bool", lambda d: _sim(d, "sim_pasteryzator")["analytics"].update(idle_waste_after_min=True), "idle_waste_after_min"),
]


@pytest.mark.parametrize("name, mutate, message", DEVICE_ERRORS, ids=[e[0] for e in DEVICE_ERRORS])
def test_device_block_errors(raws, name, mutate, message):
    devices = copy.deepcopy(raws[0])
    mutate(devices)
    with pytest.raises(ConfigError, match=message.replace("(", r"\(").replace(")", r"\)")):
        load_config_dicts(devices, raws[1])


def _comp(site, key):
    return next(c for c in site["tariff"]["components"] if c["key"] == key)


SITE_ERRORS = [
    ("strefa czasowa", lambda s: s.update(timezone="Europe/Warszawa"), "strefa czasowa"),
    ("godzina niepełna", lambda s: s["tariff"]["zones"]["rules"][0].update(hours=[[8, 11.5]]), r"liczba całkowita"),
    ("godziny nakładają się", lambda s: s["tariff"]["zones"]["rules"][0].update(hours=[[8, 11], [10, 12]]), "nakładają się"),
    ("reguły nakładają się", lambda s: s["tariff"]["zones"]["rules"][1].update(months=[2, 3, 10]), "nakładają się"),
    ("brak stawki strefy", lambda s: _comp(s, "distribution")["rates"][0].pop("offpeak"), "brak pola 'offpeak'"),
    ("zł/MWh zamiast zł/kWh", lambda s: _comp(s, "res")["rates"][0].update(all=7.3 * 1000 / 1000 * 10), "zł/MWh"),
    ("wersje nakładają się", lambda s: _comp(s, "quality")["rates"][1].update(valid_from="2026-01-15"), "nakładają się"),
    ("valid_to przed valid_from", lambda s: _comp(s, "res")["rates"][0].update(valid_to="2025-12-31"), "przed valid_from"),
    ("brak źródła", lambda s: _comp(s, "chp")["rates"][0].update(source=" "), "źródło"),
    ("klucz po polsku", lambda s: _comp(s, "energy").update(key="Energia"), "klucz po angielsku"),
    ("powtórzony klucz", lambda s: _comp(s, "chp").update(key="res"), "bez powtórzeń"),
    ("zły typ dnia", lambda s: _comp(s, "capacity")["schedule"]["rules"][0].update(day_types=["weekday"]), "day_types"),
    ("brak etykiety strefy", lambda s: s["tariff"]["zones"]["labels"].pop("peak"), "etykietę"),
    ("zła data święta", lambda s: s["calendar"]["holidays"].append("2026-02-30"), "nie jest datą"),
    ("święto po holidays_until", lambda s: s["calendar"]["holidays"].append("2028-01-01"), "po holidays_until"),
    ("zmiany nakładają się", lambda s: s["calendar"]["shifts"][1].update(start="13:00"), "nakładają się"),
    ("zła godzina", lambda s: s["calendar"]["breaks"][0].update(start="25:00"), "HH:MM"),
    ("lista zamiast słownika", lambda s: s.update(tariff=[1, 2]), "oczekiwano słownika"),
    ("provisional tekst", lambda s: _comp(s, "chp")["rates"][1].update(provisional="tak"), "true/false"),
]


@pytest.mark.parametrize("name, mutate, message", SITE_ERRORS, ids=[e[0] for e in SITE_ERRORS])
def test_site_errors(raws, name, mutate, message):
    site = copy.deepcopy(raws[1])
    mutate(site)
    with pytest.raises(ConfigError, match=message):
        load_config_dicts(raws[0], site)


def test_cli_check_ok_and_error(tmp_path, capsys):
    assert main(["--check", "--devices", str(DEVICES), "--site", str(SITE), "--today", "2026-11-29"]) == 0
    out = capsys.readouterr().out
    assert "OK: 5 liczników" in out and "UWAGA" not in out
    assert main(["--check", "--devices", str(DEVICES), "--site", str(SITE), "--today", "2026-12-05"]) == 0
    assert "UWAGA: stawki składnika distribution" in capsys.readouterr().out
    bad = tmp_path / "site.yaml"
    bad.write_text(SITE.read_text(encoding="utf-8").replace("Europe/Warsaw", "Mars/Olympus"), encoding="utf-8")
    assert main(["--check", "--devices", str(DEVICES), "--site", str(bad)]) == 2
    assert "BŁĄD configu" in capsys.readouterr().err


def test_cli_runs_as_a_module():
    done = subprocess.run([sys.executable, "-m", "analytics.config", "--check", "--devices", str(DEVICES), "--site", str(SITE),
                           "--today", "2026-11-29"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
