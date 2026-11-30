# E4-k3 – raport: usługa analytics, blokada aip-test

Data: 2026-11-30. Review k2: `e4-k2-report-review.md` (K2R-U1…U3). Produkcja nietknięta (wdrożenie – k4). Bez `sudo`, `.env`
nieczytany, do PLC nic nie pisane. Czasy UTC.

## 1. Pełny zestaw testów przed k3 (K2R-U1)

`5af0d6d` (cały k2, przed pierwszą zmianą k3): **908 passed, 6 skipped (pomiary wydajności), 0 failed** w 38 min 37 s,
z `AIP_SLOW_PANELS=1`. Błędów przypisanych do k2 brak.

## 2. Blokada `aip-test` (K2R-U2)

`tests/aip-test-lock.sh` (`flock` na `/tmp/aip-test.lock`, deskryptor 9) wczytywany przez `run-tests.sh`, `run-perf.sh`,
`tests/ops/guard-test.sh`. Sprawdzone na IPC: drugi przebieg w trakcie pierwszego kończy się od razu **kodem 75** z komunikatem
„aip-test zajęty…”, pierwszy przebiega dalej. Pętle w tle `guard-test.sh` zamykają deskryptor (`exec 9>&-`), żeby nie trzymały
blokady po zabiciu skryptu. `run-demo.sh` używa osobnego projektu `aip-demo` – bez blokady. Uwaga: `AIP_PERF_KEEP=1` zostawia bazę
`aip-test` po zwolnieniu blokady (świadomie – do ręcznych eksperymentów).

## 3. Usługa `analytics`

| Plik | Co robi |
| --- | --- |
| `compute.py` | minuta wg modelu planu: pokrycie, `meter_error_s` (przycięte do 60 s – U2 k2), `gap_s`, energia z obecnych próbek (brak = NULL), stan (`no_data` < 0,5), kategoria, zmiana, typ dnia, strefa, cena, koszt; bieg jałowy jako strata (cały ciąg idle w pracy dłuższy niż `idle_waste_after_min`); pełna siatka minut (K0-U1) |
| `engine.py` | porcje doba lokalna × urządzenie; pętla: od (ostatnia minuta − 2 h) do teraz − 2 min, pierwszy start = cała historia; zapas wstecz i w przód dla ciągów idle na granicy porcji; błąd jednego urządzenia nie zatrzymuje pozostałych (W1); urządzenie bez meta / wyłączone – WARNING raz |
| `store.py` | odczyt `energy_1m` (klucze minut w UTC), upsert minut tylko przy zmianie (`IS DISTINCT FROM`), doba w SQL (pokrycie / długość doby K0-U8, szacunek **tylko dla doby zamkniętej**, wg stanu i składnika, bieg jałowy, poza pracą i moc bazowa tylko `shifts` K0-U6, mediana bez minut `no_data`, `mixed` przy mieszanych wersjach configu, doba bez minut – bez zapisu), synchronizacja `tariffs` (jedna transakcja) |
| `main.py`, `health.py` | błędny config albo brak hasła = kod 2 (usługa nie startuje); czekanie na bazę (U4); WARNING przy zmianie configu bez `recompute` (D3) i 30 dni przed końcem stawek lub listy świąt (D16, K0-U5) – przy starcie i raz na dobę; `recompute --from --to [--device]` (strefa wymagana); `SIGTERM` przerywa długi przebieg po porcji; health odświeżany po udanym przebiegu, po 5 przebiegach z rzędu bez wyniku – unhealthy |
| `Dockerfile`, `docker-compose.yml` | obraz jak ingest (`python:3.12.16-slim`, użytkownik bez uprawnień), `aip-analytics`: 128 MiB, `read_only`, `cap_drop: ALL`, healthcheck; `APP_ANALYTICS_PASSWORD:-` **do k4** (`:?` wywracałoby każde polecenie compose na produkcji przed dopisaniem hasła; usługa bez hasła kończy się kodem 2) |
| `tests/config/test_compose_limits.py` | budżet sumy limitów 2 560 → **2 688 MiB** (decyzja k0-review: 2 624 stałe + `migrate` 64) – zapas 0 |

Obraz zbudowany na IPC, `python -m analytics.config --check` w obrazie: OK (5 liczników, 6 składników); bez hasła – kod 2
z komunikatem. Obraz tymczasowy usunięty.

## 4. Testy

- Nowe: `tests/analytics/test_compute.py` (obowiązkowe z e4-decyzje pkt 5: epizod 4 s → stan bez zmian, 56 s pokrycia, 4 s błędu;
  minuta z samymi błędami → `no_data`, energia NULL; PLC offline → `gap_s`; jitter; progi i granice; pokrycie 0,5; kategoria,
  strefa, cena, koszt, stawka tymczasowa 2027; bieg jałowy: 6 min = strata, 5 min nie, przerwa i dziura przerywają ciąg, `always`
  bez straty; siatka dób 23/24/25 h), `test_engine_db.py` (konto `app_analytics`: doba z przerwą 30 min i epizodami RS485 →
  1 440 wierszy, `gap_s` 1 800, `meter_error_s` = liczba statusów ≠ 0, doba w `energy_daily`; idempotencja; spóźnione dane
  w oknie 2 h; doby 25 h i 23 h bez `no_data`; szacunek tylko dla doby zamkniętej; ciąg idle przez granicę porcji = jeden
  przebieg; błąd jednego urządzenia; synchronizacja taryfy), `test_main.py` (kody 2 i 1, walidacja CLI, health),
  `test_grafana_sim_panels.py::test_e4_analytics_on_the_simulator_history` (`slow`).
- Pierwszy przebieg k3: 185 passed. Po poprawkach review: 196 passed; **pełny zestaw z `slow` (W4): 953 passed, 6 skipped,
  0 failed** w 40 min 17 s.
- **Historia symulatora (W3):** 4 liczniki × 120 minut (2 h co 1 s) w 0,5 s; pełna siatka, energia = całka z `energy_1m`
  (rel. 1e-9), koszt = Σ energia × cena. Przyrost RSS procesu testu: 0,0 MiB – **nie jest pomiarem kontenera**; `memory.peak`
  kontenera przy pełnym przeliczeniu historii produkcji (14 dni sim, Finder od 23.11) mierzę w k4 (K0-U4).

## 5. Reviewer

Bez blokujących. Ważne, poprawione: **W1** błąd jednego urządzenia zatrzymywał flotę przy „healthy” → izolacja urządzeń,
unhealthy po 5 przebiegach bez wyniku; **W2** szacunek doby bieżącej był prognozą do końca doby → tylko dla doby zamkniętej;
**W3** przebieg na historii sim (pamięć kontenera – k4); **W4** pełny zestaw po k3. Drobne, poprawione: M1 klucze minut w UTC
(test dób DST bez `no_data`), M2 zapas w przód dla ciągów idle (test granicy porcji), M3 błędy bazy w ostrzeżeniach i starcie,
M4 WARNING raz, M5 `SIGTERM` po porcji, M7 `mixed`, M8 zapis tylko zmian, M9 `exec 9>&-`, mediana bez `no_data`.
Na k4: M6 `recompute` – przez `docker compose run --rm analytics …` (osobny proces, nie `exec` w działającym kontenerze),
instrukcja w ops. **K2R-U3** nie dotyczy k3: usługa liczy energię z całki `energy_1m`, nie używa funkcji zakresowych ani
przyrostów licznika – WARNING przeniesiony do miejsc, które ich używają (kontrola dnia w k4, `within_resolution` w k5).

## Do decyzji (architekt / Grzegorz)

- **D7 – co jest stratą:** kod liczy jako stratę **cały ciąg** biegu jałowego w pracy dłuższy niż 5 min (np. 8 min idle = 8 min
  straty). Alternatywa: tylko minuty od 6. (8 min idle = 3 min straty). Proszę o potwierdzenie.

## E2-PLC1 (K0-D3)

29.11: 360 s = **0,417 %** doby (< 1 %).

## Dalej

k4 – wdrożenie: hasło `APP_ANALYTICS_PASSWORD` (polecenia podam), `:?` w compose, migracja 015, restart collector / ingest /
simulator (K0-U2, K1R-U2: start symulatora z przeliczeniem pamięci sum), `analytics`, przeliczenie historii z `memory.peak`,
kontrola 25.11 (CSV). Czekam na review i „ok”.
