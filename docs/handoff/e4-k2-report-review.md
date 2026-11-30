# e4-k2 report review
Werdykt: **OK Z UWAGAMI**

Data: 2026-11-30. Raport `e4-k2-report.md` (`e27e2c6`). Migracja 015 zgodna z D2, D13, K0-D1, K0-D2, K0-U4, K1R-U1. Reguły zasady
nadrzędnej (`no_data` przy pokryciu < 0,5, brak próbek = NULL, nie 0) wymuszone `CHECK` w schemacie – lepiej niż tylko w kodzie.
Dobre wykrycie wolnej pierwszej wersji funkcji: 24 h 2,7 s → 113 ms, 30 dni biernej 38 ms (próg 1 s spełniony z zapasem).

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| K2R-U1 | Po poprawkach uruchomiono tylko testy schematu, ról i migracji (51) + perf (3); pierwszy szerszy przebieg (570 / 2 failed) nie obejmował `collector` i `simulator`, a pełnego zestawu po poprawkach nie było. Krok zmieniał migracje i harness testów (4 miejsca `migrate`) – zasada: pełny zestaw raz na krok | Pełny zestaw (wszystkie katalogi `tests/`, jeden przebieg naraz) **na początku k3, przed pierwszą zmianą kodu k3**; wynik jako pierwsza pozycja raportu k3. Błąd przypisany do k2 = poprawka w k3 z opisem |
| K2R-U2 | Zderzenie dwóch przebiegów na `aip-test` (wspólny projekt) – ustalenie „jeden przebieg naraz” jest dziś tylko dyscypliną | Blokada w skryptach testów: `flock` na pliku blokady na IPC w każdym wejściu do `aip-test` (testy, perf, demo); drugi przebieg kończy się od razu czytelnym komunikatem. W k3 |
| K2R-U3 | Różnica funkcji zakresowych wobec widoku po przerwie w odczytach licznika > 31 dni | Akceptowane (opisane w migracji). W k3: gdy usługa trafi na taki przypadek – WARNING z urządzeniem i datą, bez cichej zmiany przyrostu |

## Decyzje

- **`CLAUDE.md` – `machine_states`: zmienić na „funkcja nad `energy_state_1m`”** (propozycja architekta; to korekta opisu zgodna
  z D2, nie zmiana architektury). Przy okazji w tej samej linii dopisać nowe tabele `energy_state_1m`, `energy_daily`. Wiążące po
  „ok” Grzegorza.
- Na k4 przyjęte z raportu: `APP_ANALYTICS_PASSWORD` wymagane w `migrate` (`:?`) po wdrożeniu; do k3: przycięcie `meter_error_s`
  do 60 s (U2 reviewera), pełna siatka minut (K0-U1).

## Liczby

E2-PLC1 (K0-D3): 29.11 – 360 s = 0,417 % doby (< 1 %). Rok danych perf: 8,2 mln wierszy, 521 599 minut.
