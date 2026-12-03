"""E5-k6: pulpit „Alarmy” i ocena stanu na „Pompie” (D11, zasada 8, review k6 K6-U1…U3) – generator oraz zapytania przez API
Grafany (konto app_reader) na zdarzeniach, trendzie dobowym i wynikach Isolation Forest wpisanych do bazy testowej."""
from __future__ import annotations

import copy
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from grafana_support import api, dashboards, ds_query, load_generator, panel_targets

TZ = ZoneInfo("Europe/Warsaw")
REPO = Path(__file__).resolve().parents[2]
ALARMS = dashboards()["alarmy"]
PUMP_DASH = dashboards()["pompa"]
A = {p["title"]: p for p in ALARMS["panels"]}
P = {p["title"]: p for p in PUMP_DASH["panels"]}
PUMP = "test_pump_k6"
MAX_QUERY_S = 1.0
CONDITION_TABLES = ("events", "trend_daily", "anomaly_scores")


def condition_panels() -> dict[str, dict]:
    return {t: p for t, p in P.items() if any(x in json.dumps(p.get("targets", [])) for x in CONDITION_TABLES)}


def find(prefix: str, panels: dict[str, dict] = P) -> dict:
    return next(p for t, p in panels.items() if t.startswith(prefix))


# --- generator (bez bazy) -----------------------------------------------------------------------------------------------------

def test_alarms_dashboard_reads_only_events_and_shows_90_days():
    assert ALARMS["uid"] == "aip-alarmy" and ALARMS["time"]["from"] == "now-90d" and ALARMS["refresh"] == "1m"   # review k6, pyt. 3
    for panel, target in panel_targets(ALARMS):
        tables = set(re.findall(r"\b(?:FROM|JOIN)\s+(?:LATERAL\s+)?(?!LATERAL\b)(\w+)\b(?!\s*\(|\.)", target["rawSql"]))      # bez funkcji: now(), round(…
        allowed = {"data_windows"} if panel["title"] == "Okna danych w zakresie" else {"events", "devices"}   # K7-U4 (k7a)
        assert tables <= allowed, (panel["title"], tables)
    for title in ("Otwarte zdarzenia – maszyna", "Otwarte zdarzenia – diagnostyka danych"):
        sql = A[title]["targets"][0]["rawSql"]
        assert "e.closed_at IS NULL" in sql and "$__time" not in sql, title            # otwarte – niezależnie od zakresu
    assert "category = 'machine'" in A["Otwarte zdarzenia – maszyna"]["targets"][0]["rawSql"]
    assert "category = 'data'" in A["Otwarte zdarzenia – diagnostyka danych"]["targets"][0]["rawSql"]
    for title in ("Historia przejść", "Zamknięte w zakresie"):
        sql = A[title]["targets"][0]["rawSql"]
        assert ">= $__timeFrom()" in sql and "< $__timeTo()" in sql and "$__timeFilter" not in sql, title    # [od, do)


def test_condition_panels_on_the_pump_read_only_analytics_results():
    panels = condition_panels()
    assert set(panels) == {"Stan oceny", "Szacowana liczba dni do przekroczenia progu 4,5 mm/s",
                           "Trend drgań do progu 4,5 mm/s – prognoza z ostatniej doby",
                           "Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia",
                           "Odchylenie od stanu zdrowego (Isolation Forest)"}
    for title, panel in panels.items():
        for target in panel["targets"]:
            sql = target["rawSql"]
            assert "measurements" not in sql and "pump_1m" not in sql and "'$pump'" in sql, title


def _check_values(migration: str, column: str) -> set[str]:
    m = re.search(rf"\b{column}\s+TEXT\s+NOT NULL CHECK \({column} IN \(([^)]*)\)\)", migration) or \
        re.search(rf"\b{column}\s+TEXT\s+CHECK \({column} IN \(([^)]*)\)\)", migration)
    assert m, column
    return set(re.findall(r"'(\w+)'", m.group(1)))


def test_every_severity_kind_and_reason_has_a_polish_label():
    """Słowniki z CHECK migracji 019 i z kodu usługi – nowy rodzaj bez tłumaczenia = błąd testu (review k6)."""
    generator = load_generator()
    migration = (REPO / "db" / "migrations" / "019_condition.sql").read_text(encoding="utf-8")
    events = migration[migration.index("CREATE TABLE events"):]
    assert _check_values(events, "severity") == set(generator.SEVERITY_PL) == set(generator.SEVERITY_RANK)
    assert _check_values(events, "kind") == set(generator.KIND_PL)
    assert _check_values(migration, "reason") == set(generator.TREND_REASON_PL)
    code = "".join(p.read_text(encoding="utf-8") for p in (REPO / "services" / "analytics" / "src" / "analytics").glob("*.py"))
    reasons = set(re.findall(r'_close\([^)]*"(\w+)"', code)) | set(re.findall(r'\["close_reason"\] = "(\w+)"', code))
    reasons |= {"no_trend", "below_hysteresis"}                                   # _close(..., "no_trend" if … else "below_hysteresis")
    assert reasons <= set(generator.CLOSE_PL), reasons - set(generator.CLOSE_PL)
    assert set(generator.LEVEL_COLORS) == set(generator.SEVERITY_PL.values())


def test_data_events_are_never_red_and_replay_is_visible():
    """K6-U3: kategoria `data` fioletowa (pierwsza reguła koloru), źródło „przebieg wsteczny” w każdej tabeli (k6b V3: krótko)."""
    generator = load_generator()
    rules = [m["options"] for m in generator.level_mappings()]
    assert rules[0]["result"]["color"] == generator.DATA_COLOR != "red" and re.match(rules[0]["pattern"], "Alarm krytyczny (dane)")
    assert re.match(rules[1]["pattern"], "Alarm krytyczny") and rules[1]["result"]["color"] == "red"
    data_tile = A["Diagnostyka danych – otwarte"]["fieldConfig"]["defaults"]["thresholds"]["steps"]
    assert [s["color"] for s in data_tile] == ["green", generator.DATA_COLOR]
    for title in ("Otwarte zdarzenia – maszyna", "Otwarte zdarzenia – diagnostyka danych", "Historia przejść", "Zamknięte w zakresie"):
        sql = A[title]["targets"][0]["rawSql"]
        assert "'przebieg wsteczny'" in sql and "'na żywo'" in sql, title
        assert "' (dane)'" in sql, title
        level = next(o for o in A[title]["fieldConfig"]["overrides"] if "oziom" in o["matcher"]["options"])
        assert {"id": "custom.cellOptions", "value": {"type": "color-background"}} in level["properties"], title


# K6-U2: teksty widoczne (tytuły, opisy, treść paneli tekstowych, mapowania, linki, napisy z zapytań), nie identyfikatory.
FORBIDDEN = re.compile(r"przewid\w*|predykc\w*|predict\w*|failure\w*|awari\w*", re.IGNORECASE)
# Wyjątki: „awaria PLC” / „(awarie, zaniki)” na pulpitach toru danych (etap 2) – mowa o łączu i zasilaniu PLC, nie o maszynie
# i nie o prognozie; sens tych opisów zostaje (review k6, K6-U2).
ALLOWED = {("diagnostyka", "awarii PLC"), ("diagnostyka", "Awaria PLC"), ("diagnostyka", "awarii PLC 1"),
           ("przeglad", "awarie, zaniki"), ("przeglad", "awarii PLC"), ("energia", "wyglądał na awarię"),
           ("przeglad", "wyglądał na awarię")}


def visible_texts(dash: dict) -> list[str]:
    out = [dash["title"], dash["description"], *(link["title"] for link in dash.get("links", []))]

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("title", "description", "content", "text", "noValue", "displayName") and isinstance(value, str):
                    out.append(value)
                elif key == "rawSql":
                    out.extend(re.findall(r"'([^']*)'", value))          # napisy z zapytań (stany, poziomy, komunikaty)
                    out.extend(re.findall(r'"([^"]*)"', value))          # nazwy kolumn i serii (legendy)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    walk(dash["panels"])
    walk(dash["templating"])
    return out


def test_visible_texts_never_speak_of_failure_prediction():
    for name, dash in dashboards().items():
        for text in visible_texts(dash):
            for m in FORBIDDEN.finditer(text):
                context = text[max(0, m.start() - 2): m.end() + 6]
                assert any(n == name and allowed in text[max(0, m.start() - 20): m.end() + 12] for n, allowed in ALLOWED), \
                    f"{name}: „{context}” w „{text[:120]}”"
    for dash in (ALARMS, PUMP_DASH):
        text = " ".join(visible_texts(dash)).lower()
        assert "szacowana liczba dni" in text and "odchylenie od stanu zdrowego" in text


def test_pump_threshold_lines_come_from_the_config(monkeypatch):
    generator = load_generator()
    steps = lambda p: p["fieldConfig"]["defaults"]["thresholds"]["steps"]      # noqa: E731
    for title, warn, crit in (("Drgania – minuty pracy", 1.8, 4.5), ("Temperatura łożyska", 70, 85)):
        panel = P[title]
        assert steps(panel) == [{"color": "green", "value": None}, {"color": "yellow", "value": warn},
                                {"color": "red", "value": crit}], title
        assert panel["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] == {"mode": "dashed"}, title
    assert steps(find("Trend drgań z minut pracy"))[1:] == [{"color": "yellow", "value": 1.8}, {"color": "red", "value": 4.5}]
    assert P["Temperatura łożyska"]["fieldConfig"]["defaults"]["custom"]["axisSoftMax"] >= 85
    devices = copy.deepcopy(generator.DEVICES)
    pump = next(d for d in devices if d.get("condition"))
    pump["condition"]["vibration"].update(warn_mm_s=2.3, crit_mm_s=7.1)
    pump["condition"]["temperature"].update(warn_c=75, crit_c=90)
    monkeypatch.setattr(generator, "DEVICES", devices)
    other = {p["title"]: p for p in generator.pump().json()["panels"]}
    assert steps(other["Drgania – minuty pracy"])[1:] == [{"color": "yellow", "value": 2.3}, {"color": "red", "value": 7.1}]
    assert steps(other["Temperatura łożyska"])[1:] == [{"color": "yellow", "value": 75}, {"color": "red", "value": 90}]
    assert "Szacowana liczba dni do przekroczenia progu 7,1 mm/s" in other


def test_forecast_and_deviation_panels_are_described_honestly():
    forecast = find("Trend drgań do progu")
    assert forecast["type"] == "trend" and forecast["options"]["xField"] == "Data"
    assert "nie z rozrzutu pomiarów" in forecast["description"] and "dolnej i górnej granicy" in forecast["description"]
    assert "otwartej górnej granicy tylko dolna krzywa" in forecast["description"]
    fills = {o["matcher"]["options"]: o for o in forecast["fieldConfig"]["overrides"]}
    assert {"id": "custom.fillBelowTo", "value": "Pas 80 % – górna granica dni"} in fills["Pas 80 % – dolna granica dni"]["properties"]
    assert {"id": "unit", "value": "time: DD.MM"} in fills["Data"]["properties"]
    deviation = P["Odchylenie od stanu zdrowego (Isolation Forest)"]
    assert "avg(threshold - score)" in deviation["targets"][0]["rawSql"]                  # review k6, pyt. 1
    assert "0 = próg" in deviation["description"] and "nie wyprzedza" in deviation["description"]
    assert deviation["fieldConfig"]["defaults"]["thresholds"]["steps"][1] == {"color": "red", "value": 0}
    days = find("Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia")
    assert [s["value"] for s in days["fieldConfig"]["defaults"]["thresholds"]["steps"]] == [None, 14, 30]
    assert "Infinity" in days["targets"][0]["rawSql"]                                     # górna otwarta – bez nieskończoności


def field_config(panel: dict, name: str) -> dict:
    """Konfiguracja pola tak, jak ją złoży Grafana: `defaults` + nadpisania pasujące do nazwy (byName, byRegexp)."""
    cfg = copy.deepcopy(panel["fieldConfig"]["defaults"])
    for o in panel["fieldConfig"]["overrides"]:
        m = o["matcher"]
        if (m["id"] == "byName" and m["options"] == name) or (m["id"] == "byRegexp" and re.fullmatch(m["options"], name)):
            for prop in o["properties"]:
                key = prop["id"]
                if key.startswith("custom."):
                    cfg.setdefault("custom", {})[key[len("custom."):]] = prop["value"]
                else:
                    cfg[key] = prop["value"]
    return cfg


def test_forecast_x_axis_has_no_value_axis_limits():
    """k6b V1: w panelu „trend” oś X (pole „Data”, ms) bierze min/max i axisSoftMin/Max pola X – miękkie minimum 0 z osi wartości
    dawało oś od 1.01.1970 i wykres ściśnięty w kreskę. Granice osi Y tylko na seriach wartości."""
    trends = [p for p in P.values() if p["type"] == "trend"]
    assert {p["title"] for p in trends} == {"Trend drgań do progu 4,5 mm/s – prognoza z ostatniej doby",
                                            "Trend drgań z minut pracy (ostatnie 90 dni)",
                                            "Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia"}     # k7a S2, S4
    for panel in trends:
        x = field_config(panel, "Data")
        assert panel["options"]["xField"] == "Data" and x["unit"] == "time: DD.MM", panel["title"]
        assert not {"min", "max"} & set(x), (panel["title"], x)
        assert not {"axisSoftMin", "axisSoftMax", "axisCenteredZero", "scaleDistribution", "axisPlacement"} & set(x.get("custom", {})), \
            (panel["title"], x["custom"])
        assert "timeFrom" not in panel and all(t["format"] == "table" for t in panel["targets"]), panel["title"]
    forecast = find("Trend drgań do progu")
    generator = load_generator()
    crit = generator.pump_condition(generator.DEVICES)["vib_crit"]
    series = [n for n in re.findall(r'AS "([^"]+)"', forecast["targets"][0]["rawSql"]) if n != "Data"]
    assert len(series) == 5
    for name in series:                                          # każda seria (także nowa) na tej samej osi Y z progiem
        y = field_config(forecast, name)
        assert (y["unit"], y["custom"]["axisSoftMin"], y["custom"]["axisSoftMax"]) == (
            "suffix: mm/s", 0, generator.nice_ceil(crit * 1.1)), name
        assert y["custom"]["axisSoftMax"] >= crit, name
    # k7a S2/S4 (przegląd k7a, drobne 4): granice osi Y przeniesione z `defaults` na każdą serię wartości – nic nie ginie po cichu
    vib = field_config(find("Trend drgań z minut pracy"), "Drgania (średnia doby pracy)")
    assert (vib["min"], vib["custom"]["axisSoftMax"]) == (0, generator.nice_ceil(crit * 1.1))
    days = find("Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia")
    for name in ("Szacowana liczba dni", "Dolna granica", "Górna granica"):
        y = field_config(days, name)
        assert (y["min"], y["max"]) == (0, 60), (name, y)


def test_alarm_tiles_take_their_colour_from_the_count():
    """k6b V2: kolor z progów (0 – zielony, ≥ 1 – kolor poziomu; dane – fioletowy), nie z palety (wszystkie były zielone)."""
    generator = load_generator()
    expected = {f"{level} – otwarte": color for level, color in generator.LEVEL_COLORS.items()}
    expected["Diagnostyka danych – otwarte"] = generator.DATA_COLOR
    for title, color in expected.items():
        defaults = A[title]["fieldConfig"]["defaults"]
        assert defaults["color"] == {"mode": "thresholds"}, title
        assert defaults["thresholds"]["steps"] == [{"color": "green", "value": None}, {"color": color, "value": 1}], title
        assert A[title]["options"]["colorMode"] == "background", title
    assert expected["Alarm krytyczny – otwarte"] == "red" and expected["Diagnostyka danych – otwarte"] != "red"


def test_alarm_table_columns_are_wide_enough():
    """k6b V3: kolumny, w których teksty się ucinały – szersze; źródło krótkie („przebieg wsteczny”)."""
    generator = load_generator()
    minimum = {"Rodzaj": 270, "Próg": 190, "Źródło": 150, "Najgorsza wartość": 160, "Wartość": 160}
    for title in ("Otwarte zdarzenia – maszyna", "Otwarte zdarzenia – diagnostyka danych", "Historia przejść", "Zamknięte w zakresie"):
        panel = A[title]
        columns = set(re.findall(r'AS "([^"]+)"', panel["targets"][0]["rawSql"]))
        for name, width in minimum.items():
            if name in columns:
                assert field_config(panel, name)["custom"]["width"] >= width, (title, name)
    assert max(len(t) for t in re.findall(r"'([^']*)'", generator.SOURCE_SQL) if t != "replay") <= 20
    px = lambda text: len(text) * 7.5 + 16                                       # noqa: E731  ok. 7,5 px na znak + margines
    assert px(max(generator.KIND_PL.values(), key=len)) <= minimum["Rodzaj"]
    assert px("dolna granica ≤ 14 dni") <= minimum["Próg"] and px("-0,012 (odchylenie)") <= minimum["Wartość"]
    history = A["Historia przejść"]
    assert "width" not in field_config(history, "Zmiana").get("custom", {})        # bierze resztę wiersza


def test_deviation_line_breaks_at_stops():
    """k6b V4: puste kroki (postój – brak minut do oceny) jako NULL, przerwa w linii jak w innych panelach pompy."""
    deviation = P["Odchylenie od stanu zdrowego (Isolation Forest)"]
    assert "$__timeGroupAlias(bucket, $__interval, NULL)" in deviation["targets"][0]["rawSql"]
    assert deviation["fieldConfig"]["defaults"]["custom"]["spanNulls"] == 150000


# --- dane oceny stanu w bazie Grafany -------------------------------------------------------------------------------------------

THRESHOLD = -0.6


def local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=TZ)


@pytest.fixture(scope="module")
def condition_data(grafana_data, pg):
    from dbtools import admin_connect

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    today = now.astimezone(TZ).date()
    last = today - timedelta(days=1)

    def ev(dev, cat, kind, sev, opened, closed, worst, thr, unit, trans, source="live", details=None):
        return {"dev": dev, "cat": cat, "kind": kind, "sev": sev, "opened": opened, "closed": closed, "worst": worst,
                "thr": thr, "unit": unit, "source": source,
                "details": json.dumps({"transitions": [{"at": a.isoformat(), "severity": s, "value": v} for a, s, v in trans],
                                       **(details or {})})}
    events = [
        ev(PUMP, "machine", "vibration", "critical", now - timedelta(days=10), None, 4.8, 4.5, "mm/s",
           [(now - timedelta(days=10), "warning", 1.8), (now - timedelta(days=2), "critical", 4.5)]),
        # trend: przejście w chwili końca doby lokalnej obliczenia (usługa: d1), doba otwarcia = opened_day (S1, k7a)
        ev(PUMP, "machine", "trend", "alarm", now - timedelta(days=20), None, 9.4, 14, "d",
           [(local_midnight(today - timedelta(days=20)), "warning", 27.0), (local_midnight(today - timedelta(days=4)), "alarm", 13.5)],
           "replay",
           {"opened_day": (today - timedelta(days=21)).isoformat()}),
        ev(PUMP, "machine", "anomaly", "info", now - timedelta(days=30), now - timedelta(days=3), -0.70, -0.636, None,
           [(now - timedelta(days=30), "info", -0.65)], details={"close_reason": "back_within_threshold"}),
        ev("plc-01", "data", "plc_offline", "warning", now - timedelta(days=100), now - timedelta(days=100) + timedelta(minutes=20),
           20, 5, "min", [(now - timedelta(days=100), "warning", 6)], "replay", {"close_reason": "data_back"}),
        ev("finder_7m24_1", "data", "meter_errors", "warning", now - timedelta(days=120), None, 0.014, 0.01, "share",
           [(now - timedelta(days=120), "warning", 0.014)]),                         # jak usługa: ułamek doby, unit „share”
        ev(PUMP, "data", "model_unavailable", "info", now - timedelta(days=50), now - timedelta(days=45), None, None, None, [],
           details={"close_reason": "model_trained"}),                               # otwarcie bez przejść (condition_service)
    ]
    trend = []
    for k in range(15, 0, -1):                                    # 15 dób do wczoraj; doba sprzed 8 dni bez pracy (niedziela)
        day = today - timedelta(days=k)
        x = (day - last).days
        fitted = 3.0 * math.exp(0.02 * x)
        d = math.log(4.5 / fitted) / 0.02
        trend.append({"day": day, "median": None if k == 8 else round(fitted * (1.01 if k % 2 else 0.99), 3),
                      "minutes": 0 if k == 8 else 930, "fitted": fitted, "d": d, "lo": d * 0.9, "up": d * 1.1})
    scores = []
    for k in (2, 1, 0):
        day = today - timedelta(days=k)
        for m in range(120):                                       # 08:00–10:00 lokalnie, co minutę
            bucket = local_midnight(day) + timedelta(hours=8, minutes=m)
            if bucket >= now:
                continue
            score = THRESHOLD + (0.05 if (m + k) % 3 else -0.02)  # co trzecia minuta poza progiem
            scores.append((bucket, score))
    with admin_connect(pg, "energy") as conn:
        conn.execute("DELETE FROM events WHERE config_version = 'test-k6'")
        conn.execute("DELETE FROM anomaly_scores WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM anomaly_models WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM trend_daily WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM devices WHERE device_id = %s", (PUMP,))
        conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                     "(%s, 'Pompa testowa', 'zaklad1', 'linia2', 'pump', 'sim', '{}')", (PUMP,))
        for e in events:
            conn.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, closed_at, value_worst, "
                         "threshold, unit, message, details, source, config_version) VALUES (%(dev)s, %(cat)s, %(kind)s, %(sev)s, "
                         "%(opened)s, coalesce(%(closed)s, %(opened)s), %(closed)s, %(worst)s, %(thr)s, %(unit)s, 'test', "
                         "%(details)s::jsonb, %(source)s, 'test-k6')", e)
        for t in trend:
            conn.execute("INSERT INTO trend_daily (local_day, device_id, metric, target, day_median, eval_minutes, window_from, "
                         "window_days, slope_per_day, r2, fitted, days_to_target, days_lower, days_upper, status, source, "
                         "config_version) VALUES (%(day)s, %(dev)s, 'vibration', 4.5, %(median)s, %(minutes)s, %(wf)s, 14, 0.02, "
                         "0.99, %(fitted)s, %(d)s, %(lo)s, %(up)s, 'ok', 'live', 'test-k6')",
                         {**t, "dev": PUMP, "wf": today - timedelta(days=15)})
        conn.execute("INSERT INTO anomaly_models (model_version, device_id, train_from, train_to, train_minutes, expected_minutes, "
                     "features, quantile, threshold, n_estimators, random_state, sklearn_version, config_version) VALUES "
                     "('test-k6', %s, '2026-09-05', '2026-10-05', 100, 100, '{vibration}', 0.995, %s, 100, 0, '1.5.2', 'test-k6')",
                     (PUMP, THRESHOLD))
        for bucket, score in scores:
            conn.execute("INSERT INTO anomaly_scores (bucket, device_id, model_version, score, threshold, is_outside, features) "
                         "VALUES (%s, %s, 'test-k6', %s, %s, %s, '{}')", (bucket, PUMP, score, THRESHOLD, score < THRESHOLD))
        conn.commit()
    yield {"now": now, "today": today, "last": last, "trend": trend, "scores": scores, "pg": pg}
    with admin_connect(pg, "energy") as conn:
        conn.execute("DELETE FROM events WHERE config_version = 'test-k6'")
        conn.execute("DELETE FROM anomaly_scores WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM anomaly_models WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM trend_daily WHERE device_id = %s", (PUMP,))
        conn.execute("DELETE FROM devices WHERE device_id = %s", (PUMP,))
        conn.commit()


def set_last_trend(data, **values):
    from dbtools import admin_connect

    cols = ", ".join(f"{k} = %({k})s" for k in values)
    with admin_connect(data["pg"], "energy") as conn:
        conn.execute(f"UPDATE trend_daily SET {cols} WHERE device_id = %(dev)s AND local_day = %(day)s",
                     {**values, "dev": PUMP, "day": data["last"]})
        conn.commit()


def run(panel: dict, start: datetime, end: datetime, ref: int = 0) -> dict:
    target = panel["targets"][ref]
    result = ds_query(target["rawSql"].replace("$pump", PUMP), target["format"], start.timestamp(), end.timestamp(), target["refId"])
    assert not result["error"], f"{panel['title']}: {result['error']}"
    return result


def table_rows(result) -> list[dict]:
    frame = result["frames"][0]
    names = [f["name"] for f in frame["schema"]["fields"]]
    return [dict(zip(names, row)) for row in zip(*frame["data"]["values"])] if frame["data"]["values"] else []


def status(result) -> str:
    return table_rows(result)[0]["Status"]


def test_trend_panel_type_is_available_in_grafana(grafana_data):
    status_code, plugin = api("GET", "/api/plugins/trend/settings")
    assert status_code == 200 and plugin["type"] == "panel", plugin


def test_tiles_count_open_machine_events_by_level_and_data_separately(condition_data):
    now = condition_data["now"]
    expected = {"Alarm krytyczny – otwarte": 1, "Alarm – otwarte": 1, "Ostrzeżenie – otwarte": 0, "Informacja – otwarte": 0,
                "Diagnostyka danych – otwarte": 1}
    for title, count in expected.items():
        assert table_rows(run(A[title], now - timedelta(days=1), now))[0]["Otwarte"] == count, title


def test_open_tables_list_machine_and_data_events_independent_of_the_range(condition_data):
    now = condition_data["now"]
    machine = table_rows(run(A["Otwarte zdarzenia – maszyna"], now - timedelta(hours=1), now))
    assert [(r["Poziom"], r["Rodzaj"], r["Źródło"]) for r in machine] == [
        ("Alarm krytyczny", "Drgania łożyska", "na żywo"),
        ("Alarm", "Trend drgań do progu", "przebieg wsteczny")]
    assert machine[0]["Urządzenie"] == "Pompa testowa (SYMULACJA)"
    assert machine[0]["Najgorsza wartość"] == "4,8 mm/s" and machine[0]["Próg"] == "4,5 mm/s"
    assert machine[1]["Najgorsza wartość"] == "9,4 dni" and machine[1]["Czas trwania"].startswith("20 d ")
    assert machine[1]["Próg"] == "dolna granica ≤ 14 dni"                          # review k6, pkt 6
    data = table_rows(run(A["Otwarte zdarzenia – diagnostyka danych"], now - timedelta(hours=1), now))
    assert [(r["Poziom"], r["Rodzaj"], r["Najgorsza wartość"], r["Próg"]) for r in data] == [
        ("Ostrzeżenie (dane)", "Błędy licznika", "1,4 %", "1 %")]                     # ułamek doby jako procent (review k6, pkt 2)


def test_history_shows_openings_escalations_and_closures_in_the_range(condition_data):
    now = condition_data["now"]
    rows = table_rows(run(A["Historia przejść"], now - timedelta(days=90), now))
    changes = [(r["Rodzaj"], r["Zmiana"], r["Poziom"]) for r in rows]
    assert changes == [
        ("Drgania łożyska", "wzrost poziomu", "Alarm krytyczny"),
        ("Odchylenie od stanu zdrowego (IF)", "zamknięcie: wynik IF wrócił w próg", "Informacja"),
        ("Trend drgań do progu", "wzrost poziomu", "Alarm"),
        ("Drgania łożyska", "otwarcie", "Ostrzeżenie"),
        ("Trend drgań do progu", "otwarcie", "Ostrzeżenie"),
        ("Odchylenie od stanu zdrowego (IF)", "otwarcie", "Informacja"),
        ("Model IF niedostępny", "zamknięcie: model nauczony", "Informacja (dane)"),
        ("Model IF niedostępny", "otwarcie", "Informacja (dane)")]                # zdarzenia sprzed 90 dni – poza zakresem
    anomaly = next(r for r in rows if r["Zmiana"] == "otwarcie" and r["Rodzaj"].startswith("Odchylenie"))
    assert anomaly["Wartość"] == "0,014 (odchylenie)"                             # próg − wynik: −0,636 − (−0,65)
    short = table_rows(run(A["Historia przejść"], now - timedelta(days=4), now))
    assert [r["Zmiana"] for r in short] == ["wzrost poziomu", "zamknięcie: wynik IF wrócił w próg"]


def test_every_data_window_kind_has_a_polish_name():
    """K7-U4 (k7a): rodzaje okien z migracji (i sim_reset – wymiana łożyska, D12 [b]) mają nazwę po polsku w tabeli „Alarmów”."""
    generator = load_generator()
    kinds = {"sim_reset"}
    for path in (generator.ROOT.parent / "db/migrations").glob("*.sql"):
        for insert in re.findall(r"INSERT INTO data_windows[^;]*;", path.read_text(encoding="utf-8"), re.S):
            kinds |= set(re.findall(r"\+00',\s*'([a-z0-9_]+)'", insert))
    assert len(kinds) >= 10 and kinds <= set(generator.WINDOW_KIND_PL), kinds - set(generator.WINDOW_KIND_PL)
    assert generator.WINDOW_KIND_PL["sim_reset"] == "wymiana łożyska (symulacja)"


def test_data_windows_table_shows_a_bearing_replacement_in_the_range(condition_data):
    """K7-U4: okno wymiany łożyska (luka restartu wykluczona z oceny) widoczne na „Alarmach”; okno sprzed zakresu – nie."""
    from dbtools import admin_connect

    now, pg = condition_data["now"], condition_data["pg"]
    with admin_connect(pg, "energy") as conn:
        conn.execute("INSERT INTO data_windows (start_time, end_time, kind, description, exclude_from_analytics) VALUES "
                     "(%s, %s, 'sim_reset', 'test-k7a: wymiana łożyska (symulacja)', TRUE), "
                     "(%s, %s, 'deploy', 'test-k7a: dawne wdrożenie', FALSE)",
                     (now - timedelta(days=1), now - timedelta(days=1) + timedelta(minutes=1),
                      now - timedelta(days=40), now - timedelta(days=40) + timedelta(minutes=5)))
        conn.commit()
    try:
        rows = [r for r in table_rows(run(A["Okna danych w zakresie"], now - timedelta(days=7), now)) if r["Opis"].startswith("test-k7a")]
        assert [(r["Rodzaj"], r["Wyłączone z oceny"]) for r in rows] == [("wymiana łożyska (symulacja)", "tak")]
    finally:
        with admin_connect(pg, "energy") as conn:
            conn.execute("DELETE FROM data_windows WHERE description LIKE 'test-k7a:%'")
            conn.commit()


def test_closed_table_shows_events_closed_in_the_range_with_duration_and_reason(condition_data):
    now = condition_data["now"]
    rows = table_rows(run(A["Zamknięte w zakresie"], now - timedelta(days=90), now))
    assert [r["Powód zamknięcia"] for r in rows] == ["wynik IF wrócił w próg", "model nauczony"]
    assert rows[0]["Czas trwania"] == "27 d 0 h 00 min" and rows[0]["Najgorsza wartość"] == "0,064 (odchylenie)"
    older = table_rows(run(A["Zamknięte w zakresie"], now - timedelta(days=101), now - timedelta(days=99)))
    assert [(r["Najwyższy poziom"], r["Powód zamknięcia"]) for r in older] == [("Ostrzeżenie (dane)", "dane wróciły")]


def test_pump_state_tile_shows_the_highest_open_level(condition_data):
    """S1 (k7a): data OBECNEGO poziomu z ostatniego przejścia, w nawiasie początek zdarzenia; jedno przejście – jak dawniej."""
    from dbtools import admin_connect

    now, today, pg = condition_data["now"], condition_data["today"], condition_data["pg"]
    minute = lambda t: t.astimezone(TZ).strftime("%d.%m.%Y %H:%M")              # noqa: E731
    day = lambda d: d.strftime("%d.%m.%Y")                                       # noqa: E731
    text = status(run(P["Stan oceny"], now - timedelta(days=1), now))
    assert text == (f"Alarm krytyczny: Drgania łożyska od {minute(now - timedelta(days=2))} (zdarzenie od "
                    f"{minute(now - timedelta(days=10))}); otwartych zdarzeń: 2")

    def sql(statement: str) -> None:
        with admin_connect(pg, "energy") as conn:
            conn.execute(statement + " AND config_version = 'test-k6'")
            conn.commit()

    alarm_at = local_midnight(today - timedelta(days=4)).isoformat()
    try:
        sql(f"UPDATE events SET closed_at = '{now.isoformat()}' WHERE kind = 'vibration'")
        # rodzaj dobowy: doba przejścia = data lokalna (koniec doby − 1 s); pierwsze przejście daje opened_day
        assert status(run(P["Stan oceny"], now - timedelta(days=1), now)) == (
            f"Alarm: Trend drgań do progu od doby {day(today - timedelta(days=5))} (zdarzenie od doby {day(today - timedelta(days=21))})")
        sql("UPDATE events SET details = jsonb_set(details, '{transitions}', (details -> 'transitions') - 1) WHERE kind = 'trend'")
        assert status(run(P["Stan oceny"], now - timedelta(days=1), now)) == (
            f"Alarm: Trend drgań do progu (od doby {day(today - timedelta(days=21))})")    # jedno przejście – bez zmian
    finally:
        sql("UPDATE events SET closed_at = NULL WHERE kind = 'vibration'")
        sql("UPDATE events SET details = jsonb_set(details, '{transitions}', details -> 'transitions' || jsonb_build_array("
            f"jsonb_build_object('at', '{alarm_at}', 'severity', 'alarm', 'value', 13.5))) "
            "WHERE kind = 'trend' AND jsonb_array_length(details -> 'transitions') = 1")


def test_level_day_rule_matches_the_service():
    """S1: chwila zdarzenia dobowego = koniec doby lokalnej obliczenia (usługa: d1 w _trend), więc doba = data lokalna (chwila − 1 s);
    dla pierwszego przejścia to opened_day (przypadek w teście kafelka wyżej)."""
    generator = load_generator()
    sql = generator.level_since_sql()
    assert "- interval '1 second')::date" in sql and "-> -1" in sql
    text = (generator.ROOT.parent / "services/analytics/src/analytics/condition_service.py").read_text(encoding="utf-8")
    assert "track_trend(t, [(result, d1)]" in text


def test_days_tile_covers_ok_open_upper_bound_no_trend_and_target_reached(condition_data):
    """K6-U1: po przekroczeniu progu – tekst o przekroczeniu i odnośnik do Alarmu krytycznego, nie „brak trendu”."""
    now, last = condition_data["now"], condition_data["last"]
    tile = P["Szacowana liczba dni do przekroczenia progu 4,5 mm/s"]
    day = last.strftime("%d.%m.%Y")
    # umowa dat (review k6, pkt 4): x = 0 w środku doby obliczenia (12:00)
    at = lambda days: (datetime(last.year, last.month, last.day, 12) + timedelta(days=days)).strftime("%d.%m")   # noqa: E731
    try:
        set_last_trend(condition_data, days_to_target=12.9, days_lower=11.6, days_upper=14.1, interval_floor_applied=True,
                       interval_clamped=True)
        assert status(run(tile, now - timedelta(days=1), now)) == (
            f"Alarm (poziom doby): 12,9 dni (od 11,6 do 14,1) – ok. {at(12.9)} ({at(11.6)}–{at(14.1)}); przedział poszerzony do minimum; "
            f"przedział domknięty do wyniku; stan na {day}")
        set_last_trend(condition_data, days_to_target=25.0, days_lower=20.0, days_upper=math.inf, interval_floor_applied=False,
                       interval_clamped=False)
        assert status(run(tile, now - timedelta(days=1), now)) == (
            f"Poniżej progów (poziom doby): 25 dni (co najmniej 20, przedział otwarty z góry) – ok. {at(25)} "
            f"(najwcześniej {at(20)}); stan na {day}")
        set_last_trend(condition_data, days_to_target=20.0, days_lower=17.0, days_upper=25.0)
        assert status(run(tile, now - timedelta(days=1), now)).startswith("Ostrzeżenie (poziom doby): 20 dni (od 17 do 25)")
        set_last_trend(condition_data, status="no_trend", reason="slope", days_to_target=None, days_lower=None, days_upper=None)
        assert status(run(tile, now - timedelta(days=1), now)) == f"Brak trendu (drgania nie rosną), doba {day}"
        set_last_trend(condition_data, status="target_reached", reason=None, day_median=4.62)
        text = status(run(tile, now - timedelta(days=1), now))
        assert text.startswith(f"Próg 4,5 mm/s przekroczony (mediana doby {day})") and "Alarm krytyczny" in text
    finally:
        t = condition_data["trend"][-1]
        set_last_trend(condition_data, status="ok", reason=None, day_median=t["median"], days_to_target=t["d"],
                       days_lower=t["lo"], days_upper=t["up"], interval_floor_applied=False, interval_clamped=False)


def forecast_series(result) -> dict[str, list]:
    frame = result["frames"][0]
    return {f["name"]: v for f, v in zip(frame["schema"]["fields"], frame["data"]["values"])}


def ms(last: date, days: float) -> float:
    return (local_midnight(last) + timedelta(hours=12) + timedelta(days=days)).timestamp() * 1000


def test_forecast_curves_reach_the_threshold_on_the_interval_days(condition_data):
    now, last, t = condition_data["now"], condition_data["last"], condition_data["trend"][-1]
    s = forecast_series(run(find("Trend drgań do progu"), now - timedelta(days=7), now))
    x = s["Data"]
    assert x == sorted(x)
    medians = [v for v in s["Mediana doby (praca)"] if v is not None]
    assert len(medians) == 14                                          # 15 dób okna (od window_from), 1 bez pracy
    for name, days in (("Dopasowanie i prognoza", t["d"]), ("Pas 80 % – dolna granica dni", t["lo"]),
                       ("Pas 80 % – górna granica dni", t["up"])):
        points = [(xi, v) for xi, v in zip(x, s[name]) if v is not None]
        assert abs(points[-1][1] - 4.5) < 1e-9 and abs(points[-1][0] - ms(last, days)) < 3600_000, name
    band = [xi for xi, v in zip(x, s["Przedział daty przekroczenia (80 %)"]) if v is not None]
    assert abs(band[0] - ms(last, t["lo"])) < 3600_000 and abs(band[-1] - ms(last, t["up"])) < 3600_000
    fit = [(xi, v) for xi, v in zip(x, s["Dopasowanie i prognoza"]) if v is not None]
    assert abs(fit[0][1] - t["fitted"] * math.exp(0.02 * -14)) < 1e-6           # dopasowanie od początku okna
    try:
        set_last_trend(condition_data, days_upper=math.inf)
        s = forecast_series(run(find("Trend drgań do progu"), now - timedelta(days=7), now))
        assert all(v is None for v in s["Pas 80 % – górna granica dni"]) and all(math.isfinite(v) for v in s["Data"])
        set_last_trend(condition_data, status="target_reached", days_to_target=None, days_lower=None, days_upper=None)
        s = forecast_series(run(find("Trend drgań do progu"), now - timedelta(days=7), now))
        assert all(v is None for v in s["Dopasowanie i prognoza"]) and len([v for v in s["Mediana doby (praca)"] if v]) == 14
    finally:
        set_last_trend(condition_data, status="ok", days_to_target=t["d"], days_lower=t["lo"], days_upper=t["up"])


def test_forecast_series_stay_between_the_window_start_and_the_upper_bound(condition_data):
    """k6b V1 (przegląd wizualny): czas każdej serii panelu w [ostatnia doba − 15 dni, górna granica + 1 dzień] – bez punktów
    z dawnych dat (np. 0 ms) i bez prognozy poza dniem górnej granicy; przy otwartej górnej granicy – do szacowanej liczby dni."""
    now, last, t = condition_data["now"], condition_data["last"], condition_data["trend"][-1]
    lo_ms = local_midnight(last - timedelta(days=15)).timestamp() * 1000
    try:
        for upper, end_days in ((t["up"], t["up"]), (math.inf, t["d"])):
            set_last_trend(condition_data, days_upper=upper)
            s = forecast_series(run(find("Trend drgań do progu"), now - timedelta(days=7), now))
            hi_ms = ms(last, end_days + 1)
            assert lo_ms <= min(s["Data"]) and max(s["Data"]) <= hi_ms, (upper, min(s["Data"]), max(s["Data"]))
            for name, values in s.items():
                if name == "Data":
                    continue
                xs = [xi for xi, v in zip(s["Data"], values) if v is not None]
                if name == "Pas 80 % – górna granica dni" and upper == math.inf:
                    assert not xs                                                 # otwarta górna granica – bez krzywej
                    continue
                assert xs and lo_ms <= min(xs) and max(xs) <= hi_ms, (upper, name)
    finally:
        set_last_trend(condition_data, days_upper=t["up"])


def test_days_history_has_a_band_and_drops_an_open_upper_bound(condition_data):
    now = condition_data["now"]
    panel = find("Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia")
    try:
        set_last_trend(condition_data, days_upper=math.inf)
        s = forecast_series(run(panel, now - timedelta(days=90), now))
        rows = [(d, lo, up) for d, lo, up in zip(s["Szacowana liczba dni"], s["Dolna granica"], s["Górna granica"]) if d is not None]
        assert len(rows) == 15 and rows[-1][2] is None and rows[-1][1] is not None        # bez 2 wierszy rozpinających oś (k7a)
    finally:
        t = condition_data["trend"][-1]
        set_last_trend(condition_data, days_upper=t["up"])


@pytest.mark.parametrize("title", ["Trend drgań z minut pracy", "Szacowana liczba dni do przekroczenia progu 4,5 mm/s – historia"])
def test_own_axis_spans_90_days_for_any_dashboard_range(condition_data, title):
    """S2, S4 (k7a): oś X z danych, zawsze [teraz − 90 dni, teraz] – także przy zakresie bezwzględnym (zaznaczenie fragmentu, zrzut 04),
    przy którym Grafana pomija `timeFrom`."""
    now = condition_data["now"]
    panel = find(title)
    for start, end in ((now - timedelta(days=7), now), (now - timedelta(days=30), now - timedelta(days=30) + timedelta(hours=1)),
                       (now - timedelta(hours=6), now)):
        x = forecast_series(run(panel, start, end))["Data"]
        assert x == sorted(x), title
        assert abs(x[0] / 1000 - (datetime.now(timezone.utc) - timedelta(days=90)).timestamp()) < 300, (title, start)
        assert abs(x[-1] / 1000 - datetime.now(timezone.utc).timestamp()) < 300, (title, start)


def test_deviation_is_threshold_minus_score_and_daily_share_matches(condition_data):
    now, scores = condition_data["now"], condition_data["scores"]
    panel = P["Odchylenie od stanu zdrowego (Isolation Forest)"]
    s = forecast_series(run(panel, now - timedelta(days=3), now, ref=0))
    values = [v for v in s["Odchylenie od stanu zdrowego"] if v is not None]
    assert min(values) >= -0.05 - 1e-9 and max(values) <= 0.02 + 1e-9
    # k6b V4: między dniami (08:00–10:00, potem postój) jest NULL – linia się przerywa, nie łączy końca z początkiem następnej zmiany
    times, line = next(iter(s.values())), s["Odchylenie od stanu zdrowego"]     # pole czasu – pierwsze w ramce (nazwa zależy od wypełnienia)
    points = [i for i, v in enumerate(line) if v is not None]
    step = min(b - a for a, b in zip(times, times[1:]))                          # krok wykresu ($__interval)
    gaps = [(a, b) for a, b in zip(points, points[1:]) if times[b] - times[a] > 1.5 * step]
    assert len(gaps) >= 2 and all(b - a > 1 for a, b in gaps), gaps[:3]         # w każdej luce co najmniej jeden NULL
    assert all(times[b] - times[a] > 150000 for a, b in gaps)                    # luka dłuższa niż spanNulls – linia przerwana
    # krótki zakres (krok < 1 min): NULL między minutami pracy przeskakiwane (odstęp 60 s < spanNulls) – linia zmiany ciągła
    yesterday = condition_data["today"] - timedelta(days=1)
    start = local_midnight(yesterday) + timedelta(hours=7, minutes=30)
    short = forecast_series(run(panel, start, start + timedelta(hours=3), ref=0))
    times, line = next(iter(short.values())), short["Odchylenie od stanu zdrowego"]
    points = [t for t, v in zip(times, line) if v is not None]
    assert len(points) == 120 and max(b - a for a, b in zip(points, points[1:])) < 150000
    daily = forecast_series(run(panel, now - timedelta(days=3), now, ref=1))["Minuty poza progiem (doba)"]
    expected = {}
    for bucket, score in scores:
        expected.setdefault(bucket.astimezone(TZ).date(), []).append(score < THRESHOLD)
    assert [round(v, 6) for v in daily] == [round(sum(v) / len(v), 6) for _, v in sorted(expected.items())]


def test_every_new_panel_runs_under_a_second_for_ranges_up_to_90_days(condition_data):
    now = condition_data["now"]
    times = {}
    for name, panels in (("alarmy", A), ("pompa", condition_panels())):
        for days in (1, 7, 30, 90):
            for panel in panels.values():
                own = panel.get("timeFrom")
                start = now - timedelta(days=int(own[:-1]) if own else days)
                for i, _ in enumerate(panel.get("targets", [])):
                    result = run(panel, start, now, i)
                    times[(name, panel["title"], days)] = max(times.get((name, panel["title"], days), 0), result["elapsed"])
    slow = sorted(times.items(), key=lambda kv: -kv[1])
    print("\n[czasy k6] " + "; ".join(f"{n}/{t} {d}d {s * 1000:.0f} ms" for (n, t, d), s in slow[:6]))
    assert slow[0][1] < MAX_QUERY_S, slow[:3]
