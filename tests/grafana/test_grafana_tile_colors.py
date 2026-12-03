"""E5-k6c: kolory kafelków stat z progów (jak k6b V2) – na wszystkich pulpitach; „Wiek ostatniego odczytu” na danych:
stary odczyt -> kolor ostrzeżenia / alarmu, a nie zielony (review k6b, decyzja architekta)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from grafana_support import dashboards, ds_query, expand_vars

DASHES = dashboards()
METER = "test_meter_k6c"
# Kafelki etapów 2–3 z progami ignorowanymi do k6c (review k6b, reviewer pkt 3); progi i zapytania bez zmian.
FIXED = {("przeglad", "Wiek ostatniego odczytu"): ["green", "orange", "red"],
         ("przeglad", "Pokrycie danych od północy"): ["red", "orange", "green"],
         ("przeglad", "Epizody błędu licznika dziś"): ["green", "orange"],
         ("jakosc", "Poza pasmem U [min]"): ["green", "orange"]}


def stats() -> dict[tuple[str, str], dict]:
    return {(name, p["title"]): p for name, dash in DASHES.items() for p in dash["panels"] if p.get("type") == "stat"}


def threshold_color(panel: dict, value: float | None) -> str:
    """Kolor jak w Grafanie 13 (displayProcessor): najpierw mapowanie z kolorem (null – mapowanie `special` „null”), potem progi
    (tryb absolute): ostatni krok, którego wartość ≤ wartości; NULL bez mapowania = kolor pierwszego kroku (−∞)."""
    defaults = panel["fieldConfig"]["defaults"]
    assert defaults["color"] == {"mode": "thresholds"}, panel["title"]        # inaczej Grafana bierze kolor z palety
    for mapping in defaults.get("mappings") or []:
        if value is None and mapping["type"] == "special" and mapping["options"]["match"] == "null":
            return mapping["options"]["result"]["color"]
    color = None
    for step in defaults["thresholds"]["steps"]:
        if step["value"] is None or (value is not None and value >= step["value"]):
            color = step["color"]
    return color


def test_every_stat_tile_with_several_thresholds_takes_its_colour_from_them():
    """Każdy kafelek z ≥ 2 progami (kolorami) na każdym pulpicie: `color.mode` = thresholds i widoczny kolor (k6c)."""
    checked = []
    for key, panel in stats().items():
        defaults = panel["fieldConfig"]["defaults"]
        steps = (defaults.get("thresholds") or {}).get("steps") or []
        if len(steps) > 1:
            assert defaults["color"] == {"mode": "thresholds"}, key
            assert panel["options"]["colorMode"] in ("value", "background"), key
            checked.append(key)
    assert set(FIXED) <= set(checked), set(FIXED) - set(checked)
    for key, colors in FIXED.items():
        assert [s["color"] for s in stats()[key]["fieldConfig"]["defaults"]["thresholds"]["steps"]] == colors, key


def test_single_threshold_tiles_keep_colours_from_mappings():
    """Kafelki stanu (jeden próg, kolory z mapowań) – k6c zmienia tylko kafelki z kilkoma progami. E5-k7b (review k7b, W1):
    wartość spoza mapowania – stały czerwony kolor pola i zakres „wartość nieznana” za mapowaniem wartości."""
    for title in ("Stan licznika", "Stan PLC"):
        defaults = stats()[("przeglad", title)]["fieldConfig"]["defaults"]
        assert defaults["color"] == {"mode": "fixed", "fixedColor": "red"}, title
        assert defaults["mappings"][0]["type"] == "value" and defaults["mappings"][-1]["type"] == "range", title
        assert defaults["mappings"][-1]["options"]["result"] == {"text": "wartość nieznana", "color": "red",
                                                                 "index": defaults["mappings"][-1]["options"]["result"]["index"]}
        known = defaults["mappings"][0]["options"]
        indexes = [o["index"] for o in known.values()] + [defaults["mappings"][-1]["options"]["result"]["index"]]
        assert len(indexes) == len(set(indexes)), title                     # review k7b, 2. runda C1
        assert known["0"]["color"] == "green" and known["100"]["color"] in ("red", "text"), title
    # znane wartości zachowują kolory z mapowań (stały czerwony działa tylko bez trafienia)
    meter = stats()[("przeglad", "Stan licznika")]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    plc = stats()[("przeglad", "Stan PLC")]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert (meter["100"]["color"], meter["101"]["color"], meter["102"]["color"], meter["103"]["color"]) == \
        ("red", "orange", "green", "red")
    assert (plc["100"]["color"], plc["104"]["color"]) == ("text", "text")


def test_threshold_colour_rules():
    age = stats()[("przeglad", "Wiek ostatniego odczytu")]
    assert [threshold_color(age, v) for v in (0, 9, 10, 59, 60, 3000)] == ["green", "green", "orange", "orange", "red", "red"]
    coverage = stats()[("przeglad", "Pokrycie danych od północy")]
    assert [threshold_color(coverage, v) for v in (0.5, 0.8, 0.94, 0.95, 1.0)] == ["red", "orange", "orange", "green", "green"]


@pytest.fixture
def meter(grafana_data, pg):
    from dbtools import admin_connect

    def write(*ages_s: float) -> None:
        now = datetime.now(timezone.utc)
        with admin_connect(pg, "energy") as conn:
            conn.execute("DELETE FROM measurements WHERE device_id = %s", (METER,))
            for age in ages_s:
                conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                             "VALUES (%s, %s, 'active_power', 100, 'W', 'real')", (now - timedelta(seconds=age), METER))
            conn.commit()

    with admin_connect(pg, "energy") as conn:
        conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                     "(%s, 'Licznik testowy k6c', 'zaklad1', 'linia1', 'energy_meter', 'real', '{\"poll_interval_s\": 1}') "
                     "ON CONFLICT (device_id) DO NOTHING", (METER,))
        conn.commit()
    yield write
    with admin_connect(pg, "energy") as conn:
        conn.execute("DELETE FROM measurements WHERE device_id = %s", (METER,))
        conn.execute("DELETE FROM devices WHERE device_id = %s", (METER,))
        conn.commit()


def age_tile(panel: dict) -> float:
    target = panel["targets"][0]
    now = datetime.now(timezone.utc).timestamp()
    result = ds_query(expand_vars(target["rawSql"], METER), target["format"], now - 900, now, target["refId"])
    assert not result["error"], result["error"]
    return result["frames"][0]["data"]["values"][1][0]


def test_stale_reading_turns_the_age_tile_to_warning_and_alarm_colours(meter):
    """Stary odczyt -> kolor ostrzeżenia (pomarańczowy), bardzo stary -> czerwony; świeży -> zielony. Wiek z zapytania kafelka
    przez API Grafany na danych w bazie testowej, kolor z konfiguracji kafelka (reguła Grafany: tryb thresholds)."""
    panel = stats()[("przeglad", "Wiek ostatniego odczytu")]
    for ages, low, high, color in (((2,), 0, 9, "green"),
                                   ((300, 30), 25, 50, "orange"),         # liczy się najnowszy odczyt
                                   ((120,), 110, 170, "red")):
        meter(*ages)
        age = age_tile(panel)
        assert low <= age <= high, (ages, age)
        assert threshold_color(panel, age) == color, (ages, age)
    # review k6c W1: brak odczytu w oknie zapytania (1 h) -> NULL; bez mapowania Grafana dałaby kolor pierwszego progu (zielony)
    for ages in ((4000,), ()):
        meter(*ages)
        assert age_tile(panel) is None, ages
        assert threshold_color(panel, None) == "red"
    texts = [m["options"]["result"]["text"] for m in panel["fieldConfig"]["defaults"]["mappings"]]
    assert texts == ["brak odczytu od ponad 1 h"]


def test_null_without_mapping_would_be_green():
    """Strażnik reguły z testu wyżej: kafelek bez mapowania null pokazałby brak odczytu na zielono (stan sprzed k6c W1)."""
    panel = json.loads(json.dumps(stats()[("przeglad", "Wiek ostatniego odczytu")]))
    del panel["fieldConfig"]["defaults"]["mappings"]
    assert threshold_color(panel, None) == "green"
