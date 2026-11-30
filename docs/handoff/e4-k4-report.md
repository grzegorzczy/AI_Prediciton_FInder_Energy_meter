# E4-k4 – raport: wdrożenie analityki na produkcję, kontrola dnia 25.11.2026

Data: 2026-11-30. Plan `e4-k4-plan.md`, review `e4-k4-review.md` (K4-U1…U4). Produkcja: `aa68e88` → **`432a602`**. Bez `sudo`
po mojej stronie, `.env` nieczytany (hasło dopisał Grzegorz: `grep -c` = 1, `stat` = 600), do PLC nic nie pisane, smartWARE
i broker nietknięte. Czasy UTC.

## Wynik kryterium etapu (kontrola 25.11.2026)

| Pomiar | Wynik |
| --- | --- |
| Godziny aplikacja vs CSV z surowych `measurements` (5 liczników × 24 h) | największa różnica **0,0005 Wh / h (0,007 %)** – zaokrąglenie CSV do 0,001 Wh |
| Cena aplikacji vs tabela godzin z `e4-decyzje.md` | **120 / 120 godzin zgodne** |
| **Koszt floty** (koszt zmienny energii netto) | aplikacja **504,3412 zł** = CSV × cena godziny **504,3412 zł** (różnica 0,00000 %); 449,6689 kWh |
| `sim_pasteryzator` | 192,3183 kWh, **219,8557 zł** (zgodnie) |
| Finder | 168,573 Wh, **0,1774 zł** (+0,0008 % – zaokrąglenie CSV); pokrycie 0,99521; **`meter_error_s` 335 s, `gap_s` 79 s** (dwa wgrania programu PLC); szacunek z uzupełnieniem osobno: 169,385 Wh / 0,1783 zł |
| `within_resolution` (`energy_daily_check`) | **t** dla wszystkich 5 liczników (np. pasteryzator: całka 192 318,349 Wh, licznik +192 400 Wh) |

**Dla Grzegorza:** `docs/handoff/e4-k4-kontrola-2026-11-25.csv` (nagłówek w 1. linii – W2 review A sprawdzone poleceniem z nagłówka
`kontrola-dnia.sql`; 120 wierszy). W arkuszu: kWh = `energia_wh` / 1000 × cena godziny (0–7 0,8671; 7–8 1,0865; 8–11 1,2322;
11–16 1,0865; 16–21 1,2322; 21–22 1,0865; 22–24 0,8671), `SUMA.ILOCZYNÓW` na urządzenie i flotę → różnica ≤ 0,1 %.

## Część A (kod) – `dc81c43`, `432a602`

- **A1 K3R-U1:** odczyt `energy_1m`, zapis minut i doby w jednej transakcji z `pg_advisory_xact_lock(hashtext(device_id), dzień)`.
  Test bezpośredni (W1 review A): blokada trzymana przez inną sesję – porcja czeka i nic nie zapisuje, po zwolnieniu liczy; test
  dwóch równoległych przebiegów = wynik jednego (z kontrolą zawieszenia wątków).
- **A2:** `APP_ANALYTICS_PASSWORD:?` w `migrate` i `analytics` (po dopisaniu hasła). **A3:** sekcja ops „Analityka energii”
  (recompute przez `docker compose run --rm`, ponowienie przy `lock timeout`, coroczna aktualizacja, D7 „liczony w całości”).
  **A4:** `docs/ops/kontrola-dnia.sql` (`\set QUIET on` – W2) + test: zapytanie = usługa godzina po godzinie (doby 24 i 25 h).
- **A5:** pełny zestaw z `slow`: **956 passed, 6 skipped, 0 failed** (40 min 57 s); po poprawkach review A `tests/analytics`
  139 passed; `tests/db` z migracją 016: 153 passed. Reviewer: bez blokujących; W1, W2 i drobne poprawione.

## Część B (produkcja)

| Krok | Wynik |
| --- | --- |
| B1 stan przed | `aa68e88`, 6 × healthy, 14 migracji, baza 1 535 MB, kompresja `t`, real 20,0 / sim 29,0 wierszy/s, rola `app_analytics` – brak |
| B2 hasło | Grzegorz (polecenie z K4-U1: podpowłoka, nowa linia) |
| B3 `git pull` | `dc81c43`; `docker compose config -q` – OK (hasło widoczne dla compose) |
| B4 migracja 015 | `applied 015_analytics.sql`, 15 migracji, `app_analytics` LOGIN, limit 5; bez WARNING o haśle; `StartedAt` pozostałych bez zmian |
| B5 restart (skrypt odłączony od ssh, K4-U2) | ingest 17:13:42 – **bez luki** (sesja trwała brokera); collector 17:14:27, healthy po 12 s – **luka real 3,2 s** (17:14:26.354–17:14:29.555); simulator 17:15:12, healthy po 62 s – **start 54,2 s** (przeliczenie pamięci sum dobowych po zmianie świąt, K1R-U2), **luka sim 56 s** (17:15:11–17:16:07); po każdym kroku real 20,0/s, na końcu sim 29,0/s |
| B6 `--fill-gaps` | liczniki: przed 12 minut urządzeń, wysłano 4 320 wiadomości, **po 0**; pompa: 0 |
| B7 migracja 016 | okna `deploy` (luka real 3,2 s, wykluczone) i `sim_backfill` (praca narzędzia 17:17:51–17:18:04, adnotacja); 16 migracji, 21 okien; test granic w `test_data_windows.py` |
| B8 `analytics` | start 17:30; **pierwszy przebieg (cała historia): 5 urządzeń, 106 362 minuty, 76 dób w 71,8 s**; potem co minutę 605 minut (2 h × 5) w 0,6–0,7 s; **`memory.peak` 36 MiB (28 % limitu)**, bieżąca 27 MiB; healthy cały czas; **najdłuższy wiek znacznika health 56 s** (między przebiegami; limit 180 s, K4-U3); `tariffs` 15 wierszy; brak WARNING / ERROR (ostrzeżenie D16 – od 1.12, oczekiwane) |
| B9 dane | **pełna siatka**: minuty = minuty od pierwszej próbki (Finder 9 773 od 23.11 22:38, każdy sim 24 151 od 13.11 23:00); `no_data` tylko Finder (477 min) i tylko w znanych oknach: testy 23.11 (PLC offline, Stop programu), zanik zasilania 23.11 23:17–24.11 06:53, collector zatrzymany 24.11 11:04–11:18; sim – 0; ceny tymczasowe – 0; `energy_daily` 76 dób (70 ze szacunkiem; bez: 5 dób bieżących i 23.11 Findera < 0,5 pokrycia) |
| B9 D4 histereza | zmiany stanu na dobę: chłodnia 124 (cykl sprężarki 14/9 min w modelu), mieszalnik 163 (wsady 8 min z pauzą 2 min), pasteryzator i pakowaczka 6, Finder 1,4 – to cykle procesu, nie migotanie progów → **histereza niepotrzebna** |
| B9 bieg jałowy | strata 0 min: w modelach sim idle w pracy występuje tylko w przerwach (pasteryzator, pakowaczka) i w pauzach mieszalnika 2 min (< 5 min) – zgodnie z D7 |

## Pamięć i baza (B11, K3R-U2)

| Kontener | bieżąca | w tym anon | szczyt | limit |
| --- | --- | --- | --- | --- |
| `aip-analytics` | 27 MiB | 26 MiB | 36 MiB | 128 MiB |
| `aip-timescaledb` | 1 510 MiB | 15 MiB | 1 536 MiB | 1 536 MiB (pamięć podręczna plików, K7B-D2) |
| `aip-grafana` | 138 MiB | 135 MiB | **390 MiB (76 %)** od restartu 29.11 | 512 MiB |
| `aip-ingest` / `aip-collector` / `aip-simulator` / `aip-mosquitto` | 27 / 23 / 22 / 2 MiB | – | 37 / 33 / 32 / 7 MiB | 128 / 128 / 128 / 64 MiB |

Suma limitów 2 688 MiB (stałe 2 624 + migrate 64); realnie: pamięć anonimowa procesów `aip-*` ok. **250 MiB**, z pamięcią podręczną
bazy ok. 1,75 GB; host: używane 1,6 GB z 15,7 GB. Recompute przez `compose run` dokłada chwilowo do 128 MiB limitu. Grafana
76 % szczytu – poniżej progu 80 % (K7B-D3), obserwujemy (panele kosztów w k5 dołożą zapytań). Baza 1 535 → **1 661 MB**
(`energy_state_1m` 40 MB przed kompresją, `energy_daily` 96 kB, reszta – przyrost pomiarów w ciągu 2,5 h i `--fill-gaps`).

## Uwagi

- K4-U4 nie dotyczy: powrotu nie było, klon produkcji czysty na `432a602`.
- Ssh zrywało się kilka razy w czasie testów – kroki produkcji szły skryptami odłączonymi (`setsid nohup`), wynik z logów
  `~/aip-k4/b5.log`, `b8.log` (K4-U2).
- Przy B9 jedno moje zapytanie kontrolne miało błąd typu (`round` na double) – powtórzone z rzutowaniem.
- **Zrzut dla Grzegorza (review k4):** „Przegląd” z zakresem 30.11 17:10–17:20 – adnotacja `deploy` na luce real 3,2 s.

## E2-PLC1 (K0-D3)

29.11 (ostatnia pełna doba): 360 s = **0,417 %** (< 1 %). 25.11: 335 s = 0,39 %.

## Dalej

k5 – Grafana „Koszty i stany”. Czekam na review, wynik arkusza Grzegorza i „ok”.
