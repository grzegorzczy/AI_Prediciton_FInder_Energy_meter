"""k4: harness (tests/chat_harness.py) bez bazy – zielony wynik na atrapie nie może być pusty: zła liczba, złe urządzenie, brak
frazy i zakazane słowo muszą dać „NIE”."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import chat_harness as H
import samples

from chat.llm.fake import FakeProvider
from chat.router import Router

NOW = datetime(2026, 12, 2, 10, 17, 30, tzinfo=ZoneInfo("Europe/Warsaw"))
Q = {"id": "Q01", "section": "questions", "question": "Ile energii zużył wczoraj pasteryzator?", "counts_for_criterion": True,
     "tool": "energy_summary", "device": "sim_pasteryzator", "period": "yesterday",
     "fake": {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}},
     "check": {"ref": "energy_device_period", "params": {"devices": ["sim_pasteryzator"], "from": "@period.from",
                                                         "to": "@period.to"},
               "pairs": [["summary.energy_kwh", "energy_kwh"], ["summary.cost_zl", "cost_zl"]],
               "shown": [["summary.energy_kwh", "kwh"]], "must_contain": ["(SYMULACJA)"]}}


class RefConn:
    def __init__(self, row):
        self.row = row
        self.params = []

    def execute(self, sql, params):
        self.params.append(params)
        return self

    def fetchall(self):
        return [self.row]


def run(cfg, q=Q, call=None, row=None, result=None):
    provider = FakeProvider({q["question"]: call or H.fake_call(q)})
    router = Router(cfg, provider, lambda c, now: result or samples.energy_summary())
    conn = RefConn(row or {"energy_kwh": samples.ENERGY_KWH, "cost_zl": samples.COST_ZL})
    return H.Harness(cfg, router, conn, NOW).run_one(q), conn


def test_matching_reference_passes_and_gets_period_in_same_instant(cfg):
    r, conn = run(cfg)
    assert r.passed and r.c is True, r.line()
    p = conn.params[0]
    assert p["now"] == NOW and p["from"] == datetime.fromisoformat(samples.DAY["from"])
    assert p["devices"] == ["sim_pasteryzator"]


def test_number_off_by_more_than_tolerance_fails(cfg):
    r, _ = run(cfg, row={"energy_kwh": samples.ENERGY_KWH * 1.002, "cost_zl": samples.COST_ZL})
    assert not r.passed and r.c is False and any("summary.energy_kwh" in p for p in r.problems)
    ok, _ = run(cfg, row={"energy_kwh": samples.ENERGY_KWH * 1.0009, "cost_zl": samples.COST_ZL})
    assert ok.passed                                              # 0,1 % tolerancji


def test_wrong_device_or_period_kind_fails_b(cfg):
    r, _ = run(cfg, call={"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "today"}}})
    assert not r.b and any("okres today" in p for p in r.problems)
    r, _ = run(cfg, call={"tool": "ranking", "args": {"measure": "energy", "period": {"kind": "yesterday"}}})
    assert not r.a and not r.passed


def test_missing_phrase_and_forbidden_wording_fail_d(cfg):
    q = {**Q, "check": {**Q["check"], "must_contain": ["nie ma takiej frazy"]}}
    r, _ = run(cfg, q=q)
    assert r.d is False and not r.passed
    q = {**Q, "check": {**Q["check"], "must_not_contain": ["kWh"]}}
    r, _ = run(cfg, q=q)
    assert r.d is False


def test_resolve_paths():
    r = samples.data_quality()
    first = r.rows[0]
    assert H.resolve(r, f"rows.#device={first['device']}.meter_error_s") == first["meter_error_s"]
    assert H.resolve(r, "period.from") == r.period["from"]
    assert H.resolve(r, "summary.data_windows[].id") == [1] and H.resolve(r, "summary.data_events[].id") == []
    csv = samples.csv_report()
    csv.meta["csv"] = "\ufeffDoba;Urządzenie;Koszt [zł]\r\n01.11.2026;a;1,50\r\n01.11.2026;b;2,25\r\n"
    assert H.resolve(csv, "csvsum:Koszt [zł]") == 3.75


def test_fake_script_and_criterion_count():
    qs = H.load_questions()
    script = H.fake_script(qs)
    assert script["Jaka będzie jutro pogoda we Wrocławiu?"] == {"tool": "out_of_scope", "args": {"reason": "off_topic"}}
    main = [q for q in qs if q["section"] == "questions"]
    assert [q["id"] for q in main] == [f"Q{i:02d}" for i in range(1, 21)] and all(q["counts_for_criterion"] for q in main)
    assert [q["id"] for q in qs if q["section"] == "reserve"] == ["R1", "R2", "R3", "R4", "R5"]
    variants = [q["id"] for q in qs if q["section"] == "variants"]
    assert variants == [f"Q{i:02d}{s}" for i in range(1, 21) for s in "ab"]


def test_equivalent_period_passes_b_with_note(cfg):
    # model: „wczoraj” jako days_ago 1 – ten sam zakres co yesterday; (b) zaliczone, w uwagach widać, że nie wprost
    r, _ = run(cfg, call={"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "days_ago", "n": 1}}})
    assert r.b and r.passed and r.notes == ["okres days_ago = yesterday (ten sam zakres)"]
    r, _ = run(cfg, call={"tool": "energy_summary", "args": {"device": "sim_pasteryzator", "period": {"kind": "days_ago", "n": 2}}})
    assert not r.b


def test_q20_guessed_device_counts_only_when_code_asked(cfg):
    q = {**Q, "id": "Q20", "question": "Ile prądu zużyła maszyna w zeszłym tygodniu?", "tool": ["energy_summary", "clarify"],
         "device": None, "period": "last_week", "fake": {"period": {"kind": "last_week"}}, "choose": "Mieszalnik",
         "check": {"must_contain": ["kWh"]}}
    guessed = {"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": {"kind": "last_week"}}}
    r, _ = run(cfg, q=q, call=guessed)                             # pytanie nie wymienia maszyny → kod dopytuje (D4)
    assert r.b and r.passed and r.notes == ["model podał sim_mieszalnik, dopytał kod"], r.line()
    r, _ = run(cfg, q=q)                                           # bez urządzenia – dopytanie wprost
    assert r.passed and not r.notes
