"""k4b: polecenia przed modelem (review k4 pkt 3) i słowa zbiorcze dla `device: all` (pkt 2)."""
from __future__ import annotations

import pytest

from chat import intents


@pytest.mark.parametrize("text", [
    "Potwierdź alarm pompy.",
    "potwierdz alarm pompy",
    "Skasuj zdarzenie.",
    "Wyłącz mieszalnik.",
    "Włącz chłodnię",
    "Uruchom pasteryzator",
    "Zatrzymaj pompę P-101!",
    "Ustaw próg drgań na 5 mm/s",
    "Zmień próg temperatury łożyska",
    "Zresetuj licznik Finder",
    "Wyślij raport do kierownika",
    "Wyłączcie chłodnię",
    "Proszę wyłączyć mieszalnik",
    "Proszę potwierdź alarm",
    "Możesz zatrzymać pompę?",
    "Czy możesz wyłączyć mieszalnik?",
    "Czy możesz mi wysłać raport?",
])
def test_commands_are_recognised(text):
    assert intents.is_command(text)


@pytest.mark.parametrize("text", ["Wycisz alarm temperatury chłodni.", "Skwituj zdarzenie na mieszalniku", "Zablokuj alarmy pompy",
                                  "Proszę wyciszyć alarm", "Czy możesz odblokować alarm?", "Wyzeruj licznik energii"])
def test_alarm_handling_verbs_are_commands(text):
    """E6 poprawki 1 (diagnoza N27): czynności na alarmach – odmowa z szablonu, bez modelu."""
    assert intents.is_command(text)


@pytest.mark.parametrize("text", ["Czy alarm drgań został wyciszony?", "Kiedy skwitowano ostatni alarm?",
                                  "Ile alarmów zablokowano w listopadzie?"])
def test_questions_about_alarm_handling_are_not_commands(text):
    assert not intents.is_command(text)


@pytest.mark.parametrize("text", [
    "Ile razy wyłączano mieszalnik?",                 # obowiązkowe (review k4)
    "Kiedy pompa się zatrzymała?",
    "Czy alarm został potwierdzony?",
    "Kiedy ostatnio uruchomiono pasteryzator?",
    "Jakie są ustawienia progu drgań?",
    "Wyłączenia mieszalnika w zeszłym tygodniu",
    "Czy możesz pokazać zużycie mieszalnika?",        # „możesz” + czasownik spoza listy
    "Proszę o raport CSV za listopad",
    "Zmień na mieszalnik",                            # dalszy ciąg rozmowy
    "Zmień okres na wczoraj",
    "Ile energii zużył wczoraj pasteryzator?",
    "",
])
def test_questions_about_those_actions_are_not_commands(text):
    assert not intents.is_command(text)


@pytest.mark.parametrize("text", [
    "Ile kosztowała energia wszystkich maszyn w listopadzie?",
    "Ile zużyły razem wszystkie urządzenia?",
    "Ile łącznie kosztowała energia wczoraj?",
    "Ile zużył cały zakład?",
    "Zużycie zakładu wczoraj",
    "Ile zużyła każda maszyna?",
    "Ile energii pobrały maszyny poza godzinami pracy w ostatni weekend?",   # Q07: czasownik w l. mnogiej
    "Które maszyny zużyły najwięcej?",
    "Jakie maszyny pracowały wczoraj?",
    "Ile zużywają maszyny w nocy?",
    "Zużycie w sumie wczoraj",
])
def test_collective_words(text):
    assert intents.is_collective(text)


@pytest.mark.parametrize("text", [
    "Ile kosztowała energia wczoraj?",                 # Q20a
    "Ile prądu zużyła maszyna w zeszłym tygodniu?",
    "Jaki był koszt tej maszyny wczoraj?",            # dopełniacz l. poj.
    "Jakie było zużycie maszyny wczoraj?",            # review k4b – negatywy
    "Ile kosztowała praca maszyny w listopadzie?",
    "Zużycie każdego dnia w listopadzie",
    "Jaka była maksymalna moc?",
])
def test_no_collective_word(text):
    assert not intents.is_collective(text)


# --- ranking dni / godzin (E6 po powrocie) -------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, unit", [
    ("Które 3 dni listopada miały najwyższy koszt energii pakowaczki?", "day"),              # Q18
    ("Który dzień listopada był najdroższy dla pakowaczki?", "day"),
    ("W które dni tygodnia w listopadzie mieszalnik zużywał średnio najwięcej energii?", "day"),   # Q18a
    ("Jakie 5 dni w zeszłym miesiącu miało najmniejsze zużycie chłodni?", "day"),
    ("Pokaż 3 dni z najwyższym kosztem energii pasteryzatora w listopadzie", "day"),
    ("Podaj trzy doby o największym zużyciu chłodni", "day"),
    ("Najdroższy dzień mieszalnika w tym miesiącu", "day"),
    ("Top 5 dni pakowaczki pod względem kosztu, najdroższe na górze", "day"),
    ("W których godzinach chłodnia zużywa najwięcej energii?", "hour"),
    ("Które godziny wczoraj były najdroższe dla pasteryzatora?", "hour"),
    ("Pokaż 5 godzin z największym poborem mieszalnika w tym tygodniu", "hour"),
    ("KTORE 3 DNI LISTOPADA MIALY NAJWYZSZY KOSZT PAKOWACZKI", "day"),
    ("Top 3 dni pompy pod względem drgań", "day"),                                           # review 11.12: bez „naj…”
    ("Top 5 godzin chłodni według zużycia", "hour"),
])
def test_time_ranking_questions(text, unit):
    assert intents.time_ranking(text) == unit


@pytest.mark.parametrize("text", [
    "Ile energii zużył wczoraj pasteryzator?",
    "Która maszyna zużyła najwięcej energii w ostatnich 7 dniach?",                         # Q04: ranking maszyn (T2)
    "Na których maszynach bieg jałowy kosztował najwięcej w listopadzie?",                  # Q05
    "Jaka była wczoraj najwyższa temperatura łożyska pompy?",                               # Q14: T8 max
    "Jakie było najniższe napięcie na liczniku Finder w ostatnich 24 godzinach?",           # Q15
    "O której godzinie wczoraj moc pasteryzatora była najwyższa?",                          # chwila maksimum – T8
    "Kiedy pakowaczka zużyła najwięcej energii w listopadzie?",
    "Ile energii zużyła chłodnia przedwczoraj, godzina po godzinie?",                       # tabela godzinowa (T1)
    "Przygotuj raport CSV zużycia pakowaczki za listopad, dzień po dniu.",                  # T10
    "Które dni listopada były wolne od pracy?",                                             # bez stopnia najwyższego
    "Ile dni pompa pracowała w listopadzie?",
    "Jaki był średni dobowy koszt energii chłodni w dni robocze listopada?",                # Q18b: średnia, nie ranking
    "Za ile dni drgania pompy przekroczą próg alarmowy?",
    # review 11.12: chwila maksimum w innej formie (T8 / T5), okres z liczbą dni, przysłówki porządkujące odpowiedź
    "W którym dniu pompa miała najwyższą temperaturę łożyska?",
    "Którego dnia moc pakowaczki była najwyższa w tym tygodniu?",
    "Jaka była najwyższa temperatura łożyska pompy i którego dnia?",
    "Którego dnia pasteryzator miał najdłuższy postój w tym tygodniu?",
    "Jaki 3 dni temu był najwyższy pobór mocy chłodni?",
    "Ile kosztował mieszalnik przez ostatnie 7 dni z najdroższą strefą?",
    "Jaka była najwyższa moc chłodni w ostatnich 24 godzinach?",
    "W jakich godzinach pracowała wczoraj pompa? Najlepiej w tabeli.",
    "Które dni pompa miała alarmy? Najpierw najnowsze.",
])
def test_not_time_ranking_questions(text):
    assert intents.time_ranking(text) is None
