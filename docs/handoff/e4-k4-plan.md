# E4-k4 – plan (krótki): wdrożenie analityki na produkcję i kontrola dnia 25.11.2026

Data: 2026-11-30. Podstawa: `e4-k3-report-review.md` (D7 potwierdzone: strata = cały ciąg idle > 5 min; K3R-U1…U3),
`e4-k0-plan.md` (k4), K0-U2, K0-U4, K0-D4, K1R-U2. Produkcja dziś: `aa68e88` (sprzed E4-k1), 14 migracji, 6 kontenerów healthy,
realne zużycie `aip-*` ok. 800 MiB (TimescaleDB 582 MiB z pamięcią podręczną, Grafana 138 MiB, reszta < 30 MiB).
Bez `sudo` po mojej stronie, `.env` nieczytany (hasło dopisuje Grzegorz), do PLC nic nie pisane, smartWARE nietknięty.

## A. Przed wdrożeniem – kod (aip-test)

| # | Co | Pliki | Kontrola |
| --- | --- | --- | --- |
| A1 | **K3R-U1:** blokada w bazie wokół porcji doba × urządzenie (`pg_advisory_xact_lock(hashtext(device_id), dzień)`), wspólna dla pętli i `recompute`; odczyt `energy_1m`, zapis minut i doby w jednej transakcji | `services/analytics/src/analytics/{store,engine}.py` | test: dwa równoległe przebiegi tej samej doby (wątki) = wynik jak po jednym, bez błędu |
| A2 | `APP_ANALYTICS_PASSWORD` **wymagane (`:?`)** w `migrate` i `analytics` (review k2/k3) – commit wchodzi na produkcję dopiero po dopisaniu hasła do `.env` (B2) | `docker-compose.yml` | `docker compose config` na IPC z hasłem w `.env` |
| A3 | Instrukcja ops: usługa `analytics`, `recompute` przez `docker compose run --rm analytics python -m analytics.main recompute …` (osobny proces, nie `exec` w działającym kontenerze, M6), coroczna aktualizacja stawek i dni wolnych (grudzień), D7 „bieg jałowy w pracy > 5 min – liczony w całości” | `docs/ops/jumo-ipc-setup.md` | – |
| A4 | Zapytanie kontroli dnia niezależne od usługi i agregatów: energia na godzinę lokalną z surowych `measurements` (Σ moc × okres próbek / 3600), 24 wiersze × urządzenie, Wh z 3 miejscami → CSV | `docs/ops/kontrola-dnia.sql` | uruchomione na `aip-test` na danych syntetycznych |
| A5 | Testy: `tests/analytics`, potem **pełny zestaw raz** (z `slow`), **reviewer** (zmiana usługi i compose) | – | 0 failed |

## B. Wdrożenie na produkcję (po „ok”; kolejność wiążąca)

**Kryteria zatrzymania** (przerywam, przywracam poprzedni stan, raport): dane real < 18 wierszy/s dłużej niż 60 s po
zakończeniu restartu; kontener `aip-*` unhealthy > 2 min; błąd migracji; `aip-analytics` `memory.peak` > 90 % limitu
(115 MiB) albo unhealthy; błędy ingestu w logu.

| # | Krok | Kto | Kontrola |
| --- | --- | --- | --- |
| B1 | Zapis stanu przed: commit, `StartedAt` kontenerów, rozmiar bazy, kompresja (`scheduled`), real 20 / sim 29 wierszy/s, `docker stats` | ja | odczyty do raportu |
| B2 | Hasło: na IPC `umask 077; printf 'APP_ANALYTICS_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> ~/ai-predykcja/.env`, potem `grep -c '^APP_ANALYTICS_PASSWORD=' ~/ai-predykcja/.env` (= 1) i `stat -c %a ~/ai-predykcja/.env` (= 600); kopia linii do `.env` na laptopie | **Grzegorz** | wynik `grep -c` i `stat` w czacie (bez wartości) |
| B3 | `git pull --ff-only` → commit k4 | ja | `git log -1` |
| B4 | `docker compose up -d --build migrate` – migracja 015, rola `app_analytics` z logowaniem | ja | `schema_migrations` = 15, `rolcanlogin` = t, log migrate bez WARNING o haśle; `StartedAt` pozostałych bez zmian |
| B5 | Restart z nowym kodem i configiem (K0-U2): `docker compose up -d --build --no-deps ingest`, potem `collector`, potem `simulator` (święta od 24.12 → przeliczenie pamięci sum dobowych, K1R-U2). Broker bez restartu (sesja trwała ingestu – brak strat) | ja | luka real (ostatni wiersz przed / pierwszy po), 20 wierszy/s po restarcie; **czas startu symulatora** (log, pierwszy wiersz sim), luka sim, 29 wierszy/s |
| B6 | `--fill-gaps` dla luki sim: `simulator-tools … --devices meters` i `--devices pump` (cel 0 brakujących minut) | ja | log narzędzia: „po 0” |
| B7 | Migracja **016** `data_windows`: okno `deploy` z granicami luki real z bazy (`exclude_from_analytics` TRUE), `sim_backfill` dla `--fill-gaps` jeśli coś wysłano; `up -d --build migrate` | ja | `schema_migrations` = 16, okna w bazie |
| B8 | `docker compose up -d --build analytics` – pierwszy start liczy całą historię (sim od 14.11, Finder od 23.11, ok. 7 × 10⁴ minut) | ja | log: przebieg bez `BŁĄD`; **czas** i **`memory.peak`** z cgroup (K0-U4); healthy; `tariffs` zsynchronizowane; brak ostrzeżeń D16 dziś (stawki dystrybucji do 31.12 – ostrzeżenie pojawi się od 1.12, 30 dni przed końcem – oczekiwane) |
| B9 | Kontrola danych: liczba minut na urządzenie = minuty od pierwszej próbki; `no_data` tylko w znanych oknach (wgrania PLC, restart IPC, przerwy); `energy_daily` dla każdej doby; liczba zmian stanu na dobę z 14 dni (D4 – czy potrzebna histereza) | ja | tabela w raporcie |
| B10 | **Kontrola 25.11.2026** (kryterium etapu): koszt z aplikacji (`sim_pasteryzator`, Finder, cała flota); CSV z A4 → `docs/handoff/e4-k4-kontrola-2026-11-25.csv`; porównanie godzin aplikacja vs CSV (≤ 0,1 %); `within_resolution` z `energy_daily_check`; Finder: `meter_error_s`, `gap_s`, koszt zmierzony i szacunek osobno | ja | wyniki w raporcie; **Grzegorz**: arkusz `SUMA.ILOCZYNÓW` (kWh z CSV × cena godziny z `e4-decyzje.md`) → różnica ≤ 0,1 % |
| B11 | Pomiary: `docker stats` i `memory.current` wszystkich `aip-*` obok sumy limitów 2 688 MiB (K3R-U2), rozmiar bazy przed / po, E2-PLC1 ostatniej doby | ja | tabela w raporcie |
| B12 | Raport `e4-k4-report.md`, stop | ja | – |

**Powrót** (gdyby kryterium zatrzymania): `docker compose stop analytics` (tor danych nietknięty; tabele 015 zostają – addytywne);
regresja collectora / ingestu / symulatora: `git checkout aa68e88 -- services config` + `docker compose up -d --build --no-deps
ingest collector simulator`, potem powrót do `main` po wyjaśnieniu. Migracji nie cofamy (015/016 tylko dodają).

**Zrzuty:** paneli kosztów jeszcze nie ma (k5); Grzegorz dostaje CSV i liczby do arkusza. Opcjonalnie zrzut „Przegląd” po
restarcie (luka real widoczna jako adnotacja `deploy`).

## Ryzyka

| Ryzyko | Postępowanie |
| --- | --- |
| Długi start symulatora (przeliczenie sum dobowych od kotwicy) | mierzone; luka sim uzupełniana `--fill-gaps`; dane real nie zależą od symulatora |
| Pełne przeliczenie historii obciąża bazę i RAM usługi | porcje doba × urządzenie, `memory.peak` mierzony; kryterium 90 % |
| Ostrzeżenie D16 od 1.12 (dystrybucja, jakościowa do 31.12.2026) | oczekiwane; stawki 2027 dopisujemy, gdy URE zatwierdzi taryfy (grudzień); do tego czasu 2027 = 2026 z flagą `provisional` |
| `.env` bez hasła po `git pull` z `:?` | kolejność B2 → B3; `docker compose config` przed `up` |
