"""E6 krok 1a (review 11.12): T7 w stanach, które pompa będzie miała po powrocie – Z BAZĄ, bez modelu.

(a) próg 4,5 mm/s przekroczony, Alarm krytyczny otwarty; (b) okres uczenia modelu po wymianie łożyska (D12 [b]).
Kształt danych jak na produkcji 11.12 (odczyt app_reader): jedno zdarzenie `vibration` eskalowane w `details.transitions`
(otwarte od października), `trend_daily` liczony na koniec doby (ostatni wiersz = wczoraj), zdarzenie trendu zamykane przy
Alarmie krytycznym, `model_unavailable` (kategoria `data`, `reason: window_open`) na czas okna nauki.
Każdy test wypisuje pełną kartę (`pytest -s`, linie „T7STATE …”) – tym samym plikiem zapisano odpowiedzi wersji k8.
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from tooldata import NOW, PUMP, TZ

from chat import catalog, render
from chat.tools import ToolContext, run

NORM = "ISO 10816-1 (ISO 20816-1), klasa I – maszyny do ok. 15 kW"
CRITICAL_AT = datetime(2026, 12, 2, 6, 40, tzinfo=TZ)
SWAP_AT = datetime(2026, 12, 2, 8, 5, tzinfo=TZ)


@pytest.fixture(scope="module")
def env(tools_db, cfg):
    _, admin, chat = tools_db
    return {"admin": admin, "chat": chat, "cfg": cfg}


def _event(admin, kind, severity, opened, closed, message, value, threshold, unit, details, category="machine"):
    admin.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, closed_at, value_worst, "
                  "threshold, unit, message, details, source, config_version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                  "%s, 'replay', 'test')", (PUMP, category, kind, severity, opened, closed or NOW, closed, value, threshold, unit,
                                            message, json.dumps(details)))


def _trend(admin, day, status, median, days=None, lower=None, upper=None, reason=None):
    admin.execute("DELETE FROM trend_daily WHERE device_id = %s AND local_day = %s", (PUMP, day))
    admin.execute("INSERT INTO trend_daily (local_day, device_id, metric, target, day_median, eval_minutes, window_days, "
                  "days_to_target, days_lower, days_upper, status, reason, config_version) VALUES (%s, %s, 'vibration', 4.5, %s, "
                  "930, 14, %s, %s, %s, %s, %s, 'test')", (day, PUMP, median, days, lower, upper, status, reason))


def set_state(admin, name: str) -> None:
    """Stan pompy w chwili NOW (2.12.2026 10:17). Każdy stan ustawia wszystko od nowa (zdarzenia, trend, oceny IF)."""
    admin.execute("DELETE FROM events WHERE device_id = %s", (PUMP,))
    admin.execute("DELETE FROM trend_daily WHERE device_id = %s AND local_day >= '2026-12-01'", (PUMP,))
    admin.execute("DELETE FROM anomaly_scores WHERE device_id = %s", (PUMP,))
    vib_transitions = [{"at": "2026-10-20T08:02:00+00:00", "value": 1.8, "severity": "warning"},
                       {"at": "2026-11-27T11:30:00+00:00", "value": 2.8, "severity": "alarm"},
                       {"at": CRITICAL_AT.isoformat(), "value": 4.5, "severity": "critical"}]
    critical = ("vibration", "critical", datetime(2026, 10, 20, 9, 2, tzinfo=TZ),
                f"Alarm krytyczny: Drgania łożyska (mediana 15 min pracy) 4,62 mm/s ≥ próg 4,5 mm/s ({NORM})", 4.62, 4.5, "mm/s",
                {"norm": NORM, "transitions": vib_transitions})
    trend_closed = ("trend", "alarm", datetime(2026, 11, 20, 0, 0, tzinfo=TZ),
                    "Alarm: szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s: 0,4 (od 0,0 do 1,4), stan na "
                    "2026-12-01", 0.4, 14, "d", {"close_reason": "threshold_exceeded"})
    anomaly = ("anomaly", "info", datetime(2026, 11, 23, 11, 8, tzinfo=TZ),
               "Informacja: odchylenie od stanu zdrowego (Isolation Forest) przez co najmniej 60 min pracy", -0.709, -0.636, None,
               {"model_version": "m1"})
    scores_until = datetime(2026, 12, 2, 10, 15, tzinfo=TZ) if name.startswith("a") else datetime(2026, 12, 1, 16, 0, tzinfo=TZ)
    admin.execute("INSERT INTO anomaly_scores (bucket, device_id, model_version, score, threshold, is_outside, features) "
                  "SELECT %s::timestamptz - k * INTERVAL '1 minute', %s, 'm1', -0.7, -0.6, true, '{}' FROM generate_series(1, 70) k",
                  (scores_until, PUMP))
    if name.startswith("a"):
        kind, sev, opened, msg, val, thr, unit, det = critical
        _event(admin, kind, sev, opened, None, msg, val, thr, unit, det)
        kind, sev, opened, msg, val, thr, unit, det = trend_closed
        _event(admin, kind, sev, opened, CRITICAL_AT, msg, val, thr, unit, det)
        kind, sev, opened, msg, val, thr, unit, det = anomaly
        _event(admin, kind, sev, opened, None, msg, val, thr, unit, det)
        if name == "a1":          # Alarm krytyczny w ciągu dnia; ostatni wiersz trendu z końca wczorajszej doby – jeszcze „ok”
            _trend(admin, "2026-12-01", "ok", 4.44, 0.4, 0.0, 1.4)
        else:                     # a2: następne obliczenie dobowe – mediana doby już ≥ próg
            _trend(admin, "2026-12-01", "target_reached", 4.55)
    else:                         # po wymianie łożyska 2.12 ok. 8:05: nowe okno nauki 2–15.12, ocena odchylenia od 16.12
        kind, sev, opened, msg, val, thr, unit, det = critical
        _event(admin, kind, sev, opened, datetime(2026, 12, 2, 8, 30, tzinfo=TZ), msg, val, thr, unit,
               {**det, "close_reason": "back_within_threshold"})
        _event(admin, "model_unavailable", "info", SWAP_AT, None,
               "Informacja: uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – okno nauki 02.12.2026–15.12.2026; "
               "ocena odchylenia od 16.12.2026, progi i trend działają dalej", None, None, None,
               {"model_version": "m2", "reason": "window_open", "train_from": "2026-12-02", "train_to": "2026-12-16"},
               category="data")
        _trend(admin, "2026-12-01", "target_reached", 4.55)                   # ostatnia doba starego łożyska
        if name == "b2":          # pierwsze obliczenie dobowe po wymianie: za mało dób pracy nowego łożyska
            _trend(admin, "2026-12-02", "no_trend", 1.21, reason="too_few_days")


def answer(env, name: str, **args):
    set_state(env["admin"], name)
    call = catalog.validate({"tool": "pump_condition", "args": {"device": PUMP, **args}}, env["cfg"].device_refs())
    result = run(ToolContext(env["chat"], env["cfg"], NOW), call)
    a = render.render(env["cfg"], result, call, model="atrapa modelu (test)", latency_s=1.0)
    text = a.full_text()
    print(f"\nT7STATE {name} | " + text.replace("\n", "\nT7STATE {0} | ".format(name)))
    return result, a, text


FORBIDDEN_DAYS = ("progu 4,5\u00a0mm/s: 0,", "progu 4,5\u00a0mm/s: -")


@pytest.mark.parametrize("name", ["a1", "a2"])
def test_t7_threshold_exceeded_with_open_critical_alarm(env, name):
    result, a, text = answer(env, name)
    assert result.summary["level"] == "critical"
    assert "alarm krytyczny" in a.text.lower()
    assert "przekroczony" in a.text and "2.12.2026 06:40" in a.text          # od kiedy – chwila przejścia w Alarm krytyczny
    assert "4,62\u00a0mm/s" in text                                           # najwyższa wartość zdarzenia
    assert "Szacowana liczba dni" not in a.text and not any(x in text for x in FORBIDDEN_DAYS)
    assert "awari" not in text.lower()                                        # zasada 8


@pytest.mark.parametrize("name", ["b1", "b2"])
def test_t7_model_learning_after_bearing_replacement(env, name):
    result, a, text = answer(env, name)
    assert result.status == "ok" and result.summary["level"] == "none"
    assert "uczenie modelu" in a.text and "po wymianie łożyska" in a.text and "15.12.2026" in a.text
    assert "ocenionych minut poza progiem" not in text                        # oceny IF sprzed wymiany – nie pokazujemy
    assert "został już przekroczony" not in text and "Szacowana liczba dni" not in a.text    # trend starego łożyska
    assert "awari" not in text.lower()
    if name == "b2":
        assert "za mało dób pracy" in a.text


def test_t7_history_table_after_replacement_marks_old_bearing_days(env):
    result, a, text = answer(env, "b2", history_days=3)
    assert [r["local_day"] for r in result.rows][-1] == "2026-12-02" and "za mało dób pracy" in text
