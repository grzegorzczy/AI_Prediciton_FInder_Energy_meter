"""E5-k1: config oceny stanu – blok `condition` przy pompie (D1–D7, K0-U1, K0-U2, P5) i `data_diagnostics` w site.yaml (D10).
Każdy błąd = ConfigError z miejscem; wersja wyników energii (etap 4) nie zmienia się od nowych bloków."""
from __future__ import annotations

import copy
from datetime import date

import pytest
import yaml

from analytics.config import fingerprint, load_config, load_config_dicts, main
from analytics.errors import ConfigError
from dbtools import REPO

DEVICES = REPO / "config" / "devices.yaml"
SITE = REPO / "config" / "site.yaml"
PUMP = "sim_pump_p101"


@pytest.fixture(scope="module")
def raws():
    with open(DEVICES, encoding="utf-8") as a, open(SITE, encoding="utf-8") as b:
        return yaml.safe_load(a), yaml.safe_load(b)


def _pump(devices):
    return next(d for d in devices["simulator"]["devices"] if d["id"] == PUMP)


def test_repo_config_has_the_approved_condition_thresholds():
    """Wartości z e5-decyzje.md (decyzje Grzegorza 1.12) i review k0 (K0-U2, P5)."""
    cfg = load_config(DEVICES, SITE)
    assert list(cfg.condition) == [PUMP]
    c = cfg.condition[PUMP]
    assert c.norm.startswith("ISO 10816-1 (ISO 20816-1), klasa I")
    assert (c.vibration.warn, c.vibration.crit, c.temperature.warn, c.temperature.crit) == (1.8, 4.5, 70, 85)     # D1, D2
    assert (c.evaluation.warmup_skip_min, c.evaluation.median_window_min) == (30, 15)                           # D3, D6
    assert (c.events.close_ratio, c.events.close_after_min) == (0.9, 60)                                        # D7, K0-U1
    t = c.trend
    assert (t.window_days, t.min_days, t.interval, t.bootstrap) == (14, 7, 0.8, 2000)                           # D4
    assert (t.min_interval_ratio, t.min_interval_days) == (0.1, 1)                                              # P5
    assert (t.alarm_lower_days, t.warn_upper_days) == (14, 30)                                                  # D6
    assert (t.close_alarm_lower_days, t.close_warn_upper_days, t.close_after_runs) == (15.5, 33, 2)             # K0-U2
    a = c.anomaly
    assert a.features == ("vibration", "bearing_temperature", "motor_current", "flow", "speed")                # D5
    # E5-k7c cz. 2: wymiana łożyska 23.12.2026 09:45 lokalnie – okno nauki od pierwszej pełnej doby (pierwotnie 5.09–5.10)
    assert (a.train_from, a.train_to, a.quantile, a.min_train_coverage) == (date(2026, 12, 24), date(2027, 1, 23), 0.995, 0.9)
    assert c.trend_from == date(2026, 12, 24)
    assert a.info_after_min == 60
    d = cfg.site.data_diagnostics                                                                                    # D10
    assert (d.plc_offline_after_min, d.meter_error_share_max, d.idle_waste_info_after_min) == (5, 0.01, 30)
    assert len(cfg.condition_version) == 16


# W2 (review k1): wersja configu wyników energii na produkcji 1.12.2026 (`energy_state_1m.config_version`, commit 13cf7bd).
# Zmiana progów stanów albo taryfy zmienia ją świadomie (wtedy recompute i nowa wartość tutaj); bloki etapu 5 – nie.
PRODUCTION_ENERGY_VERSION = "3953965bf19a6a1b"


def test_energy_results_version_equals_production(raws):
    assert load_config_dicts(*copy.deepcopy(raws)).fingerprint == PRODUCTION_ENERGY_VERSION


def test_energy_results_version_does_not_change_with_condition_or_diagnostics(raws):
    """Wersja configu wyników energii (etap 4) bez zmian – inaczej usługa zgłosiłaby „config zmieniony bez recompute”."""
    devices, site = raws
    d0, s0 = copy.deepcopy(devices), copy.deepcopy(site)
    _pump(d0).pop("condition")
    s0.pop("data_diagnostics")
    assert fingerprint(devices, site) == fingerprint(d0, s0)
    cfg = load_config_dicts(devices, site)
    d2 = copy.deepcopy(devices)
    _pump(d2)["condition"]["vibration"]["warn_mm_s"] = 2.0
    s2 = copy.deepcopy(site)
    s2["data_diagnostics"]["plc_offline_after_min"] = 10
    assert load_config_dicts(d2, site).fingerprint == cfg.fingerprint == load_config_dicts(devices, s2).fingerprint
    versions = {cfg.condition_version, load_config_dicts(d2, site).condition_version, load_config_dicts(devices, s2).condition_version}
    assert len(versions) == 3                                                       # wersja oceny stanu zmienia się z progami


def _c(d):
    return _pump(d)["condition"]


@pytest.mark.parametrize("mutate, message", [
    (lambda d, s: _c(d).pop("trend"), "condition: brak pola 'trend'"),
    (lambda d, s: _c(d).update(extra=1), "nieznane klucze"),
    (lambda d, s: _c(d).update(norm=""), "norm"),
    (lambda d, s: _c(d)["vibration"].update(warn_mm_s=4.5), "musi być mniejszy niż próg krytyczny"),
    (lambda d, s: _c(d)["vibration"].update(crit_mm_s="4,5"), "nie jest liczbą"),
    (lambda d, s: _c(d)["temperature"].update(warn_c=-1), "dodatnia"),
    (lambda d, s: _c(d)["evaluation"].update(median_window_min=0), "median_window_min"),
    (lambda d, s: _c(d)["evaluation"].update(warmup_skip_min=15.5), "warmup_skip_min"),
    (lambda d, s: _c(d)["events"].update(close_ratio=1.2), "close_ratio"),
    (lambda d, s: _c(d)["trend"].update(min_days=20), "min_days 20 > window_days 14"),
    (lambda d, s: _c(d)["trend"].update(alarm_lower_days=40), "alarm_lower_days 40 musi być mniejsze niż warn_upper_days"),
    (lambda d, s: _c(d)["trend"].update(close_alarm_lower_days=14), "histereza"),
    (lambda d, s: _c(d)["trend"].update(close_warn_upper_days=30), "histereza"),
    (lambda d, s: _c(d)["trend"].update(interval=1.0), "interval"),
    (lambda d, s: _c(d)["trend"].update(min_interval_ratio=1.5), "min_interval_ratio"),
    (lambda d, s: _c(d)["trend"].update(bootstrap=True), "bootstrap"),
    (lambda d, s: _c(d)["anomaly"].update(features=["vibration", "noise"]), "nieznane albo powtórzone cechy"),
    (lambda d, s: _c(d)["anomaly"].update(features=["vibration", "vibration"]), "nieznane albo powtórzone cechy"),
    (lambda d, s: _c(d)["anomaly"].update(features=[]), "niepusta lista"),
    (lambda d, s: _c(d)["anomaly"].update(train_from="2026-09-01"), "przed pierwszą pełną dobą po montażu łożyska"),
    # montaż 4.09 22:00 UTC (pierwsze łożysko) = 5.09 00:00 lokalnie – doba 4.09 lokalnie jest PRZED montażem (W3)
    (lambda d, s: (_pump(d).update(bearing_installed_at="2026-09-04T22:00:00Z"), _c(d)["anomaly"].update(train_from="2026-09-04")),
     r"2026-09-04 przed pierwszą pełną dobą po montażu łożyska \(2026-09-05\)"),
    (lambda d, s: _pump(d).update(bearing_installed_at="2026-09-04T22:00:00"), "bez strefy czasu"),
    (lambda d, s: _pump(d).pop("bearing_installed_at"), "brak pola 'bearing_installed_at'"),
    (lambda d, s: _c(d)["anomaly"].update(min_train_coverage=0), r"min_train_coverage.*\(0, 1\]"),
    (lambda d, s: _c(d)["anomaly"].update(min_train_coverage=1.1), r"min_train_coverage.*\(0, 1\]"),
    (lambda d, s: _c(d)["anomaly"].update(n_estimators=5), "n_estimators"),
    (lambda d, s: _c(d)["anomaly"].update(random_state=-1), "random_state"),
    (lambda d, s: _c(d)["anomaly"].update(info_after_min=0), "info_after_min"),
    (lambda d, s: _c(d)["anomaly"].update(features=["vibration", 3]), "nieznane albo powtórzone cechy"),
    (lambda d, s: _c(d)["trend"].update(close_after_runs=0), "close_after_runs"),
    (lambda d, s: _c(d)["trend"].update(min_eval_minutes=0), "min_eval_minutes"),
    (lambda d, s: _c(d)["trend"].update(min_interval_days=-1), "min_interval_days"),
    (lambda d, s: d["simulator"]["devices"].append(copy.deepcopy(_pump(d))), "więcej niż raz"),
    (lambda d, s: _c(d)["anomaly"].update(train_from="5.09.2026"), "nie jest datą"),
    (lambda d, s: _c(d)["anomaly"].update(quantile=0.4), "quantile"),
    (lambda d, s: _c(d)["anomaly"].update(train_days=3), "train_days"),
    (lambda d, s: d["devices"][0].update(condition=copy.deepcopy(_c(d))), "ocena stanu tylko dla pump"),
    (lambda d, s: s.pop("data_diagnostics"), "site.yaml: brak pola 'data_diagnostics'"),
    (lambda d, s: s["data_diagnostics"].update(meter_error_share_max=1), "meter_error_share_max"),
    (lambda d, s: s["data_diagnostics"].update(plc_offline_after_min=0), "plc_offline_after_min"),
    (lambda d, s: s["data_diagnostics"].update(typo=1), "nieznane klucze"),
])
def test_condition_and_diagnostics_errors_name_the_place(raws, mutate, message):
    devices, site = copy.deepcopy(raws[0]), copy.deepcopy(raws[1])
    mutate(devices, site)
    with pytest.raises(ConfigError, match=message):
        load_config_dicts(devices, site)


def test_train_window_starts_on_the_local_day_of_the_bearing_installation(raws):
    """W3: 5.09 (pierwsza doba lokalna po montażu 4.09 22:00 UTC) przyjęta; min_train_coverage = 1 dozwolone."""
    devices, site = copy.deepcopy(raws[0]), copy.deepcopy(raws[1])
    _pump(devices)["bearing_installed_at"] = "2026-09-04T22:00:00Z"                  # pierwsze łożysko (config do 23.12)
    _c(devices)["anomaly"].update(train_from="2026-09-05", min_train_coverage=1)
    a = load_config_dicts(devices, site).condition[PUMP].anomaly
    assert (a.train_from, a.min_train_coverage) == (date(2026, 9, 5), 1.0)


def test_simulator_accepts_the_condition_block(raws):
    """Symulator nie używa bloku, ale go dopuszcza (walidacja kluczy urządzeń); model pompy bez zmian."""
    from simulator.config import load_config_dict

    sim = load_config_dict(copy.deepcopy(raws[0]))
    assert any(d.device_id == PUMP for d in sim.devices)


def test_check_prints_the_condition_summary(capsys):
    assert main(["--check", "--devices", str(DEVICES), "--site", str(SITE), "--today", "2026-12-02"]) == 0
    out = capsys.readouterr().out
    assert "ocena stanu (ISO 10816-1" in out and "drgania 1.8 / 4.5 mm/s" in out and "łożysko 70 / 85 °C" in out
    assert "diagnostyka danych: PLC offline > 5 min, błędy licznika > 1.0% doby" in out
    assert "przewidywani" not in out.lower()                                         # zasada 8


# --- wymiana łożyska (D12 [b], E5-k7a) --------------------------------------------------------------------------------------

@pytest.mark.parametrize("installed, trend_from", [
    ("2026-09-04T22:00:00Z", date(2026, 9, 5)),          # północ lokalna (CEST) – doba 5.09 cała po montażu
    ("2026-12-14T21:30:00Z", date(2026, 12, 15)),        # 22:30 lokalnie (CET) – od następnej doby
    ("2026-12-14T23:00:00Z", date(2026, 12, 15)),        # północ lokalna (CET)
])
def test_trend_starts_on_the_first_full_local_day_after_the_bearing_installation(raws, installed, trend_from):
    devices, site = copy.deepcopy(raws[0]), copy.deepcopy(raws[1])
    _pump(devices)["bearing_installed_at"] = installed
    _c(devices)["anomaly"]["train_from"] = trend_from.isoformat()
    assert load_config_dicts(devices, site).condition[PUMP].trend_from == trend_from


def test_bearing_replacement_needs_a_new_training_window(raws):
    """K7-U3: wymiana = nowa `bearing_installed_at` i ręcznie nowe `train_from` (nie wcześniej niż pierwsza pełna doba po montażu);
    stare okno nauki (stare łożysko) i doba montażu w ciągu doby – ConfigError z miejscem."""
    devices, site = copy.deepcopy(raws[0]), copy.deepcopy(raws[1])
    _c(devices)["anomaly"]["train_from"] = "2026-09-05"         # okno nauki pierwszego łożyska (config do 23.12)
    _pump(devices)["bearing_installed_at"] = "2026-12-14T21:30:00Z"
    with pytest.raises(ConfigError, match=r"2026-09-05 przed pierwszą pełną dobą po montażu łożyska \(2026-12-15\)"):
        load_config_dicts(devices, site)
    _c(devices)["anomaly"]["train_from"] = "2026-12-14"         # przegląd k7a W3: doba montażu o 22:30 ma minuty starego łożyska
    with pytest.raises(ConfigError, match=r"2026-12-14 przed pierwszą pełną dobą po montażu łożyska \(2026-12-15\)"):
        load_config_dicts(devices, site)
    _c(devices)["anomaly"]["train_from"] = "2026-12-15"
    c = load_config_dicts(devices, site).condition[PUMP]
    assert (c.anomaly.train_from, c.anomaly.train_to, c.trend_from) == (date(2026, 12, 15), date(2027, 1, 14), date(2026, 12, 15))
