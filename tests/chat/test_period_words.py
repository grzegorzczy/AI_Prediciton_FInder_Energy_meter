"""k4b: słownik okresów w pytaniu (review k4 pkt 1) – rodzaje z D2, odmiana, wielkość liter, środek zdania, niejednoznaczne."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from chat import catalog, period_words

TZ = ZoneInfo("Europe/Warsaw")
NOW = datetime(2026, 12, 7, 18, 0, tzinfo=TZ)            # poniedziałek


def decisive(text, now=NOW):
    return period_words.find(text, now).decisive


@pytest.mark.parametrize("text, period", [
    ("Jakie jest teraz napięcie?", {"kind": "now"}),
    ("Jaki jest stan w tej chwili?", {"kind": "now"}),
    ("Ile zużył dziś mieszalnik?", {"kind": "today"}),
    ("Ile zużył dzisiaj mieszalnik?", {"kind": "today"}),
    ("Jakie było dzisiejsze zużycie?", {"kind": "today"}),
    ("Ile zużył wczoraj mieszalnik?", {"kind": "yesterday"}),
    ("Wczorajsze zużycie chłodni", {"kind": "yesterday"}),
    ("A przedwczoraj?", {"kind": "days_ago", "n": 2}),
    ("Ile zużyła chłodnia 10 dni temu?", {"kind": "days_ago", "n": 10}),
    ("Ile zużyła chłodnia trzy dni temu?", {"kind": "days_ago", "n": 3}),
    ("Ile zużyła chłodnia dwa dni temu?", {"kind": "days_ago", "n": 2}),
    ("Zużycie w tym tygodniu", {"kind": "this_week"}),
    ("Zużycie tego tygodnia", {"kind": "this_week"}),
    ("Zużycie w bieżącym tygodniu", {"kind": "this_week"}),
    ("Zużycie od poniedziałku", {"kind": "this_week"}),
    ("Zużycie w zeszłym tygodniu", {"kind": "last_week"}),
    ("Zużycie w poprzednim tygodniu", {"kind": "last_week"}),
    ("Zużycie z ubiegłego tygodnia", {"kind": "last_week"}),
    ("Zużycie w ostatnim tygodniu", {"kind": "last_n_days", "n": 7}),           # U2
    ("Zużycie przez ostatni tydzień", {"kind": "last_n_days", "n": 7}),
    ("Zużycie w ostatnim miesiącu", {"kind": "last_n_days", "n": 30}),          # C7
    ("Zużycie przez ostatni miesiąc", {"kind": "last_n_days", "n": 30}),
    ("Zużycie w ostatnich 7 dniach", {"kind": "last_n_days", "n": 7}),
    ("Pokaż zdarzenia z ostatnich 30 dni.", {"kind": "last_n_days", "n": 30}),
    ("Zużycie za ostatnie siedem dni", {"kind": "last_n_days", "n": 7}),
    ("Napięcie w ostatnich 24 godzinach", {"kind": "last_n_hours", "n": 24}),
    ("Napięcie przez ostatnie 6 h", {"kind": "last_n_hours", "n": 6}),
    ("Napięcie w ostatniej godzinie", {"kind": "last_n_hours", "n": 1}),
    ("Napięcie z ostatniej doby", {"kind": "last_n_hours", "n": 24}),
    ("Zużycie w ostatni weekend", {"kind": "last_weekend"}),
    ("Zużycie w zeszły weekend", {"kind": "last_weekend"}),
    ("Ile pobrały maszyny w weekend?", {"kind": "last_weekend"}),
    ("Zużycie w tym miesiącu", {"kind": "this_month"}),
    ("Zużycie od początku miesiąca", {"kind": "this_month"}),
    ("Zużycie w zeszłym miesiącu", {"kind": "last_month"}),
    ("Zużycie z poprzedniego miesiąca", {"kind": "last_month"}),
    ("Ile kosztowała energia w październiku?", {"kind": "month", "date": "2026-10"}),
    ("Raport za listopad", {"kind": "month", "date": "2026-11"}),
    ("Raport za listopad 2025", {"kind": "month", "date": "2025-11"}),
    ("Koszt w grudniu", {"kind": "month", "date": "2026-12"}),                 # bieżący miesiąc
    ("Koszt w styczniu", {"kind": "month", "date": "2026-01"}),                # bez roku: ostatni nie w przyszłości
    ("Koszt w maju 2026", {"kind": "month", "date": "2026-05"}),
    ("Koszt za 2026-11", {"kind": "month", "date": "2026-11"}),
    ("Zużycie 5 grudnia", {"kind": "day", "date": "2026-12-05"}),
    ("Zużycie 20 grudnia", {"kind": "day", "date": "2025-12-20"}),             # 20.12.2026 jeszcze nie było
    ("Zużycie 3.11", {"kind": "day", "date": "2026-11-03"}),
    ("Zużycie 3.11.2025", {"kind": "day", "date": "2025-11-03"}),
    ("Zużycie 2026-11-03", {"kind": "day", "date": "2026-11-03"}),
    ("Ile zużył pasteryzator od 1 do 5 grudnia?", {"kind": "range", "from": "2026-12-01", "to": "2026-12-05"}),
    ("Zużycie od 1 listopada do 5 grudnia", {"kind": "range", "from": "2026-11-01", "to": "2026-12-05"}),
    ("Zużycie od 1.11 do 5.11", {"kind": "range", "from": "2026-11-01", "to": "2026-11-05"}),
    ("Zużycie od 2026-11-01 do 2026-11-05", {"kind": "range", "from": "2026-11-01", "to": "2026-11-05"}),
    ("Zużycie od 20 grudnia do 5 stycznia", {"kind": "range", "from": "2025-12-20", "to": "2026-01-05"}),
])
def test_each_d2_kind_is_recognised(text, period):
    assert decisive(text) == period


def test_case_diacritics_and_middle_of_sentence():
    for text in ("WCZORAJ", "Ile wczoraj, o ile pamiętam, zużył mieszalnik?", "ile zuzyl mieszalnik w zeszlym tygodniu",
                 "W ZESZŁYM TYGODNIU mieszalnik", "Mieszalnik – zużycie (w zeszłym tygodniu)."):
        assert decisive(text) is not None, text
    assert decisive("ile w pazdzierniku") == {"kind": "month", "date": "2026-10"}


def test_compare_pair_gives_current_period():
    assert decisive("Porównaj zużycie w tym tygodniu z zeszłym tygodniem") == {"kind": "this_week"}
    assert decisive("Porównaj zużycie mieszalnika w tym tygodniu z poprzednim.") == {"kind": "this_week"}
    assert decisive("Dziś w porównaniu z wczoraj") == {"kind": "today"}


@pytest.mark.parametrize("text", [
    "Ile zużył mieszalnik wczoraj rano?",                  # pora dnia
    "Ile kosztował bieg jałowy mieszalnika w zeszły wtorek?",   # dzień tygodnia
    "Zużycie wczoraj od 8:00",                              # godzina
    "Ile zużyjemy w przyszłym miesiącu?",                   # przyszłość
    "Ile zużyto tydzień temu?",
    "Zużycie przez cały rok",                               # dopytanie przyciskami (year_question)
    "Ile zużywamy w skali roku?",
    "Zużycie w ciągu roku",
    "Zużycie rok temu",
    "Zużycie w 2026 w porównaniu z 2025",                   # dwa różne lata
    "Zużycie w ostatnim kwartale",
    "Zużycie od wczoraj",
    "Zużycie od listopada",
    "Zużycie w ten weekend",
    "Zużycie wczoraj i przedwczoraj",                       # dwa różne okresy
    "Zużycie w październiku i listopadzie",
    "Ile zużył mieszalnik?",                                # brak okresu
])
def test_ambiguous_or_missing_is_not_decided_by_code(text):
    assert decisive(text) is None


def test_ambiguous_question_keeps_hits_for_inspection():
    found = period_words.find("Ile zużył mieszalnik wczoraj rano?", NOW)
    assert [h.period for h in found.hits] == [{"kind": "yesterday"}, None] and found.decisive is None


def test_words_that_only_look_like_periods():
    assert decisive("Które maszyny mają najwyższy koszt?") is None             # „mają” ≠ maj
    assert decisive("Raport CSV za listopad, dzień po dniu") == {"kind": "month", "date": "2026-11"}
    assert decisive("Zużycie 31.02") is None                                     # nie ma takiej daty
    assert decisive("Zużycie 0 dni temu") is None


def test_year_inference_uses_now():
    jan = datetime(2027, 1, 3, 9, 0, tzinfo=TZ)
    assert decisive("Koszt w grudniu", jan) == {"kind": "month", "date": "2026-12"}
    assert decisive("Zużycie 31 grudnia", jan) == {"kind": "day", "date": "2026-12-31"}


def test_every_found_period_passes_catalog_validation():
    texts = ["dziś", "wczoraj", "przedwczoraj", "5 dni temu", "w tym tygodniu", "w zeszłym tygodniu", "w ostatnim tygodniu",
             "w ostatnich 24 godzinach", "w ostatni weekend", "w tym miesiącu", "w zeszłym miesiącu", "w październiku",
             "5 grudnia", "od 1 do 5 grudnia"]
    for text in texts:
        p = decisive(text)
        call = catalog.validate({"tool": "energy_summary", "args": {"device": "sim_mieszalnik", "period": p}},
                                {"sim_mieszalnik": catalog.DeviceRef("machine", frozenset({"active_power"}))})
        assert call["args"]["period"]["kind"] == p["kind"], text


# --- k5: sama nazwa miesiąca – tylko podpowiedź dat ścieżki SQL ---------------------------------------------------------------

@pytest.mark.parametrize("q, expected", [
    ("Które 3 dni listopada miały najwyższy koszt energii pakowaczki?", "2026-11"),
    ("Jaki był średni dobowy koszt energii chłodni w dni robocze listopada?", "2026-11"),
    ("Najdroższa godzina grudnia?", "2026-12"),
    ("Które dni stycznia były najzimniejsze?", "2026-01"),
    ("Które maszyny mają najwięcej zdarzeń?", None),
    ("Porównaj listopad z październikiem", None),
    ("Dni listopada 2025 z najwyższym kosztem", None),
])
def test_month_named_for_sql_hint(q, expected):
    got = period_words.month_named(q, NOW)
    assert (got or {}).get("date") == expected


@pytest.mark.parametrize("text, period", [
    ("Zużycie w tym roku", {"kind": "this_year"}),
    ("Ile kosztowała energia w bieżącym roku?", {"kind": "this_year"}),
    ("Koszt energii od początku roku", {"kind": "this_year"}),
    ("Ile energii zużył pasteryzator w zeszłym roku?", {"kind": "last_year"}),
    ("Koszt w poprzednim roku", {"kind": "last_year"}),
    ("Koszt z ubiegłego roku", {"kind": "last_year"}),
    ("Ile zużyły wszystkie maszyny w 2026?", {"kind": "year", "date": "2026"}),
    ("Zużycie w 2025 roku", {"kind": "year", "date": "2025"}),
    ("Zużycie w 2026 r.", {"kind": "year", "date": "2026"}),
    ("Koszt za rok 2026", {"kind": "year", "date": "2026"}),
    ("Koszt w roku 2026", {"kind": "year", "date": "2026"}),
    ("Zużycie w całym 2026 roku", {"kind": "year", "date": "2026"}),
    ("ZUZYCIE W TYM ROKU", {"kind": "this_year"}),
])
def test_year_periods(text, period):
    assert decisive(text) == period
    assert catalog.validate({"tool": "energy_summary", "args": {"device": "all", "period": period}})


def test_year_inside_a_date_or_month_is_not_a_separate_period():
    assert decisive("Koszt w listopadzie 2026 roku") == {"kind": "month", "date": "2026-11"}
    assert decisive("Zużycie 1 grudnia 2026 r.") == {"kind": "day", "date": "2026-12-01"}
    assert decisive("Raport za 2026-11") == {"kind": "month", "date": "2026-11"}
    assert decisive("Zużycie od 1.12.2026 do 5.12.2026") == {"kind": "range", "from": "2026-12-01", "to": "2026-12-05"}


def test_numbers_with_units_are_not_years():
    assert decisive("Ile razy moc przekroczyła próg dla 2000 kWh wczoraj?") == {"kind": "yesterday"}
    assert decisive("Kiedy koszt wyszedł powyżej 2000 zł w tym tygodniu?") == {"kind": "this_week"}
    assert period_words.find("Rachunek za 2000 zł", NOW).hits == ()


@pytest.mark.parametrize("text", [
    "Kiedy moc wzrosła z 2000 W do 2500 W?",                 # review 11.12: liczby 2000–2099 jako wartości
    "Kiedy moc sprężarki spadła z 2000 do 500 W?",
    "Ile kosztowała energia z 2024 pomiarów?",
    "Za 2000 PLN ile kWh?",
    "Pokaż pomiary dla 2000 obr/min",
    "Średnia z 2048 próbek",
    "Pobór w 2050 punktach",
    "Zużycie w 2050",                                        # sama liczba spoza lat (bieżący − 10 … bieżący) – nie rok
])
def test_bare_numbers_are_not_years(text):
    assert not any((h.period or {}).get("kind") == "year" for h in period_words.find(text, NOW).hits)


@pytest.mark.parametrize("text", [
    "Zużycie od 2025 roku", "Zużycie do 2025 roku", "Zużycie po 2025 roku", "Zużycie przed 2026 rokiem",
    "Zużycie od zeszłego roku", "Zużycie od tego roku", "Zużycie w I połowie 2026 roku", "Zużycie w tygodniu 50 2026 roku",
    "Zużycie w pierwszym półroczu 2026",
])
def test_part_of_a_year_or_open_range_is_not_decided_by_code(text):
    assert decisive(text) is None


def test_year_with_the_word_rok_may_be_in_the_future_and_gets_a_clear_error_later():
    assert decisive("Zużycie w 2027 roku") == {"kind": "year", "date": "2027"}     # periods.resolve: „rok 2027 jest w przyszłości”
    assert decisive("Zużycie w 2026 i koszt") == {"kind": "year", "date": "2026"}


def test_this_year_compared_with_last_year_gives_this_year():
    assert decisive("Zużycie w tym roku w porównaniu z zeszłym rokiem") == {"kind": "this_year"}


# --- decyzja 11.12 (odp. 3): „w ostatnim roku” = 365 pełnych dób; „cały rok” i „w skali roku” – dopytanie ----------------------------

@pytest.mark.parametrize("text", ["Zużycie w ostatnim roku", "Ile zużyła chłodnia przez ostatni rok?",
                                  "Koszt energii w ciągu ostatniego roku", "Zużycie za ostatnie 12 miesięcy",
                                  "Zużycie z ostatnich dwunastu miesięcy", "Ile zużył pasteryzator w ostatnich 12 miesiącach?",
                                  "Koszt za ostatnie 12 miesiące"])
def test_last_year_rolling_is_365_days(text):
    assert decisive(text) == {"kind": "last_n_days", "n": 365}


@pytest.mark.parametrize("text, kind", [
    ("Zużycie przez cały rok", "whole_year"), ("Ile kosztowała chłodnia w całym roku?", "whole_year"),
    ("Ile zużywamy w skali roku?", "per_year"), ("Ile to będzie w skali roku za cały rok?", "per_year"),
    ("Zużycie w całym 2026 roku", None), ("Zużycie za cały zeszły rok", None), ("Zużycie cały rok 2026", None),
    ("Zużycie w ostatnim roku", None), ("Ile w skali roku, licząc z tego miesiąca?", None), ("Zużycie wczoraj", None),
    ("Zużycie rocznie", None), ("Ile to w skali całego roku?", "per_year")])
def test_year_question(text, kind):
    assert period_words.year_question(text, NOW) == kind


@pytest.mark.parametrize("text", ["Zużycie w ostatnim roku kalendarzowym", "Koszt za ostatni rok obrotowy",
                                  "Zużycie od ostatniego roku"])
def test_last_year_with_qualifier_is_not_365_days(text):
    assert decisive(text) is None
