"""Lista „E6 k8 – po powrocie”: wartości słownikowe w plikach CSV po polsku (chat/labels.py) – bez bazy.

Raport T10 (tools/reports.py) i pełna tabela odpowiedzi (csvtable.tool_table) zamieniają stan, typ dnia, poziom, kategorię,
rodzaj i źródło na polskie nazwy z tego samego słownika co szablony odpowiedzi; nazwy rodzajów zdarzeń = pulpit „Alarmy”.
"""
from __future__ import annotations

import ast
import re

import pytest

from chat import csvtable, labels, render
from chat.tools.reports import to_csv
from dbtools import REPO


@pytest.mark.parametrize("column, value, expected", [
    ("day_type", "workday", "dzień roboczy"), ("day_type", "saturday", "sobota"),
    ("day_type", "sunday_holiday", "niedziela lub święto"),
    ("state", "run", "praca"), ("state", "idle", "bieg jałowy"), ("state", "off", "postój"), ("state", "no_data", "brak danych"),
    ("severity", "warning", "ostrzeżenie"), ("severity", "critical", "alarm krytyczny"),
    ("worst_open_severity", "none", "bez otwartych zdarzeń"), ("category", "data", "dane"),
    ("kind", "plc_offline", "PLC offline"), ("kind", "trend", "Trend drgań do progu"), ("kind", "pump", "pompa"),
    ("kind", "energy_meter", "licznik energii"), ("source", "sim", "symulacja"), ("source", "real", "rzeczywiste"),
    ("zone", "peak", "szczyt"), ("shift", "", "poza zmianą"),
])
def test_value_text(column, value, expected):
    assert labels.value_text(column, value) == expected


@pytest.mark.parametrize("column, value", [("state", "nowy_stan"), ("kind", "inny"), ("name", "workday"), ("state", None),
                                           ("energy_kwh", 1.5), ("message", "run")])
def test_unknown_values_and_other_columns_stay_unchanged(column, value):
    assert labels.value_text(column, value) == value


def test_group_key_translated_by_group_by():
    assert labels.value_text("key", "idle", "state") == "bieg jałowy"
    assert labels.value_text("key", "offpeak", "zone") == "poza szczytem"
    assert labels.value_text("key", "", "shift") == "poza zmianą"
    assert labels.value_text("key", "2026-12-01", "day") == "2026-12-01"            # doba – bez słownika
    assert labels.value_text("key", "run", None) == "run"


def test_full_answer_table_csv_has_polish_values():
    class Result:
        rows = [{"day": "2026-12-01", "day_type": "workday", "state": "idle", "severity": "warning", "category": "machine",
                 "kind": "vibration", "source": "sim", "energy_kwh": 1.5},
                {"day": "2026-12-05", "day_type": "saturday", "state": "run", "severity": "critical", "category": "data",
                 "kind": "meter_errors", "source": "real", "energy_kwh": 2}]
        meta, summary = {}, {}

    headers, rows = csvtable.tool_table(Result(), {"tool": "x", "args": {}})
    text = to_csv(headers, rows)
    assert "workday" not in text and "idle" not in text and "warning" not in text and "vibration" not in text
    lines = text.lstrip("\ufeff").split("\r\n")
    assert lines[1] == "01.12.2026;dzień roboczy;bieg jałowy;ostrzeżenie;maszyna;Drgania łożyska;symulacja;1,5"
    assert lines[2] == "05.12.2026;sobota;praca;alarm krytyczny;dane;Błędy licznika;rzeczywiste;2"


def test_group_key_column_in_full_table():
    class Result:
        rows = [{"key": "peak", "energy_kwh": 1.0, "cost_zl": 0.5}, {"key": "offpeak", "energy_kwh": 2.0, "cost_zl": 0.7}]
        meta, summary = {}, {}

    headers, rows = csvtable.tool_table(Result(), {"tool": "energy_summary", "args": {"group_by": "zone"}})
    assert headers[0] == "Strefa" and [r[0] for r in rows] == ["szczyt", "poza szczytem"]


def test_templates_and_csv_share_one_dictionary():
    for name in ("STATE_PL", "ZONE_PL", "DAY_TYPE_PL", "SEVERITY_PL", "CATEGORY_PL", "LEVEL_PL"):
        assert getattr(render, name) is getattr(labels, name)


def _dict_literal(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} nie ma w {path}")


def test_event_kind_names_match_the_alarms_dashboard_and_the_schema():
    assert labels.EVENT_KIND_PL == _dict_literal(REPO / "grafana" / "generate.py", "KIND_PL")
    sql = (REPO / "db" / "migrations" / "019_condition.sql").read_text(encoding="utf-8")
    check = re.search(r"kind\s+TEXT\s+NOT NULL CHECK \(kind IN \(([^)]*)\)\)", sql).group(1)
    assert set(re.findall(r"'(\w+)'", check)) == set(labels.EVENT_KIND_PL)
    assert not set(labels.EVENT_KIND_PL) & set(labels.DEVICE_KIND_PL)


def test_every_device_kind_in_config_has_a_name():
    import yaml

    devices = yaml.safe_load((REPO / "config" / "devices.yaml").read_text(encoding="utf-8"))
    kinds = set()

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("kind"), str) and "id" in node:
                kinds.add(node["kind"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(devices)
    assert kinds and kinds <= set(labels.DEVICE_KIND_PL)
