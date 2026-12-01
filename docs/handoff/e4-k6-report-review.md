# e4-k6 report review
Werdykt: **OK Z UWAGAMI** – jedna poprawka w `etap-4.md` przed akceptacją

Data: 2026-12-01. Raport `e4-k6-report.md`, `docs/decisions.md`, `docs/stages/etap-4.md` (`687559c`), produkcja `d9b7971`.
Reguła `≤` działa (panel żółty, dwa WARNING), K6-U1…U4 zrobione, migracja 018 bez `CASCADE` po sprawdzeniu zależności, pełny
zestaw 1013 / 0, produkcja 315 zapytań paneli / 0 błędów, bez luki w danych. Grafana 373 MiB (73 %) – limit zostaje.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| **K6R-U1 (do poprawy)** | `etap-4.md` (wiersz kryterium i tabela kroków, k4) podaje „arkusz Grzegorza 504,34 zł – zgodne”. **Grzegorz arkusza jeszcze nie liczył** (1.12: „sam tego nie liczyłem”); w review k5 zapisane jako otwarte | Zmienić na: „arkusz Grzegorza – **do wykonania**”; kryterium do tego czasu potwierdzone dwoma niezależnymi przeliczeniami (Claude Code i architekt). Wpis „zgodne” dopiero po wyniku od Grzegorza. Ta sama zmiana w `decisions.md`, jeśli tam jest |
| K6R-U2 | Restart bazy testowej (`recovery mode`) w jednym przebiegu – przyczyna nieustalona; bez `sudo` nie da się sprawdzić OOM | Grzegorz (ma `sudo`): `sudo journalctl -k --since "2026-12-01" \| grep -i -E "oom\|killed process"` – wynik do raportu zamknięcia. Jeśli OOM w `aip-test` – w etapie 5 limit bazy testowej z pomiarem (dotyczy tylko testów). Produkcja bez restartu – obserwacja, nie bloker |
| K6R-U3 | Pełna doba postojów pakowaczki 1.12 (6 postojów, model 103,8 min) | Dopisać do `etap-4.md` po północy, przed akceptacją Grzegorza; zrzut 08 pakowaczki wieczorem |

## Do akceptacji etapu (Grzegorz)

Zrzuty 08 (oś stanów 24 h i 7 dni „All”; wieczorem sama pakowaczka), 09 (status cennika żółty), 10 („Licznik na żywo”, Finder,
wiersz zwinięty i rozwinięty); arkusz 25.11 (`SUMA.ILOCZYNÓW` = 504,34 zł); polecenie OOM (K6R-U2). Potem akceptacja checklisty
`etap-4.md` i Word v4 (architekt).
