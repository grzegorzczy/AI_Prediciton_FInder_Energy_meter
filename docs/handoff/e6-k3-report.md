# E6 k3 – narzędzia T1–T11 i zapytania referencyjne (raport, 7.12.2026)

Plan: rozdz. 3 `e6-k0-plan.md` (k3), tryb wg planu do wyjazdu v2 (bez reviewera – Z4). Produkcja bez zmian.

## Co zrobione

- `services/chat/src/chat/db.py` – połączenie roli `app_chat` w transakcji READ ONLY z `SET LOCAL statement_timeout`.
- Narzędzia **T1–T11** w `services/chat/src/chat/tools/`. Liczby i okresy liczy kod, model tylko wybiera narzędzie.
- 22 zapytania referencyjne w `tests/chat_reference.sql`, dane testowe `tests/chat/tooldata.py`; test T7 sprawdza powody braku
  szacowanej liczby dni do przekroczenia progu (`slope`, `weak_fit`, `target_reached`) – wtedy bez liczby dni.
- `tests/chat/test_tools_perf.py` (marker `perf`, `tests/run-perf.sh`): rok danych (24 mln wierszy surowych, 2,6 mln minut
  `energy_state_1m`, 31 dni diagnostyki co 1 s w 630 skompresowanych chunkach), czas każdego zapytania narzędzia.
- **Poprawka T9 (7.12): `jit = off` dla ról `app_chat` i `app_chat_sql`** (`db/migrate.py`, `CHAT_PLANNER_SETTINGS`) + test regresji
  w `tests/db/test_migration_021.py` (plan bez sekcji JIT nawet przy `jit_above_cost = 0`).

## T9 – przyczyna 10 s (diagnoza 7.12 na bazie z rokiem danych, log `~/aip-e6k3-diag.log`)

| Wariant (`energy_daily_check`, Finder, 31 dni) | Czas | JIT |
| --- | --- | --- |
| droga narzędzia (psycopg, parametry), `jit` domyślnie | 10,4 s | 413 funkcji, 10,3 s kompilacji (optymalizacja 5,5 s, emisja 4,5 s) |
| to samo, `SET LOCAL jit = off` | 0,05 s | brak |
| stałe w SQL, `jit` domyślnie | 10,0 s | jak wyżej |
| psycopg ×12 na jednym połączeniu, `jit` off | 0,08 s; po przejściu na plan przygotowany 0,04 s | brak |
| `PREPARE` + `EXECUTE` ×6, potem plan ogólny (także wymuszony) | 10,2–10,4 s każde | jak wyżej |

- **Winny jest JIT, nie plan ogólny.** Plan obejmuje 111 chunków (filtr po `bucket AT TIME ZONE …` nie wyklucza chunków przy planowaniu),
  koszt przekracza `jit_above_cost`, a kompilacja 413 funkcji trwa 10 s. `statement_timeout` jej nie przerywa – zapytanie kończy się
  po ok. 10 s. Moje 0,27 s w psql z 6.12 miało `SET jit = off`.
- Hipoteza architekta sprawdzona w obu częściach: JIT – potwierdzony; plan ogólny – nie szkodzi (przy `jit = off` nawet szybszy),
  więc **`plan_cache_mode` zostaje domyślne**, a `prepare_threshold` bez zmian. Zmiana jest jedna i dotyczy tylko ról czatu.

## Testy

- `tests/db/test_migration_021.py` z poprawką: **25 passed** (log `~/aip-e6k3-jit-021.log`).
- Perf, próba 45 dób (z `jit = off`): **1 passed** w 26 min; T9 31 dni surowych: Finder 435 / 390 ms, wszystkie 537 / 441 ms
  (pierwsze / drugie wywołanie).
- **Perf, rok danych (`~/aip-e6k3-perf4.log`): 1 passed** w 1 h 11 min (ładowanie danych ok. 63 min, baza 579 MB). Wszystkie
  wywołania T1–T11 poniżej limitu 5 s; najwolniejsze:

  | Wywołanie | Pierwsze / drugie |
  | --- | --- |
  | T4 stan wszystkich | 58 ms / **1515 ms** (uwaga niżej) |
  | T3 poza pracą, wszystkie, 92 dni | 925 / 873 ms |
  | T10 CSV stany, 92 dni | 640 / 776 ms |
  | T5 stany pasteryzatora, 92 dni | 611 / 630 ms |
  | T9 wszystkie, 31 dni surowych | 492 / 582 ms |
  | T9 Finder, 31 dni surowych (kody) | 507 / 427 ms |
  | T9 wszystkie, rok (`energy_daily`) | 216 / 117 ms |

  Zapytań ≥ 0,5 s: 9 – po dwa (pierwsze i drugie wywołanie): T3 minuty biegu jałowego, T5 i T10 `machine_states` przez 92 dni,
  T5 przedziały pracy pompy; jedno w T4 (niżej).
- **Uwaga T4 (bez zmian w kodzie):** drugie wywołanie 1,5 s przy pierwszym 58 ms – całość w jednym zapytaniu
  `max(time) FROM measurements … AND time <= now AND time > now - okno`. Przypuszczenie, niesprawdzone: po kilku wykonaniach
  na tym samym połączeniu psycopg przechodzi na zapytanie przygotowane, a plan ogólny nie wyklucza chunków przy planowaniu
  (630 skompresowanych). Mieści się w limicie 5 s; sprawdzę przy okazji k4 (w czacie jedno połączenie obsługuje wiele pytań).
- **Pełny zestaw repo na `aip-test` (`tests/run-tests.sh`, `~/aip-e6k3-full.log`): 1467 passed, 30 skipped** w 40 min 49 s.
  U2: pomijane **30** = 23 panele Grafany (bez `AIP_SLOW_PANELS`), 3 `energy_perf`, 2 `sim_perf_cache`, 1 e2e uzupełniania
  historii symulatora i **1 nowy z k3** – `test_tools_perf.py` (marker `perf`, uruchamiany osobno przez `tests/run-perf.sh`,
  wyniki wyżej).

## Odstępstwa od planu k3

1. Szacunek z uzupełnieniem liczony dla całego okresu.
2. Przedział T11 domknięty do średniej.
3. T9 powyżej 31 dni – z całych dób `energy_daily`, bez rozbicia na kody błędów (jak U2 dla danych surowych).
4. L8 („wiersze na minutę”) niezrobione.

## Do decyzji

Brak. Krok gotowy do review architekta.
