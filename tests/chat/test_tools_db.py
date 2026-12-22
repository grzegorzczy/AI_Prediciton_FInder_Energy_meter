"""k3: narzędzia T1–T6 na danych testowych `aip-test` (tests/chat/tooldata.py) × zapytania referencyjne (tests/chat_reference.sql).

Każda liczba narzędzia = liczba zapytania referencyjnego w tej samej chwili (zamrożony zegar NOW), tolerancja 0,1 % (D13 c).
Zapytania referencyjne nie używają kodu narzędzi ani energy_daily – doby liczą z minut.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import psycopg
import pytest

from dbtools import REPO
from tooldata import NOW, PUMP, TZ

from chat import catalog, labels
from chat.errors import PeriodTooLong
from chat.tools import ToolContext, ToolError, run
from chat.tools import base as tbase

SIM = ["sim_chlodnia", "sim_mieszalnik", "sim_pakowaczka", "sim_pasteryzator"]
METERS = ["finder_7m24_1", *SIM]


def _load_reference() -> dict[str, str]:
    text = (REPO / "tests" / "chat_reference.sql").read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for block in re.split(r"^-- name: ", text, flags=re.MULTILINE)[1:]:
        name, _, body = block.partition("\n")
        out[name.strip()] = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("--")).strip()
    return out


REF = _load_reference()


@pytest.fixture(scope="module")
def env(tools_db, cfg):
    _, admin, chat = tools_db
    return {"admin": admin, "chat": chat, "cfg": cfg}


def ref(env, name, column=None, **params):
    sql = REF[name] if column is None else REF[name].format(column=column)
    params.setdefault("tz", "Europe/Warsaw")
    params.setdefault("now", NOW)
    return env["admin"].execute(sql, params).fetchall()


def call(env, tool, now=NOW, **args):
    validated = catalog.validate({"tool": tool, "args": args}, env["cfg"].device_refs())
    return run(ToolContext(env["chat"], env["cfg"], now), validated)


def span(result):
    return datetime.fromisoformat(result.period["from"]), datetime.fromisoformat(result.period["to"])


def close(a, b, rel=0.001):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= max(abs(b) * rel, 1e-9)


# --- T1 energy_summary ---------------------------------------------------------------------------------------------------------

def test_t1_yesterday_device_matches_reference_from_daily_rows(env):           # Q01
    r = call(env, "energy_summary", device="sim_pasteryzator", period={"kind": "yesterday"})
    lo, hi = span(r)
    assert (lo, hi) == (datetime(2026, 12, 1, tzinfo=TZ), datetime(2026, 12, 2, tzinfo=TZ))
    (expected,) = ref(env, "energy_device_period", devices=["sim_pasteryzator"], **{"from": lo, "to": hi})
    assert r.meta["source_table"] == "energy_daily"
    assert close(r.summary["energy_kwh"], expected["energy_kwh"]) and close(r.summary["cost_zl"], expected["cost_zl"])
    assert close(r.summary["coverage"], 1.0) and r.summary["energy_estimate_kwh"] is None
    assert r.summary["price_provisional"] is True and expected["price_provisional"] is True      # stawki tymczasowe od 1.12
    assert r.meta["sources"] == ["sim"] and r.meta["day_type"] == "workday"


def test_t1_all_devices_month_skips_pump_and_matches_reference(env):            # Q02
    r = call(env, "energy_summary", device="all", period={"kind": "month", "date": "2026-11"})
    lo, hi = span(r)
    (expected,) = ref(env, "energy_device_period", devices=METERS, **{"from": lo, "to": hi})
    assert close(r.summary["cost_zl"], expected["cost_zl"]) and close(r.summary["energy_kwh"], expected["energy_kwh"])
    assert close(r.summary["coverage"], expected["coverage"])
    assert [s["device"] for s in r.meta["skipped"]] == [PUMP]
    assert r.summary["price_provisional"] is False
    assert r.meta["day_types"] == {"workday": 20, "saturday": 4, "sunday_holiday": 6}         # 11.11 święto (środa)
    for dev in r.meta["devices"]:
        (one,) = ref(env, "energy_device_period", devices=[dev["device"]], **{"from": lo, "to": hi})
        assert close(dev["energy_kwh"], one["energy_kwh"]) and close(dev["cost_zl"], one["cost_zl"])
    assert close(sum(d["share_cost_pct"] for d in r.meta["devices"]), 100.0)


def test_t1_today_uses_minutes_and_reports_coverage_below_100(env):
    r = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "today"})
    lo, hi = span(r)
    (expected,) = ref(env, "energy_device_period", devices=["sim_chlodnia"], **{"from": lo, "to": hi})
    assert r.meta["source_table"] == "energy_state_1m"
    assert close(r.summary["energy_kwh"], expected["energy_kwh"])
    assert close(r.summary["coverage"], expected["coverage"]) and r.summary["coverage"] < 1     # minuta 10:16 niepoliczona
    assert close(r.summary["energy_estimate_kwh"], expected["energy_kwh"] / expected["coverage"])
    assert r.meta["computed_until"] == "2026-12-02T10:16:00+01:00"


def test_t1_gap_is_not_zero_coverage_and_estimate(env):
    r = call(env, "energy_summary", device="sim_pakowaczka", period={"kind": "day", "date": "2026-11-20"})
    lo, hi = span(r)
    (expected,) = ref(env, "energy_device_period", devices=["sim_pakowaczka"], **{"from": lo, "to": hi})
    assert close(r.summary["coverage"], (1440 - 90) / 1440) and close(expected["coverage"], (1440 - 90) / 1440)
    assert close(r.summary["energy_kwh"], expected["energy_kwh"])
    assert close(r.summary["energy_estimate_kwh"], expected["energy_kwh"] * 1440 / 1350)


def test_t1_before_data_is_no_data_not_zero(env):
    r = call(env, "energy_summary", device="sim_mieszalnik", period={"kind": "day", "date": "2026-10-10"})
    assert r.status == "no_data" and r.summary["energy_kwh"] is None and r.summary["cost_zl"] is None
    assert r.summary["coverage"] == 0


def test_t1_group_by_day_rolling_week_marks_partial_edge_days(env):
    r = call(env, "energy_summary", device="sim_mieszalnik", period={"kind": "last_n_days", "n": 7}, group_by="day")
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, "last_n_days"))
    expected = ref(env, "energy_by_local_day", devices=["sim_mieszalnik"], **{"from": first, "to": last})
    assert [row["key"] for row in r.rows] == [e["day"].isoformat() for e in expected]
    assert len(r.rows) == 8 and not r.rows[0]["complete"] and not r.rows[-1]["complete"]
    assert all(row["complete"] for row in r.rows[1:-1])
    for row, e in zip(r.rows, expected):
        assert close(row["energy_kwh"], e["energy_kwh"]) and close(row["cost_zl"], e["cost_zl"])


def test_t1_group_by_day_on_25_hour_day(env):
    r = call(env, "energy_summary", device="sim_chlodnia", group_by="day",
             period={"kind": "range", "from": "2026-10-24", "to": "2026-10-26"})
    lo, hi = span(r)
    expected = ref(env, "energy_by_local_day", devices=["sim_chlodnia"], **{"from": lo, "to": hi})
    assert [row["key"] for row in r.rows] == ["2026-10-24", "2026-10-25", "2026-10-26"]
    for row, e in zip(r.rows, expected):
        assert close(row["energy_kwh"], e["energy_kwh"])
        assert close(row["coverage"], 1.0)
    (minutes,) = env["admin"].execute("SELECT count(*) AS n FROM energy_state_1m WHERE device_id = 'sim_chlodnia' "
                                      "AND local_day = '2026-10-25'").fetchall()
    assert minutes["n"] == 1500


def test_t1_group_by_hour_matches_reference(env):
    r = call(env, "energy_summary", device="all", period={"kind": "yesterday"}, group_by="hour")
    lo, hi = span(r)
    expected = ref(env, "energy_by_local_hour", devices=METERS, **{"from": lo, "to": hi})
    assert r.meta["source_table"] == "energy_state_1m" and len(r.rows) == 24 == len(expected)
    for row, e in zip(r.rows, expected):
        assert datetime.fromisoformat(row["key"]) == e["hour_utc"]
        assert close(row["energy_kwh"], e["energy_kwh"]) and close(row["cost_zl"], e["cost_zl"])


@pytest.mark.parametrize("group_by,period", [("state", {"kind": "month", "date": "2026-11"}),
                                             ("zone", {"kind": "last_week"}), ("shift", {"kind": "this_week"})])
def test_t1_group_by_column_matches_reference(env, group_by, period):
    r = call(env, "energy_summary", device="sim_pakowaczka", period=period, group_by=group_by)
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, period["kind"]))
    expected = {e["key"]: e for e in ref(env, "energy_by_column", column=group_by, devices=["sim_pakowaczka"],
                                         **{"from": first, "to": last})}
    got = {row["key"]: row for row in r.rows}
    assert set(got) == set(expected)
    for key, row in got.items():
        assert close(row["energy_kwh"], expected[key]["energy_kwh"]) and close(row["cost_zl"], expected[key]["cost_zl"])
        assert row["minutes"] == expected[key]["minutes"]


@pytest.mark.parametrize("period", [{"kind": "month", "date": "2026-11"}, {"kind": "this_week"}])
def test_t1_cost_by_component_matches_reference(env, period):                    # R4 (składniki ceny)
    r = call(env, "energy_summary", device="sim_chlodnia", period=period, group_by="component")
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, period["kind"]))
    expected = {e["key"]: e["cost_zl"] for e in ref(env, "cost_by_component", devices=["sim_chlodnia"],
                                                    **{"from": first, "to": last})}
    got = {row["key"]: row["cost_zl"] for row in r.rows}
    assert set(got) == {"energy", "distribution"} == set(expected)
    assert all(close(got[k], expected[k]) for k in got)
    assert close(sum(got.values()), r.summary["cost_zl"])


def test_t1_compare_previous_week_to_same_hour(env):                              # Q03
    r = call(env, "energy_summary", device="sim_mieszalnik", period={"kind": "this_week"}, compare="previous")
    lo, hi = span(r)
    prev = r.meta["previous"]["period"]
    p_lo, p_hi = datetime.fromisoformat(prev["from"]), datetime.fromisoformat(prev["to"])
    assert (p_lo, p_hi) == (lo - timedelta(days=7), hi - timedelta(days=7))
    (now_ref,) = ref(env, "energy_device_period", devices=["sim_mieszalnik"], **{"from": lo, "to": hi})
    (prev_ref,) = ref(env, "energy_device_period", devices=["sim_mieszalnik"], **{"from": p_lo, "to": p_hi})
    assert close(r.meta["previous"]["summary"]["energy_kwh"], prev_ref["energy_kwh"])
    diff = (now_ref["energy_kwh"] - prev_ref["energy_kwh"]) / prev_ref["energy_kwh"] * 100
    assert abs(r.summary["diff_energy_pct"] - diff) < 0.01


def test_t1_pump_has_no_energy_measurement(env):                                  # Q19
    r = call(env, "energy_summary", device=PUMP, period={"kind": "yesterday"})
    assert r.status == "no_energy_measurement" and r.summary == {} and r.rows == []
    assert "vibration" in r.meta["measured"] and "active_power" not in r.meta["measured"]


def test_t1_period_limits(env):
    with pytest.raises(PeriodTooLong):                     # minuty > 92 dni (koniec „teraz” – nie pełne doby)
        call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2026-08-01", "to": "2026-12-02"})
    with pytest.raises(PeriodTooLong):                     # godziny > 31 dni
        call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2026-10-25", "to": "2026-11-30"},
             group_by="hour")
    r = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2026-01-01", "to": "2026-11-30"})
    assert r.meta["source_table"] == "energy_daily"           # pełne doby: limit 366 dni
    with pytest.raises(PeriodTooLong):
        call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2025-11-01", "to": "2026-11-30"})


def test_t1_last_365_days_are_full_days_from_daily_data_with_coverage(env):
    """Decyzja 11.12 (odp. 3): „w ostatnim roku” = 365 pełnych dób do ostatniej północy, z informacją, ile dób ma dane."""
    r = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "last_n_days", "n": 365})
    assert span(r) == (datetime(2025, 12, 2, tzinfo=TZ), datetime(2026, 12, 2, tzinfo=TZ))
    assert r.meta["source_table"] == "energy_daily" and r.meta["full_days_only"] is True
    dd = r.meta["data_days"]
    assert dd["expected"] == 365 and 0 < dd["days"] <= 365 and dd["first_day"] >= "2025-12-02"
    assert dd["from_day"] == "2025-12-02"                               # E6 poprawki 1 (pkt 2d): uwaga „Dane od …”
    same = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2025-12-02", "to": "2026-12-01"})
    assert r.summary["energy_kwh"] == same.summary["energy_kwh"]
    cmp_ = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "last_n_days", "n": 100}, compare="previous")
    assert span(cmp_) == (datetime(2026, 8, 24, tzinfo=TZ), datetime(2026, 12, 2, tzinfo=TZ))    # przez zmianę czasu
    prev = cmp_.meta["previous"]
    assert (prev["period"]["from"], prev["period"]["to"]) == ("2026-05-16T00:00:00+02:00", "2026-08-24T00:00:00+02:00")
    assert prev["source_table"] == "energy_daily"
    short = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "last_n_days", "n": 7})   # krótkie – bez zmian
    assert span(short)[1] == NOW and "full_days_only" not in short.meta
    sd = short.meta["data_days"]                                        # pełne doby wewnątrz: bez niepełnej pierwszej i dzisiejszej
    assert (sd["from_day"], sd["expected"]) == ("2026-11-26", 6)
    one = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "yesterday"})
    assert "data_days" not in one.meta                                  # mniej niż 2 pełne doby – bez zapytania o pokrycie
    with pytest.raises(PeriodTooLong):                     # ponad limit danych dobowych
        call(env, "energy_summary", device="sim_chlodnia", period={"kind": "last_n_days", "n": 400})
    with pytest.raises(PeriodTooLong):                     # podział na godziny – limit 31 dni, bez zmian
        call(env, "energy_summary", device="sim_chlodnia", period={"kind": "last_n_days", "n": 365}, group_by="hour")


def test_t1_this_year_on_the_first_of_january_is_today_so_far(env):
    """Odp. 2: 1 stycznia rok bieżący nie ma pełnej doby – zakres od północy do „teraz”, dane minutowe (jak „dziś”), nie pusty
    wynik z danych dobowych. W danych testowych nie ma stycznia 2027 – stąd „brak danych”, nie zero."""
    at = datetime(2027, 1, 1, 10, 17, 30, tzinfo=TZ)
    r = call(env, "energy_summary", now=at, device="sim_chlodnia", period={"kind": "this_year"})
    today = call(env, "energy_summary", now=at, device="sim_chlodnia", period={"kind": "today"})
    assert span(r) == span(today) == (datetime(2027, 1, 1, tzinfo=TZ), at)
    assert "full_days_only" not in r.meta and r.meta["source_table"] == today.meta["source_table"] != "energy_daily"
    assert r.status == today.status and r.summary["energy_kwh"] == today.summary["energy_kwh"]
    assert r.summary["energy_kwh"] != 0


@pytest.mark.parametrize("period", [{"kind": "this_year"}, {"kind": "year", "date": "2026"}])
def test_t1_current_year_uses_daily_data_up_to_the_last_full_day(env, period):
    """E6 po powrocie: rok bieżący kończy się „teraz” i ma > 92 dni – T1 liczy z energy_daily do ostatniej północy."""
    r = call(env, "energy_summary", device="sim_chlodnia", period=period)
    start, end = span(r)
    assert start == datetime(2026, 1, 1, tzinfo=TZ) and end == datetime(2026, 12, 2, tzinfo=TZ)
    assert r.meta["source_table"] == "energy_daily" and r.meta["full_days_only"] is True
    same = call(env, "energy_summary", device="sim_chlodnia", period={"kind": "range", "from": "2026-01-01", "to": "2026-12-01"})
    assert span(same) == (start, end) and "full_days_only" not in same.meta
    assert r.summary["energy_kwh"] == same.summary["energy_kwh"] and r.summary["cost_zl"] == same.summary["cost_zl"]
    by_day = call(env, "energy_summary", device="sim_chlodnia", period=period, group_by="day")
    assert by_day.meta["full_days_only"] is True and by_day.rows[-1]["key"] == "2026-12-01"
    cmp_ = call(env, "energy_summary", device="sim_chlodnia", period=period, compare="previous")
    assert cmp_.meta["previous"]["period"]["to"].startswith("2025-12-02T00:00") and \
        cmp_.meta["previous"]["source_table"] == "energy_daily"


def test_csv_daily_report_for_the_current_year_matches_t1(env):
    """Review 11.12: raport CSV dobowy za „ten rok” ma ten sam zakres co T1 (do ostatniej pełnej doby), nie PeriodTooLong."""
    r = call(env, "csv_report", report="energy_daily", device="sim_chlodnia", period={"kind": "this_year"})
    assert span(r) == (datetime(2026, 1, 1, tzinfo=TZ), datetime(2026, 12, 2, tzinfo=TZ))
    with pytest.raises(PeriodTooLong):
        call(env, "csv_report", report="energy_hourly", device="sim_chlodnia", period={"kind": "this_year"})


def test_t1_last_year_and_minute_tools_with_year(env):
    r = call(env, "energy_summary", device="all", period={"kind": "last_year"})
    assert r.meta["source_table"] == "energy_daily" and "full_days_only" not in r.meta
    assert r.status == "no_data"                               # dane testowe zaczynają się w 2026
    with pytest.raises(PeriodTooLong):                         # T2 czyta dane minutowe (92 dni) – kod dopyta o krótszy okres
        call(env, "ranking", measure="cost", period={"kind": "this_year"})
    q = call(env, "data_quality", device="all", period={"kind": "this_year"})          # T9: limit dobowy 366 dni
    assert span(q)[0] == datetime(2026, 1, 1, tzinfo=TZ)
    ev = call(env, "events", period={"kind": "this_year"}, open_only=False)             # T6: limit 366 dni
    assert span(ev)[0] == datetime(2026, 1, 1, tzinfo=TZ)


def test_t1_empty_range_at_midnight(env):
    r = call(env, "energy_summary", now=datetime(2026, 12, 2, 0, 0, tzinfo=TZ), device="sim_chlodnia",
             period={"kind": "today"})
    assert r.status == "empty_range" and r.summary == {}


# --- T2 ranking ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("measure,period", [("energy", {"kind": "last_n_days", "n": 7}),            # Q04
                                            ("idle_cost", {"kind": "month", "date": "2026-11"}),       # Q05
                                            ("off_hours_energy", {"kind": "last_weekend"})])
def test_t2_ranking_matches_reference(env, measure, period):
    r = call(env, "ranking", measure=measure, period=period, top_n=3)
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, period["kind"]))
    expected = sorted(ref(env, "ranking_by_device", devices=METERS, **{"from": first, "to": last}),
                      key=lambda e: (e[measure] is None, -(e[measure] or 0)))
    assert [row["device"] for row in r.rows] == [e["device_id"] for e in expected[:3]]
    for row, e in zip(r.rows, expected):
        assert close(row["value"], e[measure])
    assert [s["device"] for s in r.meta["skipped"]] == [PUMP] and r.summary["devices_ranked"] == 5


# --- T3 idle_off_hours ---------------------------------------------------------------------------------------------------------

def test_t3_device_yesterday_matches_reference(env):                              # Q06
    r = call(env, "idle_off_hours", device="sim_pakowaczka", period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "idle_off_hours", devices=["sim_pakowaczka"], **{"from": lo, "to": hi})
    (b,) = ref(env, "base_power", device="sim_pakowaczka", **{"from": lo, "to": hi})
    s = r.summary
    assert s["idle_waste_min"] == e["idle_waste_min"] > 0 and s["idle_work_min"] == e["idle_work_min"]
    assert close(s["idle_waste_kwh"], e["idle_waste_kwh"]) and close(s["idle_waste_zl"], e["idle_waste_zl"])
    assert s["left_on_min"] == e["left_on_min"] == 30
    assert close(s["left_on_kwh"], e["left_on_kwh"]) and close(s["standby_kwh"], e["standby_kwh"])
    assert close(s["base_power_w"], b["base_power_w"])
    assert r.meta["day_type"] == "workday"


def test_t3_all_last_weekend_matches_reference(env):                              # Q07
    r = call(env, "idle_off_hours", device="all", period={"kind": "last_weekend"})
    lo, hi = span(r)
    assert (lo, hi) == (datetime(2026, 11, 28, tzinfo=TZ), datetime(2026, 11, 30, tzinfo=TZ))
    (e,) = ref(env, "idle_off_hours", devices=METERS, **{"from": lo, "to": hi})
    assert close(r.summary["standby_kwh"], e["standby_kwh"]) and close(r.summary["standby_zl"], e["standby_zl"])
    assert r.summary["left_on_min"] == e["left_on_min"]
    assert r.meta["day_types"] == {"saturday": 1, "sunday_holiday": 1}
    assert {row["device"] for row in r.rows} == set(METERS)


def test_t3_daily_table_for_multi_day_period(env):
    r = call(env, "idle_off_hours", device="sim_pakowaczka", period={"kind": "last_week"})
    assert [row["key"] for row in r.rows] == [f"2026-11-{d}" for d in range(23, 30)]
    for row in r.rows:
        d0 = datetime.fromisoformat(row["key"]).replace(tzinfo=TZ)
        (b,) = ref(env, "base_power", device="sim_pakowaczka", **{"from": d0, "to": d0 + timedelta(days=1)})
        assert close(row["base_power_w"], b["base_power_w"])


def test_t3_pump_has_no_energy_measurement(env):
    assert call(env, "idle_off_hours", device=PUMP, period={"kind": "yesterday"}).status == "no_energy_measurement"


# --- T4 device_status ----------------------------------------------------------------------------------------------------------

def test_t4_all_devices_now(env):                                                 # Q08
    r = call(env, "device_status", device="all")
    rows = {row["device"]: row for row in r.rows}
    assert set(rows) == {*METERS, PUMP}
    for dev in METERS:
        (e,) = ref(env, "device_state_now", device=dev)
        assert rows[dev]["state"] == e["state"] and rows[dev]["stale"] is False
        assert close(rows[dev]["reading_age_s"], float(e["reading_age_s"]))
    assert rows["sim_mieszalnik"]["reading_age_s"] == pytest.approx(1200)
    assert rows["finder_7m24_1"]["meter_status"] == 0 and rows["finder_7m24_1"]["source"] == "real"
    assert rows[PUMP]["state"] == "run" and rows[PUMP]["vibration_mm_s"] == pytest.approx(2.1)
    assert rows[PUMP]["open_events"] == 2 and rows[PUMP]["worst_open_severity"] == "warning"   # 11:00 – po „teraz”
    assert r.meta["sources"] == ["real", "sim"]


def test_t4_old_minute_is_no_data_not_off(env):
    later = NOW + timedelta(minutes=30)
    r = call(env, "device_status", now=later, device="sim_pasteryzator")
    assert r.rows[0]["state"] == "no_data" and r.rows[0]["stale"] is True


# --- T5 state_periods ----------------------------------------------------------------------------------------------------------

def test_t5_first_start_last_stop_yesterday(env):                                 # Q09
    r = call(env, "state_periods", device="sim_pasteryzator", period={"kind": "yesterday"}, state="run")
    lo, hi = span(r)
    (e,) = ref(env, "run_start_stop", device="sim_pasteryzator", **{"from": lo, "to": hi})
    assert datetime.fromisoformat(r.summary["first_run_start"]) == e["first_run_start"]
    assert datetime.fromisoformat(r.summary["last_run_end"]) == e["last_run_end"]
    assert r.summary["first_run_start"].startswith("2026-12-01T06:00") and r.summary["last_run_end"].startswith("2026-12-01T21:50")
    assert r.summary["minutes"]["run"] == e["run_min"] and r.summary["minutes"]["idle"] == e["idle_min"]
    assert r.summary["state_minutes"] == e["run_min"] and all(row["state"] == "run" for row in r.rows)
    assert r.meta["day_type"] == "workday"


def test_t5_pump_run_from_pump_1m(env):                                           # L10
    r = call(env, "state_periods", device=PUMP, period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "pump_run_minutes", device=PUMP, **{"from": lo, "to": hi})
    assert r.summary["minutes"]["run"] == e["run_min"] == 16 * 60
    assert r.summary["minutes"]["off"] == e["off_min"]
    assert datetime.fromisoformat(r.summary["first_run_start"]) == e["first_run_start"]
    assert r.meta["source_table"] == "pump_1m_calc"


def test_t5_gap_counts_as_no_data(env):
    r = call(env, "state_periods", device="sim_pakowaczka", period={"kind": "day", "date": "2026-11-20"})
    assert r.summary["minutes"]["no_data"] == 90


# --- T6 events -----------------------------------------------------------------------------------------------------------------

def test_t6_open_now_matches_reference(env):                                      # Q10
    r = call(env, "events", open_only=True)
    expected = ref(env, "events_open")
    assert sorted(row["id"] for row in r.rows) == [e["id"] for e in expected]
    assert r.summary["by_category"] == {"machine": sum(e["category"] == "machine" for e in expected),
                                        "data": sum(e["category"] == "data" for e in expected)}
    assert all(row["is_open"] for row in r.rows)


def test_t6_device_period_matches_reference(env):                                 # Q11
    r = call(env, "events", device=PUMP, period={"kind": "last_n_days", "n": 30})
    lo, hi = span(r)
    expected = ref(env, "events_in_period", device=PUMP, **{"from": lo, "to": hi})
    assert sorted(row["id"] for row in r.rows) == [e["id"] for e in expected]
    assert {row["kind"] for row in r.rows} == {"vibration", "trend", "anomaly"}
    trend = next(row for row in r.rows if row["kind"] == "trend")
    assert trend["transitions"] == 3 and trend["is_open"] is False


def test_t6_min_severity_and_category(env):
    r = call(env, "events", period={"kind": "range", "from": "2026-10-20", "to": "2026-12-02"}, category="data",
             min_severity="warning")
    assert {row["kind"] for row in r.rows} == {"meter_errors", "plc_offline"}


# --- wspólne -------------------------------------------------------------------------------------------------------------------

def test_tools_run_read_only_with_local_timeout(env):
    from chat import db

    conn = env["chat"]
    with db.read_only(conn, 2):
        assert conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
        assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == "2s"
        with pytest.raises(psycopg.errors.QueryCanceled):
            with conn.transaction():                       # punkt zapisu – błąd nie psuje zewnętrznej transakcji
                conn.execute("SELECT pg_sleep(3)")
    assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == "5s"   # ustawienie roli (k2)


def test_run_refuses_incomplete_call(env):
    validated = catalog.validate({"tool": "energy_summary", "args": {"period": {"kind": "today"}}}, env["cfg"].device_refs())
    with pytest.raises(ToolError):
        run(ToolContext(env["chat"], env["cfg"], NOW), validated)


def test_context_needs_aware_now(env):
    with pytest.raises(ValueError):
        ToolContext(env["chat"], env["cfg"], datetime(2026, 12, 2, 10, 0))


# --- T7 pump_condition ---------------------------------------------------------------------------------------------------------

def test_t7_pump_condition_matches_reference(env):                                # Q12, Q13
    r = call(env, "pump_condition", device=PUMP)
    (e,) = ref(env, "pump_condition_now", device=PUMP)
    s = r.summary
    assert s["level"] == e["level"] == "warning" and s["level_kind"] == "vibration"
    assert [ev["kind"] for ev in s["open_machine_events"]] == ["vibration", "anomaly"]          # 11:00 – po „teraz”
    assert close(s["vibration_mm_s"], e["vibration"]) and s["running_minutes_used"] == 60
    assert s["bearing_temperature_c"] == pytest.approx(61.0) and s["running_now"] is True
    t = s["trend"]
    assert t["local_day"] == "2026-12-02" and t["status"] == "ok" and close(t["days_to_target"], e["days_to_target"])
    assert t["days_lower"] == 16 and t["days_upper"] is None and t["upper_open"] is True
    assert s["anomaly"]["scored_minutes"] == 60 and s["anomaly"]["outside_minutes"] == 20
    assert r.rows == []


def test_t7_history_and_reasons(env):
    r = call(env, "pump_condition", device=PUMP, history_days=7)
    assert [row["local_day"] for row in r.rows] == [f"2026-11-{d}" for d in range(26, 31)] + ["2026-12-01", "2026-12-02"]
    assert [row["status"] for row in r.rows[:2]] == ["no_trend", "no_trend"] and r.rows[0]["reason"] == "too_few_days"
    assert all(row["days_to_target"] is None for row in r.rows[:2])


def test_t7_no_forecast_reasons_pass_through(env):
    """Powody braku prognozy (plan k3): slope, weak_fit (no_trend) i target_reached – bez liczby dni; w wyniku narzędzia
    nie ma słowa „awaria” (zasada 8 – brzmienie w szablonach k4)."""
    import json

    admin = env["admin"]
    rows = [("2026-11-10", "no_trend", "slope"), ("2026-11-11", "no_trend", "weak_fit"), ("2026-11-12", "target_reached", None)]
    try:
        for day, status, reason in rows:
            admin.execute("INSERT INTO trend_daily (local_day, device_id, metric, target, day_median, eval_minutes, status, reason, "
                          "config_version) VALUES (%s, %s, 'vibration', 4.5, 4.6, 900, %s, %s, 'test')",
                          (day, PUMP, status, reason))
        r = call(env, "pump_condition", now=datetime(2026, 11, 12, 12, 0, tzinfo=TZ), device=PUMP, history_days=3)
        assert [(x["local_day"], x["status"], x["reason"]) for x in r.rows] == rows
        assert all(x["days_to_target"] is None for x in r.rows)
        assert r.summary["trend"]["status"] == "target_reached" and r.status == "ok"
        assert "awari" not in json.dumps(r.__dict__, default=str, ensure_ascii=False).lower()
    finally:
        admin.execute("DELETE FROM trend_daily WHERE device_id = %s AND local_day BETWEEN '2026-11-10' AND '2026-11-12'", (PUMP,))


def test_t7_without_trend_rows(env):
    r = call(env, "pump_condition", now=datetime(2026, 11, 1, 12, 0, tzinfo=TZ), device=PUMP)
    assert r.status == "no_trend_data" and r.summary["trend"] is None and r.summary["vibration_mm_s"] is None


# --- T8 measurement_stats ------------------------------------------------------------------------------------------------------

def test_t8_pump_max_yesterday_with_time(env):                                    # Q14, L1
    r = call(env, "measurement_stats", device=PUMP, metric="bearing_temperature", agg="max", period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "measurement_raw", device=PUMP, metric="bearing_temperature", **{"from": lo, "to": hi})
    assert r.summary["max"] == pytest.approx(e["max"]) and r.summary["min"] == pytest.approx(e["min"])
    assert close(r.summary["avg"], e["avg"]) and r.summary["samples"] == e["samples"]
    assert datetime.fromisoformat(r.summary["at_max"]) == e["at_max"]
    assert r.summary["resolution"] == "minute" and r.meta["source_table"] == "pump_1m"


def test_t8_last_24_hours_uses_hours_and_edges(env):                              # Q15
    r = call(env, "measurement_stats", device="finder_7m24_1", metric="voltage", agg="min",
             period={"kind": "last_n_hours", "n": 24})
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, "last_n_hours"))
    (e,) = ref(env, "measurement_raw", device="finder_7m24_1", metric="voltage", **{"from": first, "to": last})
    assert r.summary["resolution"] == "hour" and "energy_1h" in r.meta["source_table"]
    assert r.summary["min"] == pytest.approx(e["min"]) and r.summary["max"] == pytest.approx(e["max"])
    assert close(r.summary["avg"], e["avg"]) and r.summary["samples"] == e["samples"]
    assert datetime.fromisoformat(r.summary["at_min"]) == e["at_min"]
    assert datetime.fromisoformat(r.summary["at_max"]) == e["at_max"]
    assert r.meta["sources"] == ["real"]


def test_t8_group_by_day(env):                                                    # L2
    r = call(env, "measurement_stats", device="sim_mieszalnik", metric="voltage", period={"kind": "this_week"}, group_by="day")
    lo, hi = span(r)
    first, last, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, "this_week"))
    expected = ref(env, "measurement_by_local_day", device="sim_mieszalnik", metric="voltage", **{"from": first, "to": last})
    assert [row["key"] for row in r.rows] == [e["day"].isoformat() for e in expected] == ["2026-11-30", "2026-12-01", "2026-12-02"]
    for row, e in zip(r.rows, expected):
        assert row["min"] == pytest.approx(e["min"]) and row["max"] == pytest.approx(e["max"]) and close(row["avg"], e["avg"])


@pytest.mark.parametrize("metric,low,high", [("voltage", 207.0, 253.0), ("frequency", 49.8, 50.2)])
def test_t8_outside_band(env, metric, low, high):                                 # L7
    r = call(env, "measurement_stats", device="finder_7m24_1", metric=metric, agg="outside_band", period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "minutes_outside_band", device="finder_7m24_1", metric=metric, low=low, high=high, **{"from": lo, "to": hi})
    assert r.summary["data_minutes"] == e["data_minutes"] == 1440
    assert r.summary["outside_minutes"] == e["outside_minutes"] > 0
    assert r.summary["band"]["low"] == pytest.approx(low) and r.summary["band"]["high"] == pytest.approx(high)


def test_t8_reactive_energy_sum(env):                                              # L6
    r = call(env, "measurement_stats", device="finder_7m24_1", metric="reactive_energy", agg="sum", period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "reactive_integral", device="finder_7m24_1", poll=1.0, **{"from": lo, "to": hi})
    assert close(r.summary["sum_pos_varh"], e["pos_varh"]) and close(r.summary["sum_neg_varh"], e["neg_varh"])


def test_t8_compare_previous(env):                                                # L5
    r = call(env, "measurement_stats", device="sim_mieszalnik", metric="active_power", agg="avg", compare="previous",
             period={"kind": "last_n_days", "n": 1})
    lo, hi = span(r)
    prev = r.meta["previous"]["period"]
    p_lo, p_hi = datetime.fromisoformat(prev["from"]), datetime.fromisoformat(prev["to"])
    f1, l1, _ = tbase.full_minutes(tbase.periods.Range(lo, hi, "x"))
    f0, l0, _ = tbase.full_minutes(tbase.periods.Range(p_lo, p_hi, "x"))
    (now_e,) = ref(env, "measurement_raw", device="sim_mieszalnik", metric="active_power", **{"from": f1, "to": l1})
    (prev_e,) = ref(env, "measurement_raw", device="sim_mieszalnik", metric="active_power", **{"from": f0, "to": l0})
    assert close(r.summary["avg"], now_e["avg"])
    assert abs(r.summary["diff_avg_pct"] - (now_e["avg"] - prev_e["avg"]) / prev_e["avg"] * 100) < 0.01


def test_t8_now_and_stale_now(env):
    r = call(env, "measurement_stats", device="finder_7m24_1", metric="active_power", period={"kind": "now"})
    assert r.summary["value"] == 100 and r.summary["age_s"] == pytest.approx(3)
    stale = call(env, "measurement_stats", device="finder_7m24_1", metric="voltage", period={"kind": "now"})
    assert stale.status == "no_data" and stale.summary["value"] is None                    # ostatnie napięcie o 9:00


def test_t8_all_devices_and_limits(env):
    r = call(env, "measurement_stats", device="all", metric="active_power", period={"kind": "yesterday"})
    assert {row["device"] for row in r.rows} == set(METERS)
    finder = next(row for row in r.rows if row["device"] == "finder_7m24_1")
    assert finder["samples"] > 0
    with pytest.raises(ToolError):
        call(env, "measurement_stats", device="all", metric="active_power", period={"kind": "yesterday"}, group_by="day")
    with pytest.raises(PeriodTooLong):
        call(env, "measurement_stats", device="sim_mieszalnik", metric="voltage", group_by="hour",
             period={"kind": "range", "from": "2026-10-25", "to": "2026-11-30"})


# --- T9 data_quality -----------------------------------------------------------------------------------------------------------

def test_t9_yesterday_finder_matches_reference(env):                              # Q16
    r = call(env, "data_quality", device="finder_7m24_1", period={"kind": "yesterday"})
    lo, hi = span(r)
    (e,) = ref(env, "data_quality_minutes", device="finder_7m24_1", **{"from": lo, "to": hi})
    (codes,) = ref(env, "meter_error_codes", device="finder_7m24_1", **{"from": lo, "to": hi})
    (w,) = ref(env, "data_windows_in_period", **{"from": lo, "to": hi})
    row = r.rows[0]
    assert row["meter_error_s"] == e["meter_error_s"] == 2400 and row["gap_s"] == e["gap_s"]
    assert row["no_data_minutes"] == e["no_data_minutes"] == 40
    b = r.summary["breakdown"]["finder_7m24_1"]
    assert b["error_codes"] == [{"code": 5, "samples": codes["code5_samples"]}] and b["error_count_increase"] == 3
    assert b["max_data_age_ms"] == pytest.approx(1000 + 2390)
    assert r.summary["breakdown"]["plc_link"]["bad_samples"] == codes["link_bad_samples"] == 30
    assert [ev["id"] for ev in r.summary["data_events"]] == (w["data_events"] or [])
    assert [x["id"] for x in r.summary["data_windows"]] == (w["windows"] or [])
    assert r.meta["source_table"] == "energy_state_1m, measurements"


def test_t9_long_period_uses_daily_rows_without_codes(env):                       # U2
    r = call(env, "data_quality", device="sim_pakowaczka", period={"kind": "range", "from": "2026-10-20", "to": "2026-11-30"})
    assert r.meta["source_table"] == "energy_daily" and r.summary["breakdown"] is None
    lo, hi = span(r)
    (e,) = ref(env, "data_quality_minutes", device="sim_pakowaczka", **{"from": lo, "to": hi})
    assert r.rows[0]["gap_s"] == pytest.approx(e["gap_s"]) == 90 * 60
    assert r.rows[0]["coverage"] < 1 and r.rows[0]["whole_days"] is True


def test_t9_long_period_does_not_touch_measurements(env, monkeypatch):            # U2
    from chat.tools import base as b

    seen = []
    orig = b.ToolContext.query

    def spy(self, sql, params=None):
        seen.append(sql)
        return orig(self, sql, params)

    monkeypatch.setattr(b.ToolContext, "query", spy)
    call(env, "data_quality", device="finder_7m24_1", period={"kind": "range", "from": "2026-10-20", "to": "2026-11-30"})
    assert seen and not any("measurements" in s for s in seen)


def test_t9_all_devices_includes_pump_coverage(env):
    r = call(env, "data_quality", period={"kind": "yesterday"})
    rows = {row["device"]: row for row in r.rows}
    assert set(rows) == {*METERS, PUMP}
    assert rows[PUMP]["coverage"] == pytest.approx(1.0) and rows[PUMP]["meter_error_s"] is None


# --- T10 csv_report ------------------------------------------------------------------------------------------------------------

def _parse_csv(text):
    assert text.startswith("\ufeff")
    lines = text[1:].split("\r\n")
    assert lines[-1] == ""
    return [line.split(";") for line in lines[:-1]]


def test_t10_energy_daily_all_november(env):                                      # Q17
    r = call(env, "csv_report", report="energy_daily", device="all", period={"kind": "month", "date": "2026-11"})
    table = _parse_csv(r.meta["csv"])
    header, body = table[0], table[1:]
    assert header[:5] == ["Doba", "Urządzenie", "Nazwa", "Energia [kWh]", "Koszt [zł]"]
    assert len(body) == 30 * 5 == r.summary["rows"] and len(r.rows) == 20
    assert body[0][0] == "01.11.2026" and {row[1] for row in body} == set(METERS)
    lo, hi = span(r)
    (q02,) = ref(env, "energy_device_period", devices=METERS, **{"from": lo, "to": hi})
    total = sum(float(row[4].replace(",", ".")) for row in body)
    assert close(total, q02["cost_zl"])
    assert [s["device"] for s in r.meta["skipped"]] == [PUMP]


def test_t10_other_reports(env):
    ev = call(env, "csv_report", report="events", device=PUMP, period={"kind": "last_n_days", "n": 30})
    assert len(_parse_csv(ev.meta["csv"])) == 1 + 3
    for row in _parse_csv(ev.meta["csv"])[1:]:                                       # słowniki po polsku (po powrocie)
        assert row[3] in ("maszyna", "dane") and row[5] in ("informacja", "ostrzeżenie", "alarm", "alarm krytyczny")
        assert row[4] in labels.EVENT_KIND_PL.values()
    st = call(env, "csv_report", report="state_periods", device="sim_pasteryzator", period={"kind": "yesterday"})
    assert _parse_csv(st.meta["csv"])[1][1].startswith("01.12.2026 00:00")
    assert {row[0] for row in _parse_csv(st.meta["csv"])[1:]} <= set(labels.STATE_PL.values())
    mh = call(env, "csv_report", report="measurement_hourly", device="finder_7m24_1", metric="voltage",
              period={"kind": "yesterday"})
    assert len(_parse_csv(mh.meta["csv"])) == 1 + 24
    pd = call(env, "csv_report", report="pump_daily", device=PUMP, period={"kind": "last_week"})
    body = _parse_csv(pd.meta["csv"])[1:]
    assert [row[0] for row in body] == ["28.11.2026", "29.11.2026"]                     # pomiary pompy od 28.11
    assert body[0][2] == "0" and "," not in body[0][2]                                    # sobota: pompa stoi (pn–pt)
    with pytest.raises(ToolError):
        call(env, "csv_report", report="pump_daily", device="sim_chlodnia", period={"kind": "last_week"})


# --- T11 energy_forecast -------------------------------------------------------------------------------------------------------

def test_t11_next_month_from_day_type_means(env):                                 # D15
    r = call(env, "energy_forecast", device="all", month="next")
    hist = ref(env, "daily_estimate_kwh", devices=METERS, **{"from": datetime(2026, 11, 4, tzinfo=TZ),
                                                            "to": datetime(2026, 12, 2, tzinfo=TZ)})
    assert len(hist) == 28 == r.meta["history"]["full_days"]
    cfg = env["cfg"]
    by_type = {}
    for h in hist:
        by_type.setdefault(cfg.day_type(h["local_day"]), []).append(h["kwh"])
    expected, d = 0.0, datetime(2027, 1, 1).date()
    while d < datetime(2027, 2, 1).date():
        vals = by_type[cfg.day_type(d)]
        expected += sum(vals) / len(vals)
        d += timedelta(days=1)
    assert close(r.summary["energy_kwh"], expected)
    price = sum(h["zl"] for h in hist) / sum(h["kwh"] for h in hist)
    assert close(r.summary["cost_zl"], expected * price)
    assert r.summary["energy_low_kwh"] <= r.summary["energy_kwh"] <= r.summary["energy_high_kwh"]
    assert r.summary["remaining_days_by_type"] == {"workday": 19, "saturday": 5, "sunday_holiday": 7}   # 1.01 i 6.01 święta
    assert r.summary["measured_kwh"] == 0 and r.period["from"].startswith("2027-01-01")


def test_t11_current_month_adds_measured(env):
    r = call(env, "energy_forecast", device="sim_chlodnia", month="current")
    assert r.summary["measured_kwh"] > 0 and r.summary["energy_kwh"] > r.summary["measured_kwh"]
    assert r.summary["price_provisional"] is True                                         # grudzień: stawki tymczasowe


def test_t11_too_few_days(env):
    r = call(env, "energy_forecast", now=datetime(2026, 11, 1, 12, 0, tzinfo=TZ), device="all", month="current")
    assert r.status == "too_few_days" and r.summary == {} and r.meta["history"]["full_days"] == 12


def test_t11_pump_has_no_energy(env):
    assert call(env, "energy_forecast", device=PUMP).status == "no_energy_measurement"
