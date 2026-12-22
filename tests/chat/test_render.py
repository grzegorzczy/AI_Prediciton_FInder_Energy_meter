"""k4: szablony odpowiedzi (D8) – polskie formaty, zakres w datach, pokrycie, stawki tymczasowe, (SYMULACJA), zasada 8."""
from __future__ import annotations

import pytest

import samples
from chat import catalog, render
from chat.render import NBSP


def call_of(r):
    return catalog.validate({"tool": r.tool, "args": r.args})


def card(cfg, r):
    return render.render(cfg, r, call_of(r), model="atrapa modelu (test)", latency_s=1.25)


@pytest.mark.parametrize("value, decimals, text", [(1234.567, 1, f"1{NBSP}234,6"), (987.654, 2, "987,65"),
                                                    (1234567.0, 0, f"1{NBSP}234{NBSP}567"), (-0.04, 1, "0,0"),
                                                    (-12.5, 1, "-12,5"), (0, 2, "0,00"), (None, 1, "brak danych")])
def test_polish_numbers(value, decimals, text):
    assert render.num(value, decimals) == text


def test_units_and_percent():
    assert render.kwh(1234.567) == f"1{NBSP}234,6{NBSP}kWh"
    assert render.zl(987.654) == f"987,65{NBSP}zł"
    assert render.pct(97.26) == f"97,3{NBSP}%"
    assert render.signed_pct(23.46) == f"+23,5{NBSP}%" and render.signed_pct(-1.5) == f"-1,5{NBSP}%"


def test_period_in_dates_including_25_hour_day():
    assert render.period_text(samples.DAY) == "od 1.12.2026 00:00 do 2.12.2026 00:00"
    day25 = {"kind": "day", "from": "2026-10-25T00:00:00+02:00", "to": "2026-10-26T00:00:00+01:00"}
    assert render.period_text(day25) == "od 25.10.2026 00:00 do 26.10.2026 00:00"
    assert render.period_text(samples.NOW_P) == "stan na 2.12.2026 10:17"


@pytest.mark.parametrize("sources, text", [(["sim"], "(SYMULACJA)"), (["real"], "dane rzeczywiste"),
                                           (["real", "sim"], "dane rzeczywiste i (SYMULACJA)")])
def test_source_label(sources, text):
    assert render.source_text(sources) == text


def test_t1_card_has_numbers_range_tool_confidence_source_model_and_time(cfg):
    a = card(cfg, samples.energy_summary())
    text = a.full_text()
    assert f"1{NBSP}234,6{NBSP}kWh" in a.text and f"987,65{NBSP}zł" in a.text
    assert "Zakres: od 1.12.2026 00:00 do 2.12.2026 00:00" in text
    assert "energy_summary (T1)" in text and '"device": "sim_pasteryzator"' in text and "group_by" not in text
    assert "Pewność: wysoka" in text and "Źródło: (SYMULACJA)" in text
    assert "atrapa modelu" in text and f"czas odpowiedzi 1,2{NBSP}s" in text


def test_coverage_below_100_gives_estimate_and_provisional_note(cfg):
    a = card(cfg, samples.energy_summary(cov=0.973, prov=True))
    notes = " ".join(a.notes)
    assert f"97,3{NBSP}% okresu" in notes and "brak danych to nie zero" in notes
    assert "szacunek z uzupełnieniem" in notes and render.kwh(samples.ENERGY_KWH / 0.973) in notes
    assert "stawkach tymczasowych" in notes
    low = " ".join(card(cfg, samples.energy_summary(cov=0.3)).notes)
    assert "za mało na szacunek" in low


def test_compare_previous_and_all_devices_table(cfg):
    a = card(cfg, samples.energy_summary(compare="previous"))
    assert "Poprzedni okres" in a.text and f"+23,5{NBSP}%" in a.text
    a = card(cfg, samples.energy_summary(device="all"))
    assert a.headers[0] == "Urządzenie" and any("Pompa P-101 (bez pomiaru energii)" in n for n in a.notes)


def test_table_is_cut_to_limit_with_partial_days_marked(cfg):
    a = card(cfg, samples.energy_summary(group_by="day"))
    assert len(a.rows) == cfg.limits["table_rows"] == 20 and a.more_rows == 5
    assert a.rows[0][0] == "1.11.2026 (niepełna)" and "w pliku CSV" in a.full_text()


def test_pump_without_energy_measurement_gives_no_number(cfg):
    a = card(cfg, samples.no_energy())
    assert "nie ma pomiaru energii" in a.text and "kWh" not in a.full_text() and "drgania" in a.text


def test_empty_range_at_midnight(cfg):
    assert "Brak danych od północy" in card(cfg, samples.empty_range()).text


def test_ranking_and_idle_templates(cfg):
    a = card(cfg, samples.ranking())
    assert "Mieszalnik" in a.text and render.kwh(3456.789) in a.text and "bez pomiaru energii" in " ".join(a.notes)
    a = card(cfg, samples.idle())
    assert "czuwanie" in a.text and "zostawione" in a.text and render.minutes(42) in a.text


def test_status_marks_stale_as_no_data_not_off(cfg):
    a = card(cfg, samples.status_all())
    rows = {r[0]: r for r in a.rows}
    assert rows["Pompa P-101"][1] == "brak danych" and rows["Licznik energii Finder 7M.24 nr 1"][5] == "rzeczywiste"


def test_state_periods_first_start_last_stop(cfg):
    a = card(cfg, samples.state_periods())
    assert "pierwsza praca od 1.12.2026 06:00" in a.text and "ostatnia praca do 1.12.2026 21:50" in a.text


@pytest.mark.parametrize("trend, needle", [
    ("ok", f"Szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5{NBSP}mm/s: 12,3 (od 8,1 do 19,7), czyli ok. 13.12"),
    ("open", "co najmniej 20,0, przedział otwarty z góry"),
    ("target_reached", "został już przekroczony"),
    ("slope", "drgania nie rosną"), ("too_few_days", "za mało dób pracy"), ("weak_fit", "słabe dopasowanie"),
    (None, "Brak obliczeń trendu")])
def test_rule_8_wording(cfg, trend, needle):
    a = card(cfg, samples.pump(trend))
    assert needle in a.text
    if trend not in ("ok", "open"):
        assert "Szacowana liczba dni (kalendarzowych)" not in a.text      # bez liczby dni przy braku szacunku


def test_measurement_templates(cfg):
    assert "napięcie teraz" in card(cfg, samples.measurement("now")).text.lower()
    a = card(cfg, samples.measurement("stats", agg="max"))
    assert "maksimum 239,9" in a.text and "minimum" not in a.text
    assert "poza pasmem" in card(cfg, samples.measurement("band")).text
    assert "pobrana (Q > 0)" in card(cfg, samples.measurement("reactive_energy", metric="reactive_energy", agg="sum")).text


def test_quality_csv_and_forecast(cfg):
    a = card(cfg, samples.data_quality())
    assert "161 (2400 próbek)" in " ".join(a.notes)
    assert "bez rozbicia na kody" in " ".join(card(cfg, samples.data_quality(long=True)).notes)
    a = card(cfg, samples.csv_report())
    assert a.csv["filename"] == "energy_daily_2026-11-01.csv" and a.more_rows == 130
    a = card(cfg, samples.forecast())
    assert a.text.startswith("Szacunek") and "szacunek" in " ".join(a.notes).lower()
    assert "Za mało danych" in card(cfg, samples.forecast("too_few_days")).text


def test_every_sample_renders(cfg):
    for r in samples.all_results():
        a = card(cfg, r)
        assert a.text and a.call and a.source
        assert a.period or r.status == "no_energy_measurement"


def test_window_messages():
    # review k4b pkt 3 (rozgrzewanie) i review pomiaru pkt 4 (ścieżka SQL)
    assert render.WARMING_UP == "Model się uruchamia (ok. 3–4 min)."
    assert render.SQL_WAIT == "Piszę zapytanie do bazy – to potrwa ok. 2 min."


def test_t1_current_year_note_says_today_is_not_included(cfg):
    r = samples.energy_summary()
    assert not any("pełnej doby" in n for n in card(cfg, r).notes)
    r.meta["full_days_only"] = True                                         # E6 po powrocie: „w tym roku” z danych dobowych
    assert "Okres dłuższy niż 92 dni liczony z danych dobowych – do ostatniej pełnej doby, bez dzisiejszej doby." in card(cfg, r).notes


# --- E6 krok 1a: T7 przy przekroczonym progu i w czasie uczenia modelu po wymianie łożyska ---------------------------------------

def test_pump_threshold_exceeded_gives_no_days(cfg):
    r = samples.pump("ok")
    r.summary["level"] = "critical"
    r.summary["threshold_exceeded"] = {"since": "2026-12-02T06:40:00+01:00", "value_worst": 4.62, "threshold": 4.5, "unit": "mm/s"}
    a = card(cfg, r)
    assert f"Próg 4,5{NBSP}mm/s został przekroczony 2.12.2026 06:40 – alarm krytyczny drgań jest nadal otwarty" in a.text
    assert f"4,62{NBSP}mm/s" in a.text
    assert "Szacowana liczba dni" not in a.text and "awari" not in a.full_text().lower()


def test_pump_trend_at_zero_days_is_not_a_forecast(cfg):
    r = samples.pump("ok")
    r.summary["trend"] = {**r.summary["trend"], "days_to_target": 0.0, "days_lower": 0.0, "days_upper": 1.0}
    a = card(cfg, r)
    assert "przy progu" in a.text and "Szacowana liczba dni" not in a.text and ": 0,0" not in a.text
    r = samples.pump("ok", history=True)
    r.rows = [{**r.rows[0], "days_to_target": 0.0}]
    assert card(cfg, r).rows[0][2] == "przy progu"


def test_pump_model_learning_after_bearing_replacement(cfg):
    learning = {"train_from": "2026-12-02", "last_day": "2026-12-15", "scoring_from": "2026-12-16"}
    r = samples.pump("target_reached", history=True)
    r.summary.update(level="none", open_machine_events=[], anomaly=None, model_learning=learning)
    r.summary["trend"] = {**r.summary["trend"], "before_replacement": True}
    r.rows = [{**r.rows[0], "before_replacement": True}]
    a = card(cfg, r)
    assert "Trwa uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – do 15.12.2026" in a.text
    assert "ocena odchylenia od 16.12.2026" in a.text and "liczony od nowa od 2.12.2026" in a.text
    assert "przekroczony" not in a.text and a.rows[0][2] == "poprzednie łożysko" and a.rows[0][3] == "—"
    r.summary["trend"] = {**samples.TRENDS["too_few_days"], "before_replacement": False}
    assert "za mało dób pracy nowego łożyska" in card(cfg, r).text
    r.summary["trend"] = {**samples.TRENDS["ok"], "before_replacement": False}
    assert "Szacowana liczba dni (kalendarzowych) do przekroczenia progu" in card(cfg, r).text


# --- decyzja 11.12 (odp. 2 i 3): uwagi przy długich okresach i 1 stycznia --------------------------------------------------------

def test_long_period_note_says_how_many_days_have_data(cfg):
    r = samples.energy_summary()
    r.meta.update(full_days_only=True, data_days={"first_day": "2026-09-04", "days": 89, "expected": 365})
    notes = card(cfg, r).notes
    assert "Dane w bazie obejmują 89 z 365 dób tego okresu (od 4.09.2026) – wynik dotyczy tylko tych dób." in notes
    r.meta["data_days"] = {"first_day": "2025-12-02", "days": 365, "expected": 365}
    assert not any("Dane w bazie obejmują" in n for n in card(cfg, r).notes)


def test_period_starting_before_the_first_data_says_data_from(cfg):
    """E6 poprawki 1 (pkt 2d): okres zaczyna się przed pierwszymi danymi – wprost „Dane od …”, także bez full_days_only."""
    r = samples.energy_summary()
    r.period = {"kind": "last_n_days", "from": "2026-08-31T10:17:30+02:00", "to": "2026-12-01T10:17:30+01:00"}
    r.meta["data_days"] = {"first_day": "2026-09-04", "days": 88, "expected": 91, "from_day": "2026-09-01"}
    notes = card(cfg, r).notes
    assert ("Dane od 4.09.2026: okres zaczyna się 31.08.2026, a wcześniejszych danych w bazie nie ma – wynik obejmuje "
            "88 z 91 pełnych dób okresu.") in notes                 # początek z karty (r.period), nie pierwsza pełna doba
    assert not any("Dane w bazie obejmują" in n for n in notes)
    r.meta["data_days"] = {"first_day": "2026-09-01", "days": 91, "expected": 91, "from_day": "2026-09-01"}
    assert not any(n.startswith("Dane od") for n in card(cfg, r).notes)
    r.meta.update(full_days_only=True, data_days={"first_day": "2026-09-01", "days": 80, "expected": 91,
                                                  "from_day": "2026-09-01"})
    assert any(n.startswith("Dane w bazie obejmują 80 z 91 dób") for n in card(cfg, r).notes)    # luka w środku okresu


def test_first_of_january_this_year_is_today_with_a_clear_note(cfg):
    """1 stycznia nie ma jeszcze pełnej doby roku: „w tym roku” = od północy do teraz (jak „dziś”), z uwagą – nie 0 i nie
    pusta tabela z danych dobowych."""
    r = samples.energy_summary()
    r.period = {"kind": "this_year", "from": "2027-01-01T00:00:00+01:00", "to": "2027-01-01T10:17:30+01:00"}
    a = card(cfg, r)
    assert "Rok zaczął się dziś – wynik obejmuje tylko dzisiejszą dobę, od północy do teraz (jak „dziś”)." in a.notes
    assert not any("pełnej doby" in n for n in a.notes) and "kWh" in a.text
    r.period = {"kind": "this_year", "from": "2027-01-01T00:00:00+01:00", "to": "2027-01-02T10:17:30+01:00"}
    assert not any("Rok zaczął się dziś" in n for n in card(cfg, r).notes)
