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

from chat import catalog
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
