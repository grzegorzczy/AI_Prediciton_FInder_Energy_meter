# E4-k2 – raport: migracja 015 (rola analityki, tabele, funkcje), K1R-U1

Data: 2026-11-30. Plan: `e4-k0-plan.md`, review `e4-k1-report-review.md` (K1R-U1). Produkcja nietknięta (migracja 015 wchodzi w k4).
Bez `sudo`, `.env` nieczytany, do PLC nic nie pisane. Czasy UTC.

## Co powstało

| Część | Pliki | Opis |
| --- | --- | --- |
| **Migracja 015** | `db/migrations/015_analytics.sql` | transakcyjna, **bez ręcznego `refresh`** (K1R-U1). `energy_state_1m` (hypertable, chunk 7 dni, kompresja po 14 dniach, retencja 365 dni); `energy_daily` (bez retencji, K0-D1); `tariffs` (składnik × wersja × strefa, D8); funkcja `machine_states(p_from, p_to, p_device)` (D2); `energy_1m_calc_range`, `reactive_1h_calc_range` (K6-U4); uprawnienia (D13) |
| **Reguły danych w schemacie** | j.w. | `CHECK`: pokrycie < 0,5 ⇔ `no_data`; brak próbek ⇔ energia NULL (nigdy 0), koszt i średnia spójne z energią; `idle_waste` tylko idle w pracy; `meter_error_s + gap_s ≤ 60`; szacunek doby tylko przy pokryciu ≥ 0,5; doba 82 800 / 86 400 / 90 000 s; spójność NULL energia–koszt w dobie |
| **Rola `app_analytics`** | `db/migrate.py`, `docker-compose.yml`, `.env.example` | tworzy `migrate.py` przed migracjami: **bez `APP_ANALYTICS_PASSWORD` – `NOLOGIN`** (WARNING; produkcja przed k4 działa jak dotąd), z hasłem – `LOGIN`, `CONNECTION LIMIT 5`, `statement_timeout 120s`, `idle_in_transaction 60s`, `lock_timeout 10s` (K0-U4). `SELECT` na `measurements`, `devices`, `data_windows`, agregatach energii (w tym `energy_ext_1m` – potrzebny `energy_ext_1h` w trybie real-time), zapis tylko do 3 tabel analityki; `app_reader` – `SELECT` na nowych tabelach i funkcjach; `app_writer` – bez dostępu |
| **K1R-U1** | `tests/dbtools.py` (`run_migrate_process`), `tests/conftest.py`, `tests/grafana/{conftest,demo}.py`, `tests/db/test_energy_perf.py` | migrate w testach: jedno ponowienie wyłącznie przy „concurrent refresh” (migracje wznawialne); wszystkie 4 miejsca wywołania. Na produkcji – opis w `jumo-ipc-setup.md` (pierwsza instalacja: ponowić `up`) |
| **Dokumentacja** | `docs/data-model.md`, `docs/ops/jumo-ipc-setup.md` | sekcja „Analityka energii (015)”: tabele, funkcje, rola; `machine_states` jako funkcja, nowa `tariffs`; trzy role w bazie |

## K6-U4 – zamienniki wolnych widoków: pomiar (`run-perf.sh`, rok danych: 8,2 mln wierszy, 521 599 minut)

Pierwsza wersja (funkcje SQL, granica odczytu z CTE) była **wolniejsza od widoku**: `energy_1m_calc_range` 24 h przekroczyło 2 h
(zatrzymane). Przyczyna: granica zakresu nie była stałą, więc TimescaleDB nie wykluczał chunków. Poprawka: **plpgsql** – najpierw
jedna skalarna granica (ostatni odczyt licznika przed `p_from`, szukany najwyżej 31 dni wstecz), potem zapytanie z granicami jako
stałymi (`EXECUTE format(… %L)`). Różnica wobec widoku tylko po przerwie w odczytach licznika > 31 dni (pierwsze wiaderko jak
pierwsze w historii) – opisane w migracji.

| Zapytanie (rok danych) | Mediana |
| --- | --- |
| `energy_1m_calc_range` 24 h / 7 dni / 24 h wszystkie urządzenia | **113 / 275 / 153 ms** (widok `energy_1m_calc` 24 h: 2,7 s, na danych perf; wcześniej ok. 17 s) |
| `reactive_1h_calc_range` 30 dni / wszystkie urządzenia | **38 / 38 ms** |
| dotychczasowe zapytania (minuty z `LAG`, `energy_1h_calc`, `energy_daily_check`) | bez zmian: 8–112 ms |

Wynik funkcji = widok: 24 h Findera – 1 294 wiersze i suma przyrostów 2 200 Wh w obu; testy równoważności na danych z luką i resetem
licznika (wszystkie kolumny, kilka zakresów, także `p_device` NULL).

## Testy

- Pierwszy przebieg `tests/db tests/ingest tests/grafana tests/analytics tests/config`: **570 passed, 2 failed** – brak `SELECT`
  na `energy_ext_1m` (dopisany w 015) i `%` w moim teście (placeholder psycopg).
- Po poprawkach: `test_analytics_schema`, `test_roles`, `test_migrations`, `test_energy_policies` – **51 passed**; perf –
  **3 passed** (po poprawce typu parametru w moim zapytaniu pomiarowym).
- Nowe testy (`tests/db/test_analytics_schema.py`): uprawnienia `app_analytics` (odczyt źródeł, zapis tylko do swoich tabel, brak
  zapisu do `measurements` / `devices` / `data_windows`, brak `CREATE`), `app_reader` (odczyt, bez zapisu), `app_writer` (bez
  dostępu), rola bez hasła = `NOLOGIN` i migracja przechodzi, 10 naruszeń reguł minuty, kompresja / retencja / chunk, **upsert do
  skompresowanego chunka kontem `app_analytics`** (U1 reviewera), szacunek doby i długość doby, `machine_states` (wyspy, przycięcie),
  funkcje = widoki.
- **Uwaga o przebiegu:** pierwszy pomiar perf przekroczył limit pętli czekania, a ja zmieniłem w tym czasie worktree na IPC
  i uruchomiłem drugi przebieg – oba się zderzyły (wspólny projekt `aip-test`). Od tego czasu: jeden przebieg naraz, worktree
  nietknięty do końca przebiegu. Połączenie Tailscale zrywało się kilka razy (pętle przerwane zgodnie z zasadą, wynik sprawdzony).

## Reviewer

Bez blokujących. Ważne: **U1** upsert do skompresowanego chunka tylko jako superuser → test kontem `app_analytics` (przechodzi);
**U3** brak pomiaru obu funkcji < 1 s → dopisane do perf, wykazane (i wykryta wolna pierwsza wersja); **U2** `meter_error_s` może
przekroczyć 60 przy jitterze (61 próbek w minucie) → **k3**: usługa przycina do 60 s i test. Drobne poprawione: hasło analytics we
wszystkich wywołaniach migrate w testach (rola globalna dla klastra), role w `data-model.md`, `CHECK` spójności NULL i liczby minut
w `energy_daily`, opis pierwszej instalacji. Na później: w k4 `APP_ANALYTICS_PASSWORD` w `migrate` jako wymagane (`:?`), żeby brak
hasła po wdrożeniu nie zdejmował logowania po cichu; `machine_states` – opis w Grafanie / czacie, że przedziały są przycięte do zakresu.

## Do decyzji Grzegorza

- **`CLAUDE.md`, sekcja „Architektura”** wymienia `machine_states` jako tabelę; po D2 to funkcja nad `energy_state_1m`.
  Proponuję zmianę jednego słowa w liście tabel (CLAUDE.md zmieniam tylko na Twoje polecenie).

## E2-PLC1 (K0-D3)

29.11 (ostatnia pełna doba lokalna): 360 s błędów RS485 = **0,417 %** (< 1 %).

## Dalej

k3 – usługa `analytics` (z U2: przycięcie `meter_error_s`; pełna siatka minut K0-U1). Czekam na review i „ok”.
