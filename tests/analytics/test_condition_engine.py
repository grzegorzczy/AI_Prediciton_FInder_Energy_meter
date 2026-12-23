"""E5-k3: silnik oceny stanu (funkcje czyste, bez bazy) – minuty do oceny (D3, K1R-U2), progi z mediany 15 min (D6), cykl życia
zdarzeń (D7, K0-U1), Isolation Forest (D5, K0-U4, K1R-U4). Dane syntetyczne; testy z planu k0 (sekcja „Testy syntetyczne”)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from analytics import anomaly
from analytics.condition import PumpMinute, evaluation_minutes, level
from analytics.config import load_config
from analytics.events import Track, critical_since, track_anomaly, track_threshold
from dbtools import REPO

PUMP = "sim_pump_p101"
M = timedelta(minutes=1)
T0 = datetime(2026, 12, 1, 5, 0, tzinfo=timezone.utc)          # 6:00 lokalnie – start zmiany


@pytest.fixture(scope="module")
def cfg():
    return load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml").condition[PUMP]


def values(vib=1.2, temp=55.0, current=20.0, flow=40.0, speed=2950.0):
    return {"vibration": vib, "bearing_temperature": temp, "motor_current": current, "flow": flow, "speed": speed}


def run(start, n, **kw):
    """n minut pracy od `start`; kw – wartości stałe albo funkcja numeru minuty."""
    out = []
    for i in range(n):
        v = {k: (f(i) if callable(f) else f) for k, f in kw.items()}
        out.append(PumpMinute(start + i * M, 60, 60, values(**v)))
    return out


def stop(start, n, **kw):
    return [PumpMinute(start + i * M, 60, 0, values(speed=0.0, **kw)) for i in range(n)]


# --- minuty do oceny (D3, K1R-U2) -------------------------------------------------------------------------------------------

def test_warmup_minutes_and_stops_are_not_evaluated(cfg):
    mins = stop(T0 - 10 * M, 10) + run(T0, 60) + stop(T0 + 60 * M, 20) + run(T0 + 80 * M, 40)
    ev = evaluation_minutes(mins, cfg)
    buckets = [e.bucket for e in ev]
    assert buckets[:1] == [T0 + 30 * M] and T0 + 29 * M not in buckets                  # 30 min rozgrzewania
    assert [b for b in buckets if b >= T0 + 60 * M] == [T0 + (80 + 30 + i) * M for i in range(10)]   # nowy start po postoju
    assert len(ev) == 30 + 10


def test_partial_minute_is_a_start_or_stop_and_resets_warmup(cfg):
    mins = run(T0, 40) + [PumpMinute(T0 + 40 * M, 60, 30, values())] + run(T0 + 41 * M, 40)
    ev = evaluation_minutes(mins, cfg)
    assert [e.bucket for e in ev] == [T0 + (30 + i) * M for i in range(10)] + [T0 + (71 + i) * M for i in range(10)]


def test_short_gap_in_work_is_not_a_start(cfg):
    """K1R-U2: luka 10 min w pracy (brak wierszy) nie odcina kolejnych 30 min i nie otwiera zdarzenia."""
    mins = run(T0, 60) + run(T0 + 70 * M, 60)
    ev = evaluation_minutes(mins, cfg)
    after = [e for e in ev if e.bucket >= T0 + 70 * M]
    assert after[0].bucket == T0 + 70 * M and after[0].run_started == T0
    assert len(after) == 60
    assert not any(T0 + (60 + i) * M in {e.bucket for e in ev} for i in range(10))   # minut luki nie ma w ocenie
    track = track_threshold(Track(), ev, "vibration", cfg)
    assert track.open is None and track.changed == []


def test_gap_longer_than_warmup_may_hide_a_stop_so_warmup_counts_again(cfg):
    mins = run(T0, 60) + run(T0 + 100 * M, 60)
    ev = evaluation_minutes(mins, cfg)
    after = [e for e in ev if e.bucket >= T0 + 100 * M]
    assert after[0].bucket == T0 + 130 * M and after[0].run_started == T0 + 100 * M


def test_incomplete_minutes_are_skipped_without_breaking_the_run(cfg):
    """Minuta bez którejś wielkości (błąd komunikacji z czujnikiem) nie wchodzi do oceny; bez obrotów – ani start, ani postój."""
    mins = run(T0, 50)
    mins[35] = PumpMinute(mins[35].bucket, 60, 60, {**values(), "vibration": None})
    mins[36] = PumpMinute(mins[36].bucket, 0, 0, {**values(), "speed": None})
    ev = evaluation_minutes(mins, cfg)
    assert {e.bucket for e in ev} == {T0 + i * M for i in range(30, 50)} - {T0 + 35 * M, T0 + 36 * M}
    assert all(e.run_started == T0 for e in ev)


def test_run_started_before_the_batch_is_carried_over(cfg):
    ev = evaluation_minutes(run(T0 + 20 * M, 30), cfg, run_started_at=T0)
    assert ev[0].bucket == T0 + 30 * M


def test_rolling_median_needs_a_full_window_of_evaluation_minutes(cfg):
    ev = evaluation_minutes(run(T0, 60, vib=lambda i: 1.0 + i / 100), cfg)
    assert [e.medians is None for e in ev[:15]] == [True] * 14 + [False]
    assert ev[14].medians["vibration"] == pytest.approx(1.0 + 37 / 100)            # mediana minut 30–44


# --- progi z mediany 15 min (D6) i cykl życia (D7, K0-U1) -------------------------------------------------------------------

def test_levels():
    from analytics.condition_config import Levels
    lv = Levels(1.8, 4.5)
    assert [level(v, lv) for v in (1.79, 1.8, 4.49, 4.5)] == [None, "warning", "warning", "critical"]


def test_single_minutes_above_threshold_do_not_open_a_warning(cfg):
    """Wahanie: 5 minut na 15 ≥ 1,8 mm/s – mediana poniżej progu, bez zdarzenia."""
    ev = evaluation_minutes(run(T0, 300, vib=lambda i: 2.5 if i % 3 == 0 else 1.5), cfg)
    assert track_threshold(Track(), ev, "vibration", cfg).open is None


def test_median_at_threshold_opens_warning_then_escalates_in_the_same_event(cfg):
    vib = lambda i: 1.5 if i < 60 else (1.9 if i < 120 else 4.6)     # noqa: E731
    ev = evaluation_minutes(run(T0, 200, vib=vib), cfg)
    track = track_threshold(Track(), ev, "vibration", cfg)
    e = track.open
    assert e.kind == "vibration" and e.category == "machine" and e.severity == "critical"
    assert e.opened_at == T0 + (60 + 7) * M                       # mediana 15 min przechodzi przez 1,8 po 8 minutach
    assert [t["severity"] for t in e.details["transitions"]] == ["warning", "critical"]
    assert e.details["transitions"][1]["at"] == (T0 + (120 + 7) * M).isoformat()
    assert e.value_worst == 4.6 and e.threshold == 4.5 and e.unit == "mm/s"
    assert track.changed == [e]                                    # jeden wiersz – eskalacja bez nowego zdarzenia
    assert critical_since(track) == T0 + 127 * M
    assert "Alarm krytyczny" in e.message and "ISO 10816-1" in e.message


def test_hysteresis_closes_after_60_working_minutes_below_90_percent_of_warning(cfg):
    """D7: < 0,9 × 1,8 = 1,62 mm/s krócej niż 60 min pracy – zdarzenie zostaje; 60 min – zamyka się (od początku ciągu);
    wartość między 1,62 a 1,8 przerywa ciąg; postój ciągu nie przerywa; ponowne przekroczenie – nowe zdarzenie."""
    base = run(T0, 100, vib=lambda i: 2.0 if i < 60 else 1.5)                     # 1,5 od minuty 60
    ev = evaluation_minutes(base, cfg)
    track = track_threshold(Track(), ev, "vibration", cfg)
    first = track.open
    below_from = next(e.bucket for e in ev if e.medians and e.medians["vibration"] < 1.62)
    assert first is not None and track.streak == 100 - (below_from - T0) // M      # < 60 minut poniżej – otwarte
    # postój (minuty bez oceny) i dalsza praca poniżej progu – ciąg trwa; mediana 1,7 przerwałaby go
    later = stop(T0 + 100 * M, 30) + run(T0 + 130 * M, 90, vib=1.5)
    track = track_threshold(track, evaluation_minutes(later, cfg), "vibration", cfg)
    assert track.open is None and first.closed_at == below_from
    assert first.details["close_reason"] == "below_hysteresis"
    track = track_threshold(track, evaluation_minutes(run(T0 + 300 * M, 60, vib=2.0), cfg), "vibration", cfg)
    assert track.open is not None and track.open is not first and track.changed == [track.open]


def test_value_between_close_level_and_threshold_keeps_the_event_open(cfg):
    ev = evaluation_minutes(run(T0, 400, vib=lambda i: 2.0 if i < 60 else 1.7), cfg)
    track = track_threshold(Track(), ev, "vibration", cfg)
    assert track.open is not None and track.streak == 0


def test_two_runs_over_the_same_minutes_do_not_duplicate_and_update_the_worst_value(cfg):
    mins = run(T0, 120, vib=lambda i: 1.9 + i / 1000)
    ev = evaluation_minutes(mins, cfg)
    track = track_threshold(Track(), ev[:50], "vibration", cfg)
    e = track.open
    track = track_threshold(track, ev, "vibration", cfg)            # nakładające się minuty – pomijane
    track = track_threshold(track, ev, "vibration", cfg)
    assert track.open is e and track.changed == []
    assert e.value_worst == pytest.approx(max(x.medians["vibration"] for x in ev if x.medians))
    assert len(e.details["transitions"]) == 1


def test_cooling_after_the_shift_does_not_open_a_temperature_event(cfg):
    """Stygnięcie po zmianie: temperatura spada przy postoju – minuty bez pracy nie wchodzą; gorące rozgrzewanie też nie."""
    mins = (run(T0, 30, temp=lambda i: 90.0) + run(T0 + 30 * M, 60, temp=60.0)
            + stop(T0 + 90 * M, 120, temp=lambda i: 60.0 - i / 10))
    track = track_threshold(Track(), evaluation_minutes(mins, cfg), "temperature", cfg)
    assert track.open is None


def test_temperature_thresholds(cfg):
    temp = lambda i: 69.0 if i < 60 else (75.0 if i < 90 else 86.0)     # noqa: E731
    track = track_threshold(Track(), evaluation_minutes(run(T0, 120, temp=temp), cfg), "temperature", cfg)
    e = track.open
    assert e.kind == "temperature" and e.severity == "critical" and e.threshold == 85.0 and e.unit == "°C"
    assert [t["severity"] for t in e.details["transitions"]] == ["warning", "critical"]
    # skok mediany ponad oba progi naraz – zdarzenie od razu krytyczne (jedno przejście)
    jump = track_threshold(Track(), evaluation_minutes(run(T0, 120, temp=lambda i: 69.0 if i < 60 else 86.0), cfg),
                           "temperature", cfg).open
    assert jump.severity == "critical" and [t["severity"] for t in jump.details["transitions"]] == ["critical"]


# --- Isolation Forest (D5, D6, K0-U4, K1R-U4) -------------------------------------------------------------------------------

def healthy(start, days, rng, shift=0.0):
    """Doby pracy 6–22 z cechami wokół stanu zdrowego (szum 2 %); `shift` – przesunięcie drgań i temperatury."""
    out = []
    for d in range(days):
        s = start + timedelta(days=d)
        out += stop(s - 60 * M, 60)
        n = 960
        noise = rng.normal(1.0, 0.02, (n, 5))
        for i in range(n):
            v = values(1.1 * noise[i, 0] + shift, 54.0 * noise[i, 1] + 10 * shift, 20.0 * noise[i, 2], 40.0 * noise[i, 3],
                       2950.0 * noise[i, 4])
            out.append(PumpMinute(s + i * M, 60, 60, v))
        out += stop(s + n * M, 60)
    return out


@pytest.fixture(scope="module")
def model(cfg):
    rng = np.random.default_rng(1)
    ev = evaluation_minutes(healthy(datetime(2026, 9, 5, 4, tzinfo=timezone.utc), 10, rng), cfg)
    m = anomaly.train(ev, cfg.anomaly, "v-test", expected=len([e for e in ev if e.medians]))
    assert isinstance(m, anomaly.Model)
    return m


def test_if_outside_share_on_healthy_data_is_about_half_a_percent(cfg, model):
    rng = np.random.default_rng(2)
    ev = evaluation_minutes(healthy(datetime(2026, 10, 1, 4, tzinfo=timezone.utc), 5, rng), cfg)
    scores = anomaly.score(model, ev)
    share = sum(s.is_outside for s in scores) / len(scores)
    assert share <= 0.02                                          # nauka: 0,5 % z definicji; nowe dane z tego rozkładu – blisko
    assert track_anomaly(Track(), scores, PUMP, cfg, model.threshold, model.version).open is None


def test_if_shift_opens_information_after_60_minutes_outside(cfg, model):
    rng = np.random.default_rng(3)
    ev = evaluation_minutes(healthy(datetime(2026, 11, 2, 4, tzinfo=timezone.utc), 1, rng, shift=0.6), cfg)
    scores = anomaly.score(model, ev)
    assert all(s.is_outside for s in scores)
    track = track_anomaly(Track(), scores[:59], PUMP, cfg, model.threshold, model.version)
    assert track.open is None and track.streak == 59
    track = track_anomaly(track, scores, PUMP, cfg, model.threshold, model.version)
    e = track.open
    assert e.kind == "anomaly" and e.category == "machine" and e.severity == "info"
    assert e.opened_at == scores[0].bucket and e.details["model_version"] == model.version
    assert "odchylenie od stanu zdrowego" in e.message
    back = anomaly.score(model, evaluation_minutes(healthy(datetime(2026, 11, 3, 4, tzinfo=timezone.utc), 1,
                                                           np.random.default_rng(4)), cfg))
    track = track_anomaly(track, back, PUMP, cfg, model.threshold, model.version)
    assert track.open is None and e.details["close_reason"] == "back_within_threshold"


def test_if_is_deterministic_and_scores_only_evaluation_minutes(cfg, model):
    """Determinizm (model bez pliku); luka w danych i rozgrzewanie – brak wyniku dla tych minut (nie „zdrowa”, nie anomalia)."""
    rng = np.random.default_rng(1)
    ev = evaluation_minutes(healthy(datetime(2026, 9, 5, 4, tzinfo=timezone.utc), 10, rng), cfg)
    again = anomaly.train(ev, cfg.anomaly, "v-test", expected=model.expected_minutes)
    assert again.threshold == model.threshold
    probe = evaluation_minutes(healthy(datetime(2026, 10, 7, 4, tzinfo=timezone.utc), 1, np.random.default_rng(9)), cfg)
    assert [s.score for s in anomaly.score(again, probe)] == [s.score for s in anomaly.score(model, probe)]
    rows = healthy(datetime(2026, 10, 8, 4, tzinfo=timezone.utc), 1, np.random.default_rng(5))
    gap = {datetime(2026, 10, 8, 10, tzinfo=timezone.utc) + i * M for i in range(20)}
    scored = {s.bucket for s in anomaly.score(model, evaluation_minutes([r for r in rows if r.bucket not in gap], cfg))}
    assert not scored & gap
    assert not scored & {datetime(2026, 10, 8, 4, tzinfo=timezone.utc) + i * M for i in range(30)}


def test_model_version_follows_config_window_and_sklearn(cfg):
    """K1R-U4, W2 review k3: wersja zmienia się z każdym parametrem, który zmienia model – także okno mediany, rozgrzewanie
    i strefa czasu okna nauki; nie zmienia się od reguły zdarzenia (info_after_min)."""
    from dataclasses import replace
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Warsaw")
    v = anomaly.model_version(cfg, tz, "1.5.2", "2.1.3")
    assert v == anomaly.model_version(cfg, tz, "1.5.2", "2.1.3")
    assert v != anomaly.model_version(cfg, tz, "1.6.0", "2.1.3")
    assert v != anomaly.model_version(cfg, tz, "1.5.2", "2.2.0")
    assert v != anomaly.model_version(cfg, ZoneInfo("UTC"), "1.5.2", "2.1.3")
    assert v != anomaly.model_version(replace(cfg, anomaly=replace(cfg.anomaly, train_days=31)), tz, "1.5.2", "2.1.3")
    assert v != anomaly.model_version(replace(cfg, evaluation=replace(cfg.evaluation, median_window_min=10)), tz, "1.5.2", "2.1.3")
    assert v != anomaly.model_version(replace(cfg, evaluation=replace(cfg.evaluation, warmup_skip_min=20)), tz, "1.5.2", "2.1.3")
    assert v == anomaly.model_version(replace(cfg, anomaly=replace(cfg.anomaly, info_after_min=90)), tz, "1.5.2", "2.1.3")


def test_long_stretch_without_speed_samples_counts_like_a_gap(cfg):
    """W3 review k3: 120 min wierszy bez próbek obrotów (pozostałe wielkości są) – mógł być postój; rozgrzewanie od nowa."""
    mins = run(T0, 60) + [PumpMinute(T0 + (60 + i) * M, 0, 0, values()) for i in range(120)] + run(T0 + 180 * M, 60)
    after = [e for e in evaluation_minutes(mins, cfg) if e.bucket >= T0 + 180 * M]
    assert after[0].bucket == T0 + 210 * M and after[0].run_started == T0 + 180 * M


def test_restored_track_does_not_double_counters_after_restart(cfg, model):
    """W5 review k3: usługa po restarcie odtwarza Track z otwartego zdarzenia (details.last) – te same minuty podane ponownie
    nie podwajają liczników (Informacja IF, bieg jałowy) ani nie dublują zdarzeń."""
    import json
    from dataclasses import replace
    rng = np.random.default_rng(3)
    scores = anomaly.score(model, evaluation_minutes(healthy(datetime(2026, 11, 2, 4, tzinfo=timezone.utc), 1, rng, shift=0.6), cfg))
    first = track_anomaly(Track(), scores[:200], PUMP, cfg, model.threshold, model.version).open
    stored = json.loads(json.dumps(first.details, allow_nan=False))             # jak z jsonb
    restored = Track.restore(replace(first, details=stored))
    again = track_anomaly(restored, scores, PUMP, cfg, model.threshold, model.version).open
    once = track_anomaly(Track(), scores, PUMP, cfg, model.threshold, model.version).open
    assert again.details["minutes_outside"] == once.details["minutes_outside"]
    assert again.value_worst == once.value_worst


def test_incomplete_training_window_makes_the_model_unavailable(cfg):
    """K0-U4: < 90 % oczekiwanych minut (np. po retencji pump_1m) – IF wyłączony, zdarzenie danych zamiast wyjątku."""
    from zoneinfo import ZoneInfo
    start, end = anomaly.train_window(cfg.anomaly, ZoneInfo("Europe/Warsaw"))
    # okno z configu repo: po wymianie łożyska 23.12 (E5-k7c) – 24.12 00:00 CET … 23.01 00:00 CET
    assert (start, end) == (datetime(2026, 12, 23, 23, tzinfo=timezone.utc), datetime(2027, 1, 22, 23, tzinfo=timezone.utc))
    assert anomaly.expected_minutes([], 0, start, end) == 30 * 24 * 60
    ev = evaluation_minutes(healthy(datetime(2026, 9, 5, 4, tzinfo=timezone.utc), 2, np.random.default_rng(1)), cfg)
    out = anomaly.train(ev, cfg.anomaly, "v", expected=10 * len(ev))
    assert isinstance(out, anomaly.Unavailable) and out.reason == "coverage"
    from analytics.events import model_unavailable_event
    e = model_unavailable_event(PUMP, start, out.train_minutes, out.expected_minutes, cfg.anomaly.min_train_coverage, "v")
    assert e.category == "data" and e.kind == "model_unavailable"
    assert "brak danych do nauki modelu" in e.message and "awari" not in e.message
