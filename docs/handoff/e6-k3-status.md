# E6 k3 – stan na nd 6.12.2026, 20:40 (notatka na granicy, nie raport)

Tura zakończona przed 21:00 wg U3. `aip-test` posprzątany o 20:35: bez kontenerów, wolumenów i procesów testów. Noc 21:45 bez zmian.

## Gotowe (commity `b2a719e`, `b9d3700`, `967537b`, wypchnięte)

- `src/chat/db.py` (READ ONLY + `SET LOCAL statement_timeout`), narzędzia T1–T11 w `src/chat/tools/`, 22 zapytania referencyjne
  w `tests/chat_reference.sql`, dane testowe `tests/chat/tooldata.py`.
- `tests/chat` na `aip-test`: **227 passed, 1 skipped** (skip = perf), 18:57, log `~/aip-e5k6-e6k3f.log`.
  Nowy test T7: powody braku prognozy `slope`, `weak_fit`, `target_reached` bez liczby dni.
- `tests/chat/test_tools_perf.py` (marker `perf`, `tests/run-perf.sh`):
  - rok danych: 24 mln wierszy surowych, 2,6 mln minut `energy_state_1m`;
  - 31 dni diagnostyki co 1 s (kod błędu, licznik błędów, wiek danych, `link_status`), 630 skompresowanych chunków;
  - pomiar czasu każdego zapytania narzędzia.

## Wynik perf (rok danych, log `~/aip-e6k3-perf2.log`)

- T1–T8, T10, T11 i T9 z `energy_daily` (90 dni, rok): każde wywołanie < 1,5 s.
  - Najwolniej: T4 1,4 s (`max(time)` w `measurements`), T3 0,9 s.
  - T2 i T8 mierzone na 92 dniach, bo dłuższe okresy blokuje limit z katalogu.
- **T9 z surowych danych (31 dni): przekroczony limit 5 s.**
  - Winowajcą nie są dane co 1 s. Te same zapytania z kodami i `link_status` na bazie z 31 dniami trwają 0,4 s
    (`~/aip-e6k3-perf31.log`).
  - Problem to zapytanie do widoku `energy_daily_check` (odchyłka całki od licznika): **10,2 s w narzędziu**.
  - W psql, jako `app_chat`, to samo zapytanie z parametrami trwa 0,27 s. Przyczyny tej różnicy jeszcze nie znam.

## Zostało (pn 7.12, po raporcie z nocy)

1. T9: ustalić, skąd 10 s w narzędziu, i poprawić. Kandydaci:
   - plan dla parametrów wiązanych przez psycopg;
   - kolejność zapytań w jednej transakcji.

   W razie potrzeby odchyłkę całki liczyć z `energy_daily` / `energy_1h` tylko dla zakresu.
2. Powtórzyć perf na roku danych (ok. 70 min, z tego samo ładowanie ok. 65 min).
3. Pełny zestaw testów repo na `aip-test`.
4. Raport `e6-k3-report.md` (≤ 1 strona). W nim:
   - U2: zdanie o 29 pominiętych testach;
   - odstępstwa:
     - szacunek z uzupełnieniem liczony dla całego okresu;
     - przedział T11 domknięty do średniej;
     - T9 > 31 dni z całych dób `energy_daily`;
     - L8 „wiersze na minutę” niezrobione.

k3 jest bez reviewera (Z4).
