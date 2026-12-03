"""Panele „Flota” i „Pompa” (E3-k6) przez API Grafany na danych z narzędzia historii (K6-D4: `slow`, dane ładowane raz na sesję,
ok. 10 min). Uruchamianie: AIP_SLOW_PANELS=1 sh tests/run-tests.sh tests/grafana  (w k6, k8 i przy zmianach Grafany lub agregatów).
Czasy wszystkich paneli (K6-U1) wypisywane jako [czasy]; próg twardy 3 s."""
from __future__ import annotations

import json
import os
import time
import pytest

from grafana_support import RANGES, dashboards, ds_query, effective_seconds, expand_vars, load_generator, panel_targets

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("AIP_SLOW_PANELS") != "1", reason="panele na danych z historii: AIP_SLOW_PANELS=1"),
]

DASHES = dashboards()
NEW = ("flota", "pompa")
PUMP = "sim_pump_p101"           # identyfikator z config/devices.yaml (dane testowe, nie kod produkcyjny)
SIM_METERS = {"sim_pasteryzator", "sim_chlodnia", "sim_mieszalnik", "sim_pakowaczka"}
ALL_RANGES = {**RANGES, "90d": 90 * 86400}
MAX_QUERY_S = 3.0
# Kafelki „teraz” (ostatnie 10 min): w teście nie ma danych na żywo, tylko historia kończąca się przy ładowaniu.
# „Drgania – minuty pracy” (W2): bez minuty pracy w zakresie 0 wierszy (noValue); historia kończy się przy ładowaniu, więc od
# niedzieli 14:00 do poniedziałku 06:00 (kalendarz S2) ostatnie 24 h to sam postój. Dane z pracą sprawdza test postoju k8.
MAY_BE_EMPTY = {"Temperatura łożyska teraz", "Obroty teraz", "Drgania – minuty pracy"}
# E5-k6: panele oceny stanu czytają wyniki usługi analytics (trend_daily, anomaly_scores) – w historii symulatora ich nie ma;
# dane i wyniki sprawdza test_grafana_alarms.py.
MAY_BE_EMPTY |= {p["title"] for p in DASHES["pompa"]["panels"]
                 if any(t in json.dumps(p.get("targets", [])) for t in ("trend_daily", "anomaly_scores"))}
TIMES: dict[tuple[str, str], float] = {}


@pytest.fixture(scope="session")
def sim_history(grafana_data, pg, role_passwords):
    from sim_history import load_history

    t0 = time.monotonic()
    info = load_history(pg, "energy", role_passwords["app_reader"], role_passwords["app_writer"], meter_hours=2, pump_days=84)
    print(f"\n[historia] {info['stats']['messages']} wiadomości w {time.monotonic() - t0:.0f} s "
          f"({info['stats']['rate']:.0f}/s, porcji {info['stats']['chunks']})")
    yield info
    if TIMES:
        slowest = sorted(TIMES.items(), key=lambda kv: -kv[1])
        print("\n[czasy] najwolniejsze cele (dashboard/panel, s): " +
              "; ".join(f"{name}/{title} {s:.2f}" for (name, title), s in slowest[:12]))
        print(f"[czasy] wszystkie {len(TIMES)} paneli: maks. {slowest[0][1]:.2f} s, > 1 s: "
              f"{[f'{n}/{t}' for (n, t), s in slowest if s > 1.0]}")


def query(name, title, start, end, overrides=None, ref=0):
    panel = next(p for p in DASHES[name]["panels"] if p["title"] == title)
    target = panel["targets"][ref]
    sql = expand_vars(target["rawSql"], "finder_7m24_1", overrides).replace("$pump", PUMP)
    result = ds_query(sql, target["format"], start, end, target["refId"])
    assert not result["error"], f"{name}/{title}: {result['error']}\n{sql}"
    return result


def series(result) -> dict[str, tuple[list, list]]:
    """{nazwa serii: (czasy ms, wartości)} ze wszystkich ramek wyniku (Grafana dzieli serie na ramki; nazwa z displayNameFromDS,
    etykiety `metric` albo nazwy pola)."""
    out = {}
    for f in result["frames"]:
        fields, values = f["schema"]["fields"], f["data"]["values"]
        times = next((values[i] for i, fl in enumerate(fields) if fl.get("type") == "time"), None)
        for i, fl in enumerate(fields):
            if fl.get("type") == "time":
                continue
            name = ((fl.get("config") or {}).get("displayNameFromDS") or (fl.get("labels") or {}).get("metric") or fl["name"])
            out[name] = (times, values[i])
    return out


def describe(result) -> str:
    return str([[(fl["name"], fl.get("type"), fl.get("labels"), (fl.get("config") or {}).get("displayNameFromDS"))
                 for fl in f["schema"]["fields"]] for f in result["frames"]])[:1500]


def columns(result, frame=0):
    f = result["frames"][frame]
    return {field["name"]: values for field, values in zip(f["schema"]["fields"], f["data"]["values"])}


@pytest.mark.parametrize("range_name", list(ALL_RANGES))
@pytest.mark.parametrize("name", NEW)
def test_every_panel_runs_fast_without_error(sim_history, name, range_name):
    end = time.time()
    for panel, target in panel_targets(DASHES[name]):
        start = end - effective_seconds(panel, ALL_RANGES[range_name])
        sql = expand_vars(target["rawSql"], "finder_7m24_1").replace("$pump", PUMP)
        result = ds_query(sql, target["format"], start, end, target["refId"])
        assert not result["error"], f"{name}/{panel['title']} {range_name}: {result['error']}\n{sql}"
        TIMES[(name, panel["title"])] = max(TIMES.get((name, panel["title"]), 0.0), result["elapsed"])
        assert result["elapsed"] < MAX_QUERY_S, f"{name}/{panel['title']} {range_name}: {result['elapsed']:.2f} s"
        if range_name in ("24h", "7d", "30d") and panel["title"] not in MAY_BE_EMPTY:
            assert result["rows"] > 0, f"{name}/{panel['title']} {range_name}: brak danych"


def test_fleet_table_marks_simulated_meters_from_the_source_column(sim_history):
    now = time.time()
    rows = columns(query("flota", "Liczniki floty", now - 3600, now, {"stale_s": str(int(now - sim_history["end"]) + 120)}))
    by_name = dict(zip(rows["Urządzenie"], zip(rows["Źródło"], rows["Stan"], rows["Moc teraz"])))
    sim = {k: v for k, v in by_name.items() if k.endswith("(SYMULACJA)")}
    assert len(sim) == 4 and all(src == "SYMULACJA" and state == "Aktualne" and power is not None for src, state, power in sim.values())
    real = {k: v for k, v in by_name.items() if not k.endswith("(SYMULACJA)")}
    assert real and all(src == "pomiar" for src, _, _ in real.values()) and "SYMULACJA" not in " ".join(real)
    assert rows["Źródło"][: len(real)] == ["pomiar"] * len(real)                       # prawdziwe na górze
    stale = columns(query("flota", "Liczniki floty", now - 3600, now, {"stale_s": "1"}))
    assert all(p is None for p, s in zip(stale["Moc teraz"], stale["Stan"]) if s == "Brak danych")   # brak danych to nie zero


def test_device_variables_label_only_simulated_devices_and_keep_values(sim_history):
    """K6-U2: wartość zmiennej $device to nadal device_id (zapytania paneli etapu 2 bez zmian), zmienia się tylko etykieta."""
    generator = load_generator()
    now = time.time()
    for name, var in (("na-zywo", "device"), ("pompa", "pump")):
        sql = next(v for v in DASHES[name]["templating"]["list"] if v["name"] == var)["query"]
        rows = columns(ds_query(sql, "table", now - 60, now))
        pairs = dict(zip(rows["__value"], rows["__text"]))
        for value, text in pairs.items():
            assert text.endswith(f"({generator.SIM_MARK})") == value.startswith("sim_"), (value, text)
    pairs = dict(zip(*columns(ds_query(next(v for v in DASHES["przeglad"]["templating"]["list"] if v["name"] == "device")["query"],
                                       "table", now - 60, now)).values()))
    assert pairs["finder_7m24_1"] == "Licznik 1" and pairs["finder_7m24_2"] == "Licznik 2"      # Finder bez zmian


@pytest.mark.parametrize("range_name", ["6h", "24h", "7d", "absolute"])
def test_vibration_trend_uses_only_running_minutes_and_rises(sim_history, range_name):
    """K6R-V1, E5-k7a S2: zawsze 90 dni od teraz, oś X z danych (panel „trend”, pole „Data”) – niezależnie od zakresu pulpitu,
    także bezwzględnego (np. sprzed 30 dni, 1 h; dawniej `timeFrom`, który Grafana przy takim zakresie pomija)."""
    now = time.time()
    panel = next(p for p in DASHES["pompa"]["panels"] if p["title"].startswith("Trend drgań z minut"))
    assert panel["type"] == "trend" and "timeFrom" not in panel
    if range_name == "absolute":
        start, end = now - 30 * 86400, now - 30 * 86400 + 3600
    else:
        start, end = now - ALL_RANGES[range_name], now
    found = columns(query("pompa", panel["title"], start, end))
    assert {"Data", "Drgania (średnia doby pracy)", "Minuty pracy"} <= set(found), list(found)
    x = found["Data"]
    assert x == sorted(x) and abs(x[0] / 1000 - (now - 90 * 86400)) < 300 and abs(x[-1] / 1000 - now) < 300   # oś 90 dni
    rows = [(v, m) for v, m in zip(found["Drgania (średnia doby pracy)"], found["Minuty pracy"]) if v is not None]
    vib, minutes = [v for v, _ in rows], [m for _, m in rows]
    assert 65 <= len(vib) <= 74, len(vib)                                                  # 84 doby historii bez 12 niedziel
    assert all(m <= 16 * 60 for m in minutes)                                               # najdłuższa zmiana 06–22
    first, last = sum(vib[:6]) / 6, sum(vib[-6:]) / 6
    assert last > first * 1.3, (first, last)                                                # model: x od 0 do 0,70


def test_minute_vibration_is_empty_when_the_pump_stands(sim_history):
    end = sim_history["end"]
    start = end - 2 * 86400
    vib_result, speed_result = query("pompa", "Drgania – minuty pracy", start, end), query("pompa", "Obroty", start, end)
    vib, speed = series(vib_result), series(speed_result)
    assert len(vib) == 1 and len(speed) == 1, (describe(vib_result), describe(speed_result))
    (vt, vv), (st, sv) = next(iter(vib.values())), next(iter(speed.values()))
    by_time = dict(zip(st, sv))
    pairs = [(v, by_time.get(t)) for t, v in zip(vt, vv)]
    assert any(s == 0 for _, s in pairs) and any(s and s > 0 for _, s in pairs)
    assert all(v is None for v, s in pairs if s == 0), "w postoju drgania muszą być puste, nie zero"
    assert all(v is not None and v > 0 for v, s in pairs if s and s > 2000)


def test_fleet_freshness_axis_is_empty_before_the_first_reading(sim_history):
    """Liczniki sim mają dane tylko z ostatnich 2 h: wcześniej oś jest pusta (NULL, K6R-V2: przed pierwszym odczytem to nie
    awaria), w ostatnich 2 h „Dane” (2)."""
    end = sim_history["end"]
    result = query("flota", "Świeżość danych w czasie", end - 6 * 3600, end)
    sim = {k: v for k, v in series(result).items() if "SYMULACJA" in k}
    assert len(sim) == 4, describe(result)
    for label, (times, values) in sim.items():
        before = [v for t, v in zip(times, values) if t / 1000 < sim_history["anchor"] - 120]
        after = [v for t, v in zip(times, values) if sim_history["anchor"] + 120 <= t / 1000 < end - 120]
        assert before and set(before) == {None}, label
        assert after and set(after) == {2}, label


def test_k8_minute_vibration_returns_no_rows_over_a_standstill(sim_history):
    """W2: zakres samego postoju (najdłuższa seria obrotów = 0 w ostatnich 2 dobach historii) – brak wierszy, więc Grafana pokazuje
    noValue „Brak minut pracy w zakresie” zamiast pustej siatki; poza postojem dane są."""
    end = sim_history["end"]
    speed = series(query("pompa", "Obroty", end - 2 * 86400, end))
    times, values = next(iter(speed.values()))
    best, run = (0, 0), None
    for t, v in zip(times, values):
        if v == 0:
            run = run or t
            if t - run > best[1] - best[0]:
                best = (run, t)
        else:
            run = None
    start_s, end_s = best[0] / 1000 + 300, best[1] / 1000 - 300                       # margines od minut częściowych
    assert end_s - start_s >= 3600, best
    standstill = query("pompa", "Drgania – minuty pracy", start_s, end_s)
    assert all(not v for f in standstill["frames"] for v in f["data"]["values"]), describe(standstill)
    assert series(query("pompa", "Drgania – minuty pracy", end - 2 * 86400, end)), "z minutami pracy dane muszą być"


SIM_METER = "sim_pasteryzator"      # licznik symulatora z config/devices.yaml (dane testowe)


def test_k8_w3_stage2_tiles_for_a_simulated_meter(sim_history):
    """W3: licznik sim w „Przeglądzie” i „Liczniku na żywo”: stan ze świeżości, PLC i epizody „nie dotyczy”, wielkości spoza
    modelu (S, f, THD, kąt, temperatura) jako wartownik „Nie symulowane”, wielkości z modelu – liczby."""
    generator = load_generator()
    end = sim_history["end"]
    start = end - 15 * 60

    def run(name, title, panel_type="stat", overrides=None):
        panel = next(p for p in DASHES[name]["panels"] if p["title"] == title and p["type"] == panel_type)
        target = panel["targets"][0]
        result = ds_query(expand_vars(target["rawSql"], SIM_METER, overrides), target["format"], start, end, target["refId"])
        assert not result["error"], f"{name}/{title}: {result['error']}"
        return [[v for f, v in zip(fr["schema"]["fields"], fr["data"]["values"]) if f.get("type") != "time"] for fr in result["frames"]]

    state = run("przeglad", "Stan licznika", overrides={"stale_s": "100000"})[0][0][0]
    assert state in (generator.SIM_FRESH_CODE, generator.SIM_STALE_CODE), state           # 102, gdy historia młodsza niż 1 h
    assert run("przeglad", "Stan PLC")[0][0] == [generator.SIM_NA_CODE]
    assert run("przeglad", "Epizody błędu licznika dziś")[0][0] == [generator.SIM_NA_COUNT]
    sentinel = float(generator.NOT_SIMULATED)
    for title in ("Moc pozorna S", "Częstotliwość f", "THD napięcia", "THD prądu", "Kąt U–I", "Temperatura licznika"):
        assert run("na-zywo", title) == [[[sentinel]]], title
    for title in ("Napięcie U", "Prąd I", "Moc czynna P", "Moc bierna Q", "Współczynnik mocy PF"):
        values = [v for fr in run("na-zywo", title) for col in fr for v in col]
        assert values and sentinel not in values and all(v is not None for v in values), title
    table = run("na-zywo", "Wartości w oknie", "table")[0]
    rows = list(zip(*table))
    assert len(rows) == 11 and sum(1 for r in rows if r[1:] == (sentinel,) * 4) == 6, rows


def test_e4_analytics_on_the_simulator_history(sim_history, pg, role_passwords):
    """E4-k3 (W3 review k3): usługa analytics na historii symulatora (2 h liczników co 1 s; pompa poza etapem 4) – kontem
    app_analytics, pełna siatka minut, energia = całka z energy_1m, koszt z ceną minuty; przyrost pamięci procesu (RSS)."""
    import resource
    from datetime import datetime, timezone

    from analytics.config import load_config
    from analytics.engine import compute_range
    from analytics.store import Store
    from dbtools import REPO, admin_connect

    cfg = load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    sims = [d for d in cfg.devices if d.startswith("sim_")]
    end = datetime.fromtimestamp(sim_history["end"], timezone.utc).replace(second=0, microsecond=0)
    store = Store({"host": pg["host"], "port": pg["port"], "dbname": "energy", "user": "app_analytics",
                   "password": role_passwords["app_analytics"]})
    rss0 = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.monotonic()
    try:
        stats = compute_range(store, cfg, datetime(2026, 1, 1, tzinfo=timezone.utc), end, sims)
    finally:
        store.close()
    elapsed, rss_kib = time.monotonic() - t0, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - rss0
    print(f"\n[analytics] historia sim: {stats.devices} liczników, {stats.minutes} minut, {stats.days} porcji w {elapsed:.1f} s; "
          f"przyrost maks. RSS procesu {rss_kib / 1024:.1f} MiB")
    assert stats.devices == 4 and not stats.failed
    with admin_connect(pg, "energy") as conn:
        for dev in sims:
            first = conn.execute("SELECT min(bucket) FROM energy_1m WHERE device_id = %s", (dev,)).fetchone()[0]
            minutes = int((end - first).total_seconds() // 60)
            got = conn.execute("SELECT count(*), sum(energy_wh), sum(cost_zl), sum(energy_wh / 1000 * price_zl_kwh), "
                               "count(*) FILTER (WHERE state = 'no_data') FROM energy_state_1m WHERE device_id = %s", (dev,)).fetchone()
            ref = conn.execute("SELECT sum(active_power_sum) / 3600.0 FROM energy_1m WHERE device_id = %s AND bucket < %s",
                               (dev, end)).fetchone()[0]
            assert got[0] == minutes, dev                                              # pełna siatka minut (K0-U1)
            assert got[1] == pytest.approx(ref, rel=1e-9), dev                         # energia = całka obecnych próbek (D1)
            assert got[2] == pytest.approx(got[3], rel=1e-9), dev
            assert got[4] <= 2, dev                                                    # historia ciągła: najwyżej brzegi
        days = conn.execute("SELECT count(*), count(*) FILTER (WHERE cost_zl > 0) FROM energy_daily").fetchone()
        assert days[0] >= 4 and days[1] >= 4
    assert rss_kib < 64 * 1024                                                         # limit kontenera 128 MiB (D13)
