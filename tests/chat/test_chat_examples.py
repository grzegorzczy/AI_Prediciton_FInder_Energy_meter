"""E6-k1 review (U1, U2): przykłady few-shot nie uczą zgadywania urządzenia i nie przeciekają do pytań testowych.

Pytania testowe: tests/bench/questions.yaml (pomiar, D13), od k4 także tests/chat_questions.yaml. Przykład równy albo bardzo
podobny do pytania z egzaminu zawyżyłby trafność (kryterium 17/20) – model odtworzyłby gotowe wywołanie.
"""
from __future__ import annotations

import difflib

import pytest
import yaml

from chat import catalog
from chat.aliases import normalize
from dbtools import REPO

QUESTION_FILES = (REPO / "tests" / "bench" / "questions.yaml", REPO / "tests" / "chat_questions.yaml")
MAX_RATIO = 0.75          # podobieństwo znakowe po normalizacji (najwyższe w obecnych przykładach: 0,66; stare Q01: 1,00)
MAX_JACCARD = 0.5         # wspólne słowa / wszystkie słowa („Ile energii zużył wczoraj mieszalnik?” vs Q01: 0,67)
CONTROL = {"clarify", "out_of_scope"}


def _test_questions() -> list[dict]:
    out = []
    for path in QUESTION_FILES:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        for section in data.values():
            if isinstance(section, list):
                out.extend(q for q in section if isinstance(q, dict) and isinstance(q.get("question"), str))
    return out


def _similar(a: str, b: str) -> tuple[float, float]:
    a, b = normalize(a), normalize(b)
    wa, wb = set(a.split()), set(b.split())
    return difflib.SequenceMatcher(None, a, b).ratio(), len(wa & wb) / len(wa | wb)


def _device_id(fragment, devices: dict) -> str | None:
    """Urządzenie w bench/questions.yaml to fragment nazwy z devices.yaml (zasada 3), w chat_questions.yaml – id urządzenia
    (jak w tests/chat/test_tools_db.py); do tego "all" albo null."""
    if fragment in (None, "all") or fragment in devices:
        return fragment
    hits = [d.id for d in devices.values() if str(fragment).lower() in d.name.lower()]
    assert len(hits) == 1, (fragment, hits)
    return hits[0]


def _as_list(x) -> list:
    return list(x) if isinstance(x, list) else [x]


def test_question_files_are_found():
    assert len(_test_questions()) >= 25                           # Q01–Q20, R1–R5 (i reszta trybów pomiaru)
    for path in QUESTION_FILES:                                   # każdy plik daje pytania z oczekiwanym wywołaniem
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        with_tool = [q for section in data.values() if isinstance(section, list) for q in section
                     if isinstance(q, dict) and "tool" in q]
        assert len(with_tool) >= 25, path


def test_no_example_equals_or_resembles_a_test_question(cfg):
    for ex in cfg.examples:
        for q in _test_questions():
            ratio, jaccard = _similar(ex["question"], q["question"])
            assert normalize(ex["question"]) != normalize(q["question"]), (ex["question"], q.get("id"))
            assert ratio < MAX_RATIO and jaccard < MAX_JACCARD, (ex["question"], q.get("id"), round(ratio, 2),
                                                                  round(jaccard, 2))


def test_no_example_repeats_the_expected_call_of_a_test_question(cfg):
    # ta sama trójka (narzędzie, urządzenie, rodzaj okresu) co pytanie z egzaminu = gotowa odpowiedź pod innymi słowami;
    # opcje sterujące (out_of_scope, clarify) nie mają urządzenia ani okresu – je sprawdza tylko podobieństwo tekstu
    expected = set()
    for q in _test_questions():
        if "tool" not in q:
            continue
        for tool in _as_list(q["tool"]):
            for dev in _as_list(q.get("device")):
                for kind in _as_list(q.get("period")):
                    expected.add((tool, _device_id(dev, cfg.devices), kind))
    for ex in cfg.examples:
        call = ex["call"]
        if call["tool"] in CONTROL:
            continue
        period = call["args"].get("period")
        key = (call["tool"], call["args"].get("device"), period["kind"] if period else None)
        assert key not in expected, (ex["question"], key)


def test_example_device_comes_from_the_question(cfg):
    # U1: urządzenie w wywołaniu = wymienione w pytaniu; bez urządzenia w pytaniu → wywołanie bez device (kod dopyta)
    for ex in cfg.examples:
        if "device" not in ex["call"]["args"]:                    # narzędzie bez urządzenia (out_of_scope)
            continue
        dev = ex["call"]["args"]["device"]
        named = cfg.aliases.devices(ex["question"])
        if dev is None:
            assert named == [] and not cfg.aliases.mentions_all(ex["question"]), ex["question"]
        elif dev != "all":
            assert named == [dev], ex["question"]


def test_one_example_without_device_other_than_q20(cfg):
    # tylko narzędzia, w których device jest wymagany (brak = dopytanie); w events / data_quality None znaczy „wszystkie”
    without = [ex for ex in cfg.examples if catalog.missing(ex["call"]) == ["device"]]
    assert len(without) >= 1
    q20 = next(q["question"] for q in _test_questions() if q.get("id") == "Q20")
    assert all(normalize(ex["question"]) != normalize(q20) for ex in without)


@pytest.mark.parametrize("words, kind", [("w zeszłym tygodniu", "last_week"), ("przez ostatni tydzień", "last_n_days")])
def test_last_week_wording_u2(cfg, words, kind):
    # U2: „w zeszłym tygodniu” = tydzień kalendarzowy, „przez ostatni tydzień” = ostatnie 7 dni
    calls = [ex["call"] for ex in cfg.examples if words in ex["question"]]
    assert calls and all(c["args"]["period"]["kind"] == kind for c in calls)
    assert all(c["args"]["period"].get("n") == 7 for c in calls if kind == "last_n_days")
    assert not any("w ostatnim tygodniu" in ex["question"] for ex in cfg.examples if
                   ex["call"]["args"].get("period", {}) and ex["call"]["args"]["period"]["kind"] == "last_week")
