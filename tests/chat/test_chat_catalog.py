"""E6-k1: katalog narzędzi (D3 + luki L1–L10, uwaga U1) – schemat, wartości domyślne, walidacja wywołań, zgodność z pomiarem."""
from __future__ import annotations

import json

import pytest

from chat import catalog
from chat.catalog import METRICS, TOOLS, missing, prompt_text, response_schema, validate
from chat.errors import CallError
from dbtools import REPO

BENCH_CATALOG = REPO / "tests" / "bench" / "tools_catalog.json"


def test_tool_names_match_the_frozen_measurement_catalog():
    bench = json.loads(BENCH_CATALOG.read_text(encoding="utf-8"))
    assert [t["name"] for t in bench["tools"]] == catalog.tool_names()
    assert [t["id"] for t in bench["tools"]] == [t.id for t in TOOLS]
    # rok (E6 po powrocie) dopisany na końcu – migawka pomiaru z 6.12 zostaje bez zmian
    assert bench["period_kinds"] + ["this_year", "last_year", "year"] == list(catalog.PERIOD_KINDS)


def test_catalog_has_t1_to_t11_and_three_control_options():
    assert [t.id for t in TOOLS] == [f"T{i}" for i in range(1, 12)] + ["sql", "clarify", "out_of_scope"]


def test_gaps_are_in_the_catalog():
    t1, t8, t10 = (catalog.TOOL_BY_NAME[n] for n in ("energy_summary", "measurement_stats", "csv_report"))
    assert "hour" in t1.param("group_by").choices                                    # L3
    assert set(t8.param("group_by").choices) == {"none", "hour", "day"}             # L2
    assert t8.param("compare").choices == ("none", "previous")                      # L5
    assert "reactive_energy" in METRICS and METRICS["reactive_energy"].aggs == ("sum",)   # L6
    assert "outside_band" in METRICS["voltage"].aggs and "outside_band" in METRICS["frequency"].aggs   # L7
    assert "reactive_ratio" in METRICS                                              # L7
    assert "measurement_hourly" in t10.param("report").choices                      # L2
    assert "calendar" not in catalog.TOOL_BY_NAME                                   # L9: bez T12


# parametry, dla których None jest świadomą wartością domyślną („bez filtra” / „bez historii” / „tylko dla raportu godzinowego”)
NONE_DEFAULTS = {("state_periods", "state"), ("events", "min_severity"), ("pump_condition", "history_days"),
                 ("csv_report", "metric")}


def test_every_optional_param_has_a_default_u1():
    for t in TOOLS:
        for p in t.params:
            if p.needed or p.type in ("device", "period"):
                continue
            assert p.default is not None or (t.name, p.name) in NONE_DEFAULTS, (t.name, p.name)
            if p.type == "enum" and p.default is not None:
                assert p.default in p.choices, (t.name, p.name)


def test_validate_fills_defaults_u1():
    call = validate({"tool": "measurement_stats", "args": {"device": "x", "metric": "voltage", "period": {"kind": "today"}}})
    assert call["args"] == {"device": "x", "metric": "voltage", "period": {"kind": "today"}, "agg": "all", "group_by": "none",
                            "compare": "none"}
    t1 = validate({"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "yesterday"}}})
    assert t1["args"]["group_by"] == "none" and t1["args"]["compare"] == "none"
    assert validate({"tool": "ranking", "args": {"period": {"kind": "last_week"}}})["args"]["top_n"] == 5
    assert validate({"tool": "sql", "args": {}}) == {"tool": "sql", "args": {}}
    assert validate({"tool": "out_of_scope"})["args"] == {"reason": "off_topic"}


def test_missing_device_or_period_is_a_question_not_an_error():
    call = validate({"tool": "energy_summary", "args": {"period": {"kind": "last_week"}}})      # Q20
    assert missing(call) == ["device"]
    assert missing(validate({"tool": "measurement_stats", "args": {"device": None}})) == ["device", "metric", "period"]
    assert missing(validate({"tool": "events", "args": {}})) == []
    assert missing(validate({"tool": "clarify", "args": {"question": "Które urządzenie?"}})) == []


def test_events_without_period_means_open_now():
    assert validate({"tool": "events", "args": {}})["args"]["open_only"] is True
    assert validate({"tool": "events", "args": {"period": {"kind": "last_week"}}})["args"]["open_only"] is False


@pytest.mark.parametrize("call, msg", [
    ({"tool": "weather", "args": {}}, "nieznane narzędzie"),
    ({"tool": "energy_summary", "args": {"device": "all", "colour": "red"}}, "nieznane parametry"),
    ({"tool": "energy_summary", "args": {"group_by": "week"}}, "spoza listy"),
    ({"tool": "energy_summary", "args": {"period": {"kind": "fortnight"}}}, "nieznany rodzaj okresu"),
    ({"tool": "energy_summary", "args": {"period": {"kind": "last_n_days"}}}, "wymaga pola 'n'"),
    ({"tool": "energy_summary", "args": {"period": {"kind": "last_n_days", "n": 0}}}, "1–3660"),
    ({"tool": "energy_summary", "args": {"period": {"kind": "last_n_days", "n": 10**9}}}, "1–3660"),          # W2
    ({"tool": ["energy_summary"], "args": {}}, "nieznane narzędzie"),                                         # W1
    ({"tool": "measurement_stats", "args": {"metric": {"a": 1}}}, "nieznana wielkość"),                       # W1
    ({"tool": "energy_summary", "args": {"group_by": ["day"]}}, "spoza listy"),                               # W1
    ({"tool": "energy_summary", "args": []}, "args musi być obiektem"),                                       # C8
    ({"tool": "energy_summary", "args": {"period": {"kind": "day", "date": 20261201}}}, "tekstem daty"),
    ({"tool": "energy_summary", "args": {"period": {"kind": "today", "week": 2}}}, "nieznane pola okresu"),
    ({"tool": "energy_summary", "args": {"period": "yesterday"}}, "obiektem"),
    ({"tool": "ranking", "args": {"top_n": 50}}, "poza zakresem"),
    ({"tool": "ranking", "args": {"top_n": True}}, "całkowita"),
    ({"tool": "events", "args": {"open_only": "yes"}}, "true albo false"),
    ({"tool": "measurement_stats", "args": {"metric": "humidity"}}, "nieznana wielkość"),
    ({"tool": "measurement_stats", "args": {"metric": "reactive_energy"}}, "agg 'all' niedostępne"),       # L6: tylko sum
    ({"tool": "measurement_stats", "args": {"metric": "current", "agg": "outside_band"}}, "niedostępne"),  # L7: U i f
    ({"tool": "measurement_stats", "args": {"metric": "voltage", "period": {"kind": "now"}, "group_by": "hour"}}, "teraz"),
    ({"tool": "csv_report", "args": {"report": "measurement_hourly"}}, "wymaga wielkości"),
    ({"tool": "csv_report", "args": {"report": "energy_daily", "metric": "voltage"}}, "tylko dla measurement_hourly"),
    ({"tool": "pump_condition", "args": {"device": "all"}}, "jednej pompy"),
    ({"tool": "clarify", "args": {"options": ["a"]}}, "brak pytania"),
    ({"tool": "clarify", "args": {"question": "?", "options": "a"}}, "lista tekstów"),
    ("energy_summary", "postać"),
    ({"tool": "energy_summary", "args": [], "extra": 1}, "postać"),
])
def test_validate_rejects_calls_outside_the_catalog(call, msg):
    with pytest.raises(CallError, match=msg):
        validate(call)


def test_validate_checks_devices_and_their_metrics(cfg):
    refs = cfg.device_refs()
    pump = next(d.id for d in cfg.devices.values() if d.kind == "pump")
    meter = next(d.id for d in cfg.devices.values() if d.kind == "energy_meter")
    sim_meter = next(d.id for d in cfg.devices.values() if d.kind == "energy_meter" and d.source == "sim")
    validate({"tool": "pump_condition", "args": {"device": pump}}, refs)
    with pytest.raises(CallError, match="nie jest pompą"):
        validate({"tool": "pump_condition", "args": {"device": meter}}, refs)
    with pytest.raises(CallError, match="nieznane urządzenie"):
        validate({"tool": "device_status", "args": {"device": "pompa_x"}}, refs)
    with pytest.raises(CallError, match="nie mierzy"):
        validate({"tool": "measurement_stats", "args": {"device": pump, "metric": "voltage"}}, refs)
    with pytest.raises(CallError, match="nie mierzy"):                       # symulator nie publikuje częstotliwości
        validate({"tool": "measurement_stats", "args": {"device": sim_meter, "metric": "frequency"}}, refs)
    validate({"tool": "measurement_stats", "args": {"device": "all", "metric": "voltage"}}, refs)


def test_loose_schema_is_the_measured_one():
    s = response_schema()
    assert s["required"] == ["tool", "args"] and s["properties"]["args"] == {"type": "object"}
    assert s["properties"]["tool"]["enum"] == catalog.tool_names()


def test_strict_schema_has_one_variant_per_tool_without_extra_args():
    s = response_schema(strict=True)
    assert [v["properties"]["tool"]["const"] for v in s["anyOf"]] == catalog.tool_names()
    for v in s["anyOf"]:
        assert v["properties"]["args"]["additionalProperties"] is False
        assert "required" not in v["properties"]["args"]                     # U1: każdy argument można pominąć
    t8 = next(v for v in s["anyOf"] if v["properties"]["tool"]["const"] == "measurement_stats")
    assert t8["properties"]["args"]["properties"]["agg"]["enum"] == list(catalog.AGGS)
    json.dumps(s)


def test_prompt_text_is_short_and_shows_defaults():
    text = prompt_text()
    for t in TOOLS:
        assert f"- {t.name}:" in text
    assert "group_by: none|hour|day|shift|state|zone|component [default none]" in text
    assert "top_n (integer) [default 5]" in text
    for name in METRICS:
        assert name in text
    # U1: krótkie opisy (prefiks liczony raz); k4b (review k4): +15 linii okresów D2 i ostrzejsze opisy T2, T3, T4, T5, T7
    assert len(text) < 4800, len(text)
    assert "last_n_days n=7" in text and "w zeszłym" in text                 # U2 (review k1)
    for word in ("przewidywanie awarii", "prediction of failure", "failure prediction"):
        assert word not in text.lower()                                      # zasada 8


def test_examples_cover_t8_and_omit_defaults(cfg):
    calls = [ex["call"] for ex in cfg.examples]
    t8 = [c for c in calls if c["tool"] == "measurement_stats"]
    assert len(t8) >= 4
    aggs = {c["args"]["agg"] for c in t8}
    assert {"max", "outside_band", "sum"} <= aggs                            # L1, L7, L6
    assert any(c["args"]["group_by"] != "none" for c in t8)                  # L2
    assert any(c["args"]["compare"] == "previous" for c in t8)               # L5
    for ex in cfg.examples:                                                  # U1: przykłady bez wartości domyślnych
        tool = catalog.TOOL_BY_NAME[ex["raw"]["tool"]]
        for name, value in (ex["raw"].get("args") or {}).items():
            assert value != tool.param(name).default or tool.param(name).needed, (ex["question"], name)


def test_null_from_the_model_means_default_b1():
    t1 = validate({"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "today"}, "group_by": None,
                                                      "compare": None}})
    assert t1["args"]["group_by"] == "none" and t1["args"]["compare"] == "none"
    assert validate({"tool": "ranking", "args": {"top_n": None}})["args"]["top_n"] == 5
    assert validate({"tool": "out_of_scope", "args": {"reason": None}})["args"]["reason"] == "off_topic"
    assert validate({"tool": "csv_report", "args": {"device": None}})["args"]["device"] == "all"
    assert validate({"tool": "energy_forecast", "args": {"device": None, "month": None}})["args"] == {"device": "all",
                                                                                                    "month": "current"}
    assert validate({"tool": "measurement_stats", "args": {"metric": "voltage", "agg": None}})["args"]["agg"] == "all"
    assert validate({"tool": "energy_summary", "args": None})["args"]["group_by"] == "none"


def test_pump_has_only_run_and_off_states_l10(cfg):
    refs = cfg.device_refs()
    pump = next(d.id for d in cfg.devices.values() if d.kind == "pump")
    validate({"tool": "state_periods", "args": {"device": pump, "state": "run"}}, refs)
    with pytest.raises(CallError, match="L10"):
        validate({"tool": "state_periods", "args": {"device": pump, "state": "idle"}}, refs)


def test_pump_metric_names_match_the_simulator():
    import sys
    sys.path.insert(0, str(REPO / "services" / "simulator" / "src"))
    from simulator.samples import PUMP_METRICS
    assert {m.db_metric for m in METRICS.values() if "pump" in m.kinds} == {name for name, _ in PUMP_METRICS}


def test_events_canonical_form():
    # review k4b pkt 2: „wszystkie” = brak filtra, „teraz” = otwarte, przy otwartych bez okresu
    base = validate({"tool": "events", "args": {"open_only": True}})
    for args in ({"open_only": True, "period": {"kind": "now"}}, {"device": "all", "period": {"kind": "now"}},
                 {"device": "all"}, {"open_only": True, "period": {"kind": "yesterday"}}):
        assert validate({"tool": "events", "args": args}) == base, args
    in_period = validate({"tool": "events", "args": {"device": "all", "period": {"kind": "last_n_days", "n": 7}}})
    assert in_period["args"]["device"] is None and in_period["args"]["open_only"] is False


def test_year_periods_pass_validation_and_year_needs_a_date():
    for period in ({"kind": "this_year"}, {"kind": "last_year"}, {"kind": "year", "date": "2026"}):
        assert validate({"tool": "energy_summary", "args": {"device": "all", "period": period}})["args"]["period"] == period
    with pytest.raises(CallError, match="wymaga pola 'date'"):
        validate({"tool": "energy_summary", "args": {"device": "all", "period": {"kind": "year"}}})
    text = catalog.prompt_text()
    assert "- this_year:" in text and "- last_year:" in text and "- year date YYYY:" in text
