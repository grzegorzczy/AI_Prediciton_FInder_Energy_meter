"""E4-k5: dashboard „Koszty i stany” (D15) – generator oraz zapytania przez API Grafany (konto app_reader) na wynikach analityki.

Dane: minuty `energy_state_1m` dla dwóch liczników testowych od 20.10.2026 (z dobą 25 h 25.10) do teraz, doby `energy_daily`
zapisane SQL-em usługi (UPSERT_DAY), cennik `tariffs` z config/site.yaml (Store.sync_tariffs). Kafelki „dziś / wczoraj / 7 dób /
miesiąc” liczone dla stałej chwili przez podmianę now() w zapytaniu panelu (K5-U2)."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from grafana_support import dashboards, ds_query, expand_vars, load_generator, panel_targets, targets

TZ = ZoneInfo("Europe/Warsaw")
M1, M2 = "finder_7m24_1", "finder_7m24_2"
FIRST_DAY = date(2026, 10, 20)
DST_DAY = date(2026, 10, 25)                  # koniec czasu letniego: doba 25 h
WORKDAY = date(2026, 11, 25)
DASH = dashboards()["koszty"]
TITLES = {p["title"]: p for p in DASH["panels"]}
MAX_QUERY_S = 1.0                             # plan k5 / K5-U1
GAP = (datetime(2026, 11, 25, 15, 0, tzinfo=TZ), datetime(2026, 11, 25, 15, 10, tzinfo=TZ))

# --- generator (bez bazy) -----------------------------------------------------------------------------------------------------


def test_costs_dashboard_reads_only_analytics_results_filtered_by_the_meter_variable():
    meters = DASH["templating"]["list"][0]
    assert (meters["name"], meters["multi"], meters["includeAll"]) == ("meters", True, True)
    assert "source = 'sim'" in meters["query"]                                   # etykieta z dopiskiem SYMULACJA (S10)
    for title, target in targets(DASH):
        sql = target["rawSql"]
        if "energy_state_1m" in sql or "energy_daily" in sql:
            assert "IN ($meters)" in sql, title
        if "energy_state_1m" in sql:                                             # K5-U1: wykluczanie chunków – stały filtr bucket
            assert "s.bucket >= $__timeFrom()" in sql and "$__timeFilter" not in sql, title     # [od, do) – bez podwójnej minuty
        assert "measurements" not in sql, title


def test_tiles_use_local_days_and_the_fleet_is_described_as_real_plus_simulation():
    for title in ("Koszt dziś", "Koszt wczoraj", "Koszt 7 dób", "Koszt w tym miesiącu"):
        panel = TITLES[title]
        sql = panel["targets"][0]["rawSql"]
        assert "FROM energy_daily" in sql and "local_day BETWEEN" in sql and "AT TIME ZONE 'Europe/Warsaw'" in sql, title
        assert "flota (real + symulacja)" in panel["description"], title        # K5-U3
    text = DASH["panels"][0]["options"]["content"]
    assert "Koszt zmienny energii netto" in text and load_generator().SIM_MARK in text


def test_no_data_is_grey_waste_is_marked_and_the_error_panel_has_the_1_percent_line():
    states = TITLES["Stany maszyn"]["fieldConfig"]["defaults"]["mappings"][0]["options"]
    assert states["9"]["text"] == "brak danych" and states["9"]["color"] not in ("red", "dark-red", "semi-dark-red")
    assert states["3"]["text"] == "bieg jałowy – strata"
    errors = TITLES["Błędy licznika prawdziwego na dobę (ostatnie 31 dób)"]
    steps = errors["fieldConfig"]["defaults"]["thresholds"]["steps"]
    assert steps[-1] == {"color": "red", "value": 1.0}
    assert errors["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] == {"mode": "line"}
    assert "d.source = 'real'" in errors["targets"][0]["rawSql"]


def test_holidays_status_uses_the_date_from_site_yaml():
    import yaml

    generator = load_generator()
    site = yaml.safe_load((generator.REPO / "config" / "site.yaml").read_text(encoding="utf-8"))
    assert f"DATE '{site['calendar']['holidays_until']}'" in TITLES["Kalendarz dni wolnych"]["targets"][0]["rawSql"]


# --- dane analityki w bazie Grafany ---------------------------------------------------------------------------------------------

MINUTES_SQL = """
INSERT INTO energy_state_1m (bucket, device_id, local_day, state, time_category, shift, day_type, zone, samples, coverage,
                             meter_error_s, gap_s, power_avg_w, energy_wh, idle_waste, price_zl_kwh, price_components,
                             price_provisional, cost_zl, config_version)
SELECT bucket, dev, ld, st, cat, CASE WHEN cat <> 'off_hours' THEN 'I' END,
       CASE WHEN dow = 7 THEN 'sunday_holiday' WHEN dow = 6 THEN 'saturday' ELSE 'workday' END, zn,
       CASE WHEN st = 'no_data' THEN 0 ELSE 60 END, CASE WHEN st = 'no_data' THEN 0 ELSE 1 END,
       CASE WHEN dev = %(m1)s AND st <> 'no_data' AND mod(mn, 10) = 0 THEN 1 ELSE 0 END,
       CASE WHEN st = 'no_data' THEN 60 ELSE 0 END,
       p, p / 60.0, st = 'idle' AND cat = 'work', price, pc, FALSE, p / 60.0 / 1000.0 * price, 'test-k5'
FROM (
    SELECT *, CASE st WHEN 'no_data' THEN NULL WHEN 'run' THEN (CASE WHEN dev = %(m1)s THEN 1000.0 ELSE 2000.0 END)
                      WHEN 'idle' THEN 300.0 ELSE 20.0 END AS p,
           CASE zn WHEN 'peak' THEN 0.8 ELSE 0.5 END AS price,
           CASE zn WHEN 'peak' THEN '{"energy": 0.6, "distribution": 0.2}'::jsonb
                   ELSE '{"energy": 0.4, "distribution": 0.1}'::jsonb END AS pc
    FROM (
        SELECT *,
               CASE WHEN dow <= 6 AND mn >= 360 AND mn < 840 THEN CASE WHEN mn >= 600 AND mn < 615 THEN 'break' ELSE 'work' END
                    ELSE 'off_hours' END AS cat,
               CASE WHEN dev = %(m1)s AND h = 3 THEN 'no_data'
                    WHEN dev = %(m2)s AND dow <= 6 AND mn >= 620 AND mn < 640 THEN 'idle'
                    WHEN dow <= 6 AND mn >= 360 AND mn < 840 AND NOT (mn >= 600 AND mn < 615) THEN 'run'
                    WHEN dev = %(m1)s THEN 'off' ELSE 'idle' END AS st,
               CASE WHEN dow <= 5 AND h BETWEEN 7 AND 12 THEN 'peak' ELSE 'offpeak' END AS zn
        FROM (
            SELECT g.b AS bucket, v.dev, (g.b AT TIME ZONE 'Europe/Warsaw')::date AS ld,
                   extract(isodow FROM g.b AT TIME ZONE 'Europe/Warsaw')::int AS dow,
                   extract(hour FROM g.b AT TIME ZONE 'Europe/Warsaw')::int AS h,
                   (extract(hour FROM g.b AT TIME ZONE 'Europe/Warsaw') * 60 + extract(minute FROM g.b AT TIME ZONE 'Europe/Warsaw'))::int AS mn
            FROM generate_series(%(start)s::timestamptz, %(end)s::timestamptz - interval '1 minute', interval '1 minute') g(b)
            CROSS JOIN (VALUES (%(m1)s), (%(m2)s)) v(dev)
        ) a
    ) b
) c
"""


def local_midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=TZ)


@pytest.fixture(scope="module")
def cost_data(grafana_data, pg, role_passwords):
    from analytics.compute import day_bounds
    from analytics.config import load_config
    from analytics.store import UPSERT_DAY, Store
    from dbtools import REPO, admin_connect

    cfg = load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    store = Store({"host": pg["host"], "port": pg["port"], "dbname": "energy", "user": "app_analytics",
                   "password": role_passwords["app_analytics"]})
    store.sync_tariffs(cfg)
    store.close()
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=2)
    today = now.astimezone(TZ).date()
    with admin_connect(pg, "energy") as conn:
        conn.execute("DELETE FROM energy_daily WHERE device_id IN (%s, %s)", (M1, M2))
        conn.execute("DELETE FROM energy_state_1m WHERE device_id IN (%s, %s)", (M1, M2))
        conn.execute(MINUTES_SQL, {"start": local_midnight(FIRST_DAY), "end": now, "m1": M1, "m2": M2})
        # luka w wynikach analityki (W3 review k5): licznik 2, 25.11 15:00–15:10 lokalnie – brak wierszy minut
        conn.execute("DELETE FROM energy_state_1m WHERE device_id = %s AND bucket >= %s AND bucket < %s",
                     (M2, GAP[0], GAP[1]))
        day = FIRST_DAY
        while day <= today:
            start, end = day_bounds(day, TZ)          # różnica czasu bezwzględnego (doba 23 / 25 h)
            for dev in (M1, M2):
                conn.execute(UPSERT_DAY, {"device": dev, "day": day, "start": start, "end": end,
                                          "day_seconds": int((end - start).total_seconds()), "shifts": True, "closed": day < today})
            day += timedelta(days=1)
        conn.commit()
    return {"now": now, "today": today, "pg": pg}


def query(title, start: datetime, end: datetime, at: datetime | None = None, meters=None, ref: int = 0) -> dict:
    target = TITLES[title]["targets"][ref]
    sql = expand_vars(target["rawSql"], M1, meters=meters or [M1, M2])
    if at is not None:
        sql = sql.replace("now()", f"'{at.isoformat()}'::timestamptz")
    result = ds_query(sql, target["format"], start.timestamp(), end.timestamp(), target["refId"])
    assert not result["error"], f"{title}: {result['error']}\n{sql}"
    return result


def fields(result) -> dict[str, list]:
    out = {}
    for frame in result["frames"]:
        for field, values in zip(frame["schema"]["fields"], frame["data"]["values"]):
            name = (field.get("config") or {}).get("displayNameFromDS") or field["name"]
            labels = field.get("labels") or {}
            out[" ".join([name, *labels.values()]).strip()] = values
    return out


def scalar(conn_pg, sql, params=()):
    from dbtools import admin_connect

    with admin_connect(conn_pg, "energy") as conn:
        return conn.execute(sql, params).fetchone()


def minute_cost(pg, start: datetime, end: datetime) -> float:
    return scalar(pg, "SELECT sum(cost_zl) FROM energy_state_1m WHERE device_id IN (%s, %s) AND bucket >= %s AND bucket < %s",
                  (M1, M2, start, end))[0]


def test_every_panel_runs_under_a_second_for_today_7_days_and_a_month(cost_data):
    """K5-U1: także „ten miesiąc” (31 dób) – rozbicia stref i zmian z minut z filtrem na bucket."""
    now = cost_data["now"]
    ranges = {"dziś": local_midnight(cost_data["today"]), "7d": now - timedelta(days=7), "31d": now - timedelta(days=31)}
    times = {}
    for name, start in ranges.items():
        for panel, target in panel_targets(DASH):
            own = panel.get("timeFrom")
            panel_start = now - timedelta(days=int(own[:-1])) if own else start
            sql = expand_vars(target["rawSql"], M1, meters=[M1, M2])
            best = None
            for _ in range(2):                                           # pierwszy przebieg z zimną pamięcią podręczną
                result = ds_query(sql, target["format"], panel_start.timestamp(), now.timestamp(), target["refId"])
                assert not result["error"], f"{panel['title']} {name}: {result['error']}"
                best = result["elapsed"] if best is None else min(best, result["elapsed"])
            times[(name, panel["title"])] = best
            empty_ok = (panel["title"] == "Stany maszyn" and name == "31d") or \
                       (name == "dziś" and panel["title"].startswith(("Postoje", "Strata biegu jałowego na dobę")))
            assert result["rows"] > 0 or empty_ok, f"{panel['title']} {name}: brak wierszy"
    slow = sorted(times.items(), key=lambda kv: -kv[1])
    print("\n[czasy k5] " + "; ".join(f"{n}/{t} {s * 1000:.0f} ms" for (n, t), s in slow[:8]))
    assert slow[0][1] < MAX_QUERY_S, slow[:3]


def test_yesterday_tile_equals_the_daily_summary_and_the_minutes(cost_data):
    now, today = cost_data["now"], cost_data["today"]
    yesterday = today - timedelta(days=1)
    tile = fields(query("Koszt wczoraj", now - timedelta(hours=1), now))
    daily = scalar(cost_data["pg"], "SELECT sum(cost_zl) FROM energy_daily WHERE device_id IN (%s, %s) AND local_day = %s",
                   (M1, M2, yesterday))[0]
    assert tile["Koszt"][0] == pytest.approx(daily, abs=0.01)
    assert daily == pytest.approx(minute_cost(cost_data["pg"], local_midnight(yesterday), local_midnight(today)), abs=0.01)


@pytest.mark.parametrize("title, at, first, last", [
    # W1 (review k5): chwile 00:00–02:00 lokalnie, gdy data UTC jest dniem wcześniej – doba liczona w UTC dałaby inną sumę
    ("Koszt dziś", datetime(2026, 10, 26, 0, 30, tzinfo=TZ), date(2026, 10, 26), date(2026, 10, 26)),
    ("Koszt wczoraj", datetime(2026, 10, 26, 0, 30, tzinfo=TZ), DST_DAY, DST_DAY),
    ("Koszt w tym miesiącu", datetime(2026, 11, 1, 0, 30, tzinfo=TZ), date(2026, 11, 1), date(2026, 11, 1)),
    ("Koszt wczoraj", datetime(2026, 10, 26, 12, 0, tzinfo=TZ), DST_DAY, DST_DAY),
    ("Koszt dziś", datetime(2026, 10, 25, 23, 30, tzinfo=TZ), DST_DAY, DST_DAY),
    ("Koszt 7 dób", datetime(2026, 10, 28, 8, 0, tzinfo=TZ), date(2026, 10, 22), date(2026, 10, 28)),
    ("Koszt w tym miesiącu", datetime(2026, 11, 15, 12, 0, tzinfo=TZ), date(2026, 11, 1), date(2026, 11, 15)),
])
def test_tiles_follow_local_days_including_the_25_hour_day(cost_data, title, at, first, last):
    """K5-U2: granice dób lokalnych (Europe/Warsaw); doba 25.10 ma 1 500 minut i jest liczona w całości."""
    tile = fields(query(title, at - timedelta(hours=1), at, at=at.astimezone(timezone.utc)))
    # dane testowe obejmują całe doby (także „dziś” w podstawionej chwili), więc oczekiwana suma = minuty pełnych dób lokalnych
    expected = minute_cost(cost_data["pg"], local_midnight(first), local_midnight(last + timedelta(days=1)))
    assert tile["Koszt"][0] == pytest.approx(expected, abs=0.01)
    if first == DST_DAY:
        minutes, seconds = scalar(cost_data["pg"], "SELECT minutes, day_seconds FROM energy_daily WHERE device_id = %s AND local_day = %s",
                                  (M1, DST_DAY))
        assert (minutes, seconds) == (1500, 90000)


RANGES = {
    "3 doby z brzegami": lambda d: (d["now"] - timedelta(days=3, minutes=37), d["now"]),
    "pełna doba": lambda d: (local_midnight(WORKDAY), local_midnight(WORKDAY + timedelta(days=1))),
    "część jednej doby": lambda d: (datetime(2026, 11, 25, 10, 0, tzinfo=TZ), datetime(2026, 11, 25, 14, 0, tzinfo=TZ)),
    "dziś": lambda d: (local_midnight(d["today"]), d["now"]),
    "doba 25 h w całości": lambda d: (datetime(2026, 10, 24, 12, 0, tzinfo=TZ), datetime(2026, 10, 26, 12, 0, tzinfo=TZ)),
    "do północy": lambda d: (datetime(2026, 10, 25, 12, 0, tzinfo=TZ), local_midnight(date(2026, 10, 26))),
}


@pytest.mark.parametrize("range_name", list(RANGES))
def test_breakdowns_by_device_zone_shift_and_component_add_up_to_the_total(cost_data, range_name):
    """Rozbicia = suma minut zakresu; składniki: doby pełne z energy_daily + brzegi z minut (K5-U1) – W2 review k5: zakres w obrębie
    doby, pełna doba, od północy, z dobą 25 h, do północy."""
    start, end = RANGES[range_name](cost_data)
    total = minute_cost(cost_data["pg"], start, end)
    for title in ("Koszt wg urządzeń", "Koszt wg stref", "Koszt wg zmian", "Koszt wg składników ceny"):
        values = fields(query(title, start, end))["Koszt"]
        assert sum(v for v in values if v is not None) == pytest.approx(total, abs=0.01), title
    parts = fields(query("Koszt wg składników ceny", start, end))
    by_key = dict(zip(parts["Składnik"], parts["Koszt"]))
    energy_part = scalar(cost_data["pg"], "SELECT sum(energy_wh / 1000.0 * (price_components ->> 'energy')::float8) FROM energy_state_1m "
                                          "WHERE device_id IN (%s, %s) AND bucket >= %s AND bucket < %s", (M1, M2, start, end))[0]
    assert by_key["Energia (sprzedawca)"] == pytest.approx(energy_part or 0, abs=0.01)      # etykieta z tabeli tariffs
    zones = fields(query("Koszt wg stref", start, end))["Strefa"]
    assert set(zones) <= {"szczyt", "pozaszczyt"}


def test_state_timeline_shows_no_data_grey_and_idle_waste(cost_data):
    start, end = local_midnight(WORKDAY), local_midnight(WORKDAY + timedelta(days=1))
    result = fields(query("Stany maszyn", start, end))
    times = result.pop("time") if "time" in result else result.pop("Time")
    m1 = next(v for k, v in result.items() if "Licznik 1" in k)
    m2 = next(v for k, v in result.items() if "Licznik 2" in k)
    no_data_at = [t for t, v in zip(times, m1) if v == 9]
    assert no_data_at and datetime.fromtimestamp(no_data_at[0] / 1000, TZ).hour == 3
    waste_at = [t for t, v in zip(times, m2) if v == 3]
    assert [datetime.fromtimestamp(t / 1000, TZ).strftime("%H:%M") for t in waste_at] == ["10:20"]
    gap_at = [datetime.fromtimestamp(t / 1000, TZ).strftime("%H:%M") for t, v in zip(times, m2) if v == 9]
    assert gap_at == ["15:00"]                                     # W3: luka w wynikach = „brak danych”, nie poprzedni stan
    after = [v for t, v in zip(times, m2) if datetime.fromtimestamp(t / 1000, TZ).strftime("%H:%M") == "15:10"]
    assert after and after[0] in (0, 1, 2)


def _points(result, device_label):
    data = fields(result)
    times = data.pop("time") if "time" in data else data.pop("Time")
    values = next(v for k, v in data.items() if device_label in k)
    return [(datetime.fromtimestamp(t / 1000, TZ).strftime("%H:%M"), v) for t, v in zip(times, values) if v is not None]


def test_k6_u1_ongoing_state_is_drawn_to_the_end_of_the_computed_minutes(cost_data):
    """K6-U1 (zrzuty 20, 21): przedział zaczynający się przed zakresem i trwający do końca – punkt na początku zakresu i punkt końca
    z tym samym stanem (spanNulls nie przedłuża ostatniej wartości serii w formacie długim)."""
    start, end = datetime(2026, 11, 25, 15, 30, tzinfo=TZ), datetime(2026, 11, 25, 18, 0, tzinfo=TZ)
    points = _points(query("Stany maszyn", start, end), "Licznik 1")
    assert points == [("15:30", 0), ("18:00", 0)]                      # licznik 1 wyłączony od 14:00 – cały zakres


def test_k6_u1_end_of_stale_results_stays_grey(cost_data):
    """W3 nadal: wyniki kończą się przed końcem zakresu (luka 15:00–15:10 licznika 2) – „brak danych” od końca wyników do końca zakresu."""
    start, end = datetime(2026, 11, 25, 14, 30, tzinfo=TZ), datetime(2026, 11, 25, 15, 5, tzinfo=TZ)
    points = _points(query("Stany maszyn", start, end), "Licznik 2")
    assert points[0][0] == "14:30" and points[-2:] == [("15:00", 9), ("15:05", 9)]


def test_waste_tile_without_any_analytics_minutes_shows_no_data_not_zero(cost_data):
    """W4: zakres sprzed danych – „Brak danych” (NULL), nie 0 h / 0 zł."""
    tile = fields(query("Strata biegu jałowego", datetime(2026, 10, 10, tzinfo=TZ), datetime(2026, 10, 11, tzinfo=TZ)))
    assert tile["Czas"] == [None] and tile["Koszt"] == [None]


def test_fleet_base_power_is_the_median_of_the_summed_power_off_shift(cost_data):
    """D2: minuty poza zmianami z danymi z obu liczników: licznik 1 wyłączony 20 W + licznik 2 bieg jałowy 300 W."""
    start, end = local_midnight(WORKDAY), local_midnight(WORKDAY + timedelta(days=1))
    assert fields(query("Moc bazowa floty", start, end))["Moc bazowa"][0] == pytest.approx(320.0)


def test_idle_waste_tile_list_and_daily_table_agree(cost_data):
    start, end = local_midnight(WORKDAY), local_midnight(WORKDAY + timedelta(days=1))
    tile = fields(query("Strata biegu jałowego", start, end))
    assert tile["Czas"][0] == pytest.approx(20 / 60)
    listing = fields(query("Postoje w biegu jałowym (lista)", start, end))
    assert listing["Minuty"] == [20] and "Licznik 2" in listing["Urządzenie"][0]
    assert datetime.fromtimestamp(listing["Od"][0] / 1000, TZ).strftime("%H:%M") == "10:20"
    daily = fields(query("Strata biegu jałowego na dobę", start, end))
    assert daily["Minuty"] == [20] and daily["Koszt"][0] == pytest.approx(listing["Koszt"][0])


def test_error_share_is_per_local_day_of_the_real_meter(cost_data):
    result = fields(query("Błędy licznika prawdziwego na dobę (ostatnie 31 dób)", cost_data["now"] - timedelta(days=31),
                          cost_data["now"]))
    series = next(v for k, v in result.items() if "Licznik 1" in k)
    err, seconds = scalar(cost_data["pg"], "SELECT meter_error_s, day_seconds FROM energy_daily WHERE device_id = %s AND local_day = %s",
                          (M1, WORKDAY))
    assert pytest.approx(100.0 * err / seconds) in series


def _status(title, day: date) -> str:
    at = datetime(day.year, day.month, day.day, 12, 0, tzinfo=TZ).astimezone(timezone.utc)
    return fields(query(title, at - timedelta(hours=1), at, at=at))["Status"][0]


@pytest.mark.parametrize("day", [date(2026, 11, 15), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 31),
                                 date(2027, 1, 5), date(2027, 11, 15), date(2027, 11, 30), date(2027, 12, 1), date(2027, 12, 5),
                                 date(2028, 1, 2)])
def test_tariff_and_holiday_status_follow_the_analytics_warning_rule(cost_data, day):
    """K5-U4, D16, K0-U5: kolor panelu = ostrzeżenie usługi (coverage_warnings) dla tej samej doby."""
    from analytics.config import load_config
    from analytics.tariff import coverage_warnings
    from dbtools import REPO

    cfg = load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    warnings = coverage_warnings(cfg.site.tariff, cfg.site.calendar, day)
    rate_warn = any(w.startswith("stawki") for w in warnings)
    holiday_warn = any(w.startswith("dni wolne") for w in warnings)
    tariff = _status("Status cennika", day)
    provisional_today = any(v.provisional and v.valid_from <= day <= (v.valid_to or day)
                            for c in cfg.site.tariff.components for v in c.versions)
    assert tariff.startswith("Stawki wpisane") == (not rate_warn and not provisional_today), (day, tariff, warnings)
    holidays = _status("Kalendarz dni wolnych", day)
    assert holidays.startswith("Dni wolne wpisane") == (not holiday_warn), (day, holidays)
    # granica reguły ≤ (review k5): koniec − 30 dni świeci, koniec − 31 dni nie (stawki 31.12.2026, dni wolne 31.12.2027)
    if day in (date(2026, 11, 30), date(2027, 11, 30)):
        assert (tariff.startswith("Stawki wpisane") or day.year == 2027) and holidays.startswith("Dni wolne wpisane"), (day, tariff)
    if day == date(2027, 12, 1):
        assert holidays.startswith("Lista dni wolnych kończy się 31.12.2027")
    if day in (date(2026, 12, 1), date(2026, 12, 2)):                               # K5-U4: ostrzeżenie D16 dla stawek 2027
        assert tariff == ("Stawki 2027 niepotwierdzone (Dystrybucja – składnik zmienny, Opłata jakościowa) – uzupełnić po decyzji "
                          "URE; obecne do 31.12.2026")
    if day == date(2027, 1, 5):
        assert tariff.startswith("Stawki tymczasowe od 01.01.2027 (Dystrybucja – składnik zmienny, Opłata jakościowa)")
    if day == date(2027, 12, 5):                                     # W5: tymczasowe nie zasłaniają końca stawek 2027
        assert tariff.startswith("Stawki tymczasowe od 01.01.2027 (Dystrybucja – składnik zmienny, Opłata jakościowa)")
        assert "Stawki tymczasowe od 01.01.2027 (Opłata kogeneracyjna)" in tariff and "Stawki 2028 niepotwierdzone" in tariff


def test_status_colours_match_the_messages():
    mappings = TITLES["Status cennika"]["fieldConfig"]["defaults"]["mappings"]
    import re

    def colour(text):
        return next(m["options"]["result"]["color"] for m in mappings if re.fullmatch(m["options"]["pattern"], text))

    assert colour("Stawki 2027 niepotwierdzone (X) – uzupełnić po decyzji URE; obecne do 31.12.2026") == "yellow"
    assert colour("Stawki tymczasowe od 01.01.2027 (X) – ostatnia znana stawka") == "orange"
    assert colour("Stawki wpisane do 31.12.2026") == "green"
    assert colour("Lista dni wolnych kończy się 31.12.2027 – dopisać kolejny rok w config/site.yaml") == "yellow"
    assert colour("Lista dni wolnych skończyła się 31.12.2027 – święta liczone jak dni robocze") == "orange"
    assert colour("Dni wolne wpisane do 31.12.2027") == "green"
    assert colour("Brak cennika w bazie (usługa analytics nie zsynchronizowała tariffs)") == "orange"
    assert colour("Stawki tymczasowe od 01.01.2027 (X) – uzupełnić; Stawki 2028 niepotwierdzone (Y)") == "orange"
