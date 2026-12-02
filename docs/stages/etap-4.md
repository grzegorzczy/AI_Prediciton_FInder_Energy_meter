# Etap 4 – analityka energii: stany maszyn, koszty, zmiany, pobór poza pracą

Stan: **ZAKOŃCZONY** (2.12.2026; checklista 14/14 zaakceptowana przez Grzegorza, dokumentacja Word v4: `AI_Predykcja_dokumentacja_v4.docx`). Plan i przebieg: `docs/handoff/e4-decyzje.md`, `e4-k0-plan.md` … `e4-k6-report.md`.
Decyzje: [`docs/decisions.md`](../decisions.md). Eksploatacja: [`docs/ops/jumo-ipc-setup.md`](../ops/jumo-ipc-setup.md),
Grafana: [`docs/grafana.md`](../grafana.md), model danych: [`docs/data-model.md`](../data-model.md).

## Cel i „gotowe, gdy” (docs/plan.md)

| Cel | Gotowe, gdy | Stan |
| --- | --- | --- |
| Stany off/idle/run, koszty, zmiany, pobór poza pracą | **Koszt jednego dnia zgadza się z ręcznym wyliczeniem** | **Spełnione – trzy niezależne przeliczenia** doby kontrolnej 25.11.2026 (decyzja Grzegorza 1.12): (1) Claude Code – aplikacja **504,3412 zł** = CSV z surowych pomiarów × cena godziny **504,3412 zł** (różnica 0,000 %); (2) architekt – CSV × ceny godzin, to samo; (3) pulpit „Koszty i stany” dla doby 25.11 ([zrzut 11](../images/etap4/11-koszty-doba-kontrolna-2026-11-25.png)): urządzenia 219,86 / 152,99 / 74,49 / 56,83 / 0,18 zł, strefy (252,98 + 251,37) i zmiany = **504,34 zł**. Ręczny arkusz pominięty decyzją Grzegorza (punkt 13) |

## Co powstało

- **Usługa `aip-analytics`** (`services/analytics`, 128 MiB, konto bazy `app_analytics`): co minutę dla każdego licznika
  stan (`off` / `idle` / `run` / `no_data`), kategoria czasu (praca / przerwa / poza pracą, zmiana), strefa i cena taryfy
  (składniki), energia z całki mocy i **koszt zmienny energii netto**, sekundy błędu licznika i luk. Strata biegu jałowego (D7),
  doby lokalne 23 / 24 / 25 h, szacunek z uzupełnieniem dla dób zamkniętych. CLI `recompute`. Ostrzeżenia o końcu stawek
  i listy dni wolnych (reguła ≤ 30 dni).
- **Config:** `config/site.yaml` (kalendarz, dni wolne do 2027, taryfa C22a z wersjami stawek 2026–2027 i źródłami), blok
  `analytics` przy urządzeniach w `config/devices.yaml`; walidacja całego configu (E3-O1) – usługa nie startuje z błędnym.
- **Baza:** migracje 015 (`energy_state_1m`, `energy_daily`, `tariffs`, `machine_states()`, funkcje zakresowe, rola
  `app_analytics`), 016–017 (okna `data_windows` wdrożeń), **018** (usunięcie wolnych widoków `energy_1m_calc`, `reactive_1h_calc`).
- **Symulator:** pakowaczka czeka na produkt (3 postoje na 8 h zmiany, 10–25 min, od 1.12) – strata biegu jałowego w demo.
- **Grafana:** pulpit **„Koszty i stany”** (kafelki dób lokalnych, rozbicia, oś stanów, bieg jałowy, poza pracą, błędy licznika
  z linią 1 %, status cennika); „Licznik na żywo” – wielkości spoza symulatora w zwiniętym wierszu (K6-U4).
- **Ops:** `docs/ops/kontrola-dnia.sql` (kontrola doby z surowych pomiarów, CSV), runbook analityki, blokada `flock` testów `aip-test`.

## Konwencje

Polecenia wykonujesz na IPC: `ssh jumo@jumo-ipc` (Tailscale), potem `cd ~/ai-predykcja`. SQL:
`docker exec aip-timescaledb psql -U postgres -d energy -c "<SQL>"` (bez hasła, bez dotykania `.env`).
Grafana: `http://jumo-ipc:3000` (w tailnecie) albo `http://192.168.0.215:3000` (sieć stanowiska).

## Checklista akceptacji

| # | Krok (polecenie) | Oczekiwane | Stan (sprawdzone 1.12) |
| --- | --- | --- | --- |
| 1 | `docker compose ps` | 7 kontenerów Up (healthy), w tym `aip-analytics` | OK: 7 × healthy (analityka i Grafana po restarcie 09:49 UTC) |
| 2 | `SELECT count(*), max(version) FROM schema_migrations` | 18, 18 | OK: 18, 18 (`018_drop_slow_views` zastosowana 09:48:56 UTC) |
| 3 | `SELECT to_regclass('energy_1m_calc'), to_regclass('reactive_1h_calc')` | oba puste (widoki usunięte, 018) | OK |
| 4 | `SELECT round(sum(cost_zl)::numeric, 4) FROM energy_daily WHERE local_day = '2026-11-25'` | **504,3412** (kryterium etapu) | OK: 504,3412 |
| 5 | `SELECT device_id, max(bucket) FROM energy_state_1m GROUP BY 1` | 5 liczników, najnowsza minuta sprzed ≤ 5 min (znacznik = początek minuty; analityka czeka 2 min na spóźnione dane, pętla co 60 s) | OK: 5, 3 min 42 s |
| 6 | `SELECT idle_waste_min, round(idle_waste_zl::numeric, 2) FROM energy_daily WHERE device_id = 'sim_pakowaczka' AND local_day = '2026-12-01'` | > 0 (postoje pakowaczki od 1.12) | OK: 42 min, 0,79 zł o 10:49 (2 z 6 postojów); **pełna doba 1.12: 6 postojów, 102 min, 1,551 kWh, 1,844 zł** (model 103,8 min, początki co do minuty; K6R-U3, raport k6); oś stanów z 6 postojami – [zrzut 08c](../images/etap4/08c-koszty-stany-pakowaczka-postoje-dzis.png) |
| 7 | `SELECT local_day, round((100 * meter_error_s / day_seconds)::numeric, 3) FROM energy_daily WHERE device_id = 'finder_7m24_1' ORDER BY 1 DESC LIMIT 7` | udział błędów RS485 < 1 % (E2-PLC1) | OK: 25.11–30.11 od 0,366 do 0,569 %; pełna doba 1.12: **0,35 %** (300 s) |
| 8 | `docker compose logs --since 1h analytics \| grep -i stawki` | WARNING o końcu stawek dystrybucji i jakościowej (31.12.2026) – reguła ≤ 30 dni | OK: oba WARNING od 1.12 |
| 9 | `docker stats --no-stream` i `memory.peak` Grafany | każdy kontener poniżej limitu; Grafana szczyt ≤ 80 % | OK: Grafana 373 MiB (73 %) szczyt po zrzutach k5, po k6 180 MiB; analytics 25/128 MiB, TimescaleDB 519 MiB / 1,5 GiB |
| 10 | Grafana → „Koszty i stany”, dziś i 7 dni | kafelki kosztu, rozbicia, oś stanów z trwającymi przedziałami do teraz (K6-U1), status cennika żółty (stawki 2027) | OK (Grzegorz, 1.12): [03](../images/etap4/03-koszty-dzis-koszt.png)–[07](../images/etap4/07-koszty-7d-jakosc-bledy-finder.png); oś stanów 24 h [08a](../images/etap4/08a-koszty-stany-24h.png) i 7 dni [08b](../images/etap4/08b-koszty-stany-7d.png) – Finder i pasteryzator ciągłe do prawej krawędzi (K6-U1 potwierdzone); status cennika żółty [09](../images/etap4/09-koszty-status-cennika-zolty.png) |
| 11 | Grafana → „Licznik na żywo” | U, I, P, Q, PF widoczne; wiersz „Jakość zasilania i diagnostyka licznika” zwinięty, po rozwinięciu S, f, THD, kąt, temperatura (Finder) | OK (Grzegorz, 1.12): [10a](../images/etap4/10a-licznik-na-zywo-finder.png), wiersz zwinięty [10b](../images/etap4/10b-licznik-na-zywo-finder-wiersz-zwiniety.png), rozwinięty [10c](../images/etap4/10c-licznik-na-zywo-finder-wiersz-rozwiniety.png) |
| 12 | Pełny zestaw testów na `aip-test` (uruchamiam ja) | 0 failed | OK (1.12, `d9b7971`, z `AIP_SLOW_PANELS=1`): **1013 passed, 6 skipped, 0 failed** w 41 min 54 s; pominięte = pomiary wydajności (`tests/run-perf.sh`) |
| 13 | Kontrola doby 25.11 na pulpicie „Koszty i stany” (zakres 2026-11-25 00:00–23:59:59, Liczniki = All) | suma urządzeń, stref i zmian = 504,34 zł (= aplikacja vs CSV i przeliczenie architekta) | OK (Grzegorz, 1.12): [zrzut 11](../images/etap4/11-koszty-doba-kontrolna-2026-11-25.png); ręczny arkusz `SUMA.ILOCZYNÓW` pominięty decyzją Grzegorza – kryterium potwierdzone trzema przeliczeniami |
| 14 | `sudo journalctl -k --since "2026-12-01" \| grep -i -E "oom\|killed process"` (Grzegorz, K6R-U2) | wynik do raportu: czy restart bazy testowej 1.12 to OOM | OK (Grzegorz, 1.12): brak wpisów OOM / killed process – to nie był brak pamięci jądra; przyczyna restartu bazy testowej nieustalona (obserwacja) |

## Wyniki kroków

| Krok | Co | Wynik (review) |
| --- | --- | --- |
| k0 | Plan etapu, decyzje K0-D1…D4 | OK z uwagami (K0-U1…U8: pełna siatka minut, `jsonb` składników ceny, moc bazowa tylko `shifts`, D11 jako adnotacje) |
| k1 | E3-O1 (walidacja configu), `site.yaml` z taryfą C22a | OK; stawki potwierdzone w TD 2026 |
| k2 | Migracja 015, blokada `flock` testów | OK; funkcje zakresowe 38–275 ms zamiast widoków |
| k3 | Usługa `analytics` | OK; D7 – strata = cały ciąg idle > 5 min |
| k4 | Wdrożenie, przeliczenie historii, kontrola 25.11 | OK: 106 362 minuty / 76 dób w 71,8 s; **504,3412 zł** = CSV (Claude Code) = przeliczenie architekta; w k6 potwierdzone na pulpicie (zrzut 11) |
| k4b | Pakowaczka czeka na produkt | OK: `waits_per_8h: 3` (6 postojów w dzień roboczy, 3 w sobotę) |
| k5 | Grafana „Koszty i stany” | OK: K5-U1…U4; Grafana 165 MiB przy zapytaniach |
| k6 | Reguła ≤, K6-U1…U4, migracja 018, dokumenty | pełny zestaw 1013/0, reviewer bez blokujących; produkcja `d9b7971`, panele 315 zapytań / 0 błędów |

## Liczby

- Pierwsze przeliczenie historii: 106 362 minuty, 76 dób, 71,8 s; `aip-analytics` szczyt 36 MiB (28 %).
- Restarty przy wdrożeniu (k4): luka real 3,2 s (collector), ingest bez luki, start symulatora 54 s (luka uzupełniona `--fill-gaps`).
- Baza po wdrożeniu analityki: 1 535 → 1 661 MB (`energy_state_1m` ok. 40 MB przed kompresją).
- Grafana: szczyt 373 MiB (73 %) po pracy z nowym pulpitem w przeglądarce; zapytania paneli „Koszty i stany” ≤ 0,45 s (produkcja).
- E2-PLC1 (udział błędów RS485 Findera w dobie): 25.11 0,39 %, 29.11 0,42 %, 30.11 0,57 %, 1.12 0,35 %.
- Postoje pakowaczki, pełna doba 1.12 (K6R-U3): 6 postojów (08:04, 08:45, 11:21, 16:19, 18:15, 20:58), 102 min,
  1,551 kWh, 1,844 zł; model symulatora 103,8 min, początki postojów co do minuty.

## Zrzuty ekranu (docs/images/etap4)

- k4: Przegląd 24 h z adnotacjami [01](../images/etap4/01-prod-przeglad-24h-adnotacje.png), wdrożenie z luką [02](../images/etap4/02-prod-przeglad-deploy-luka.png).
- k5 (1.12 ok. 09:00): koszty dziś [03](../images/etap4/03-koszty-dzis-koszt.png), rozbicie [04](../images/etap4/04-koszty-dzis-rozbicie.png),
  jakość danych i cennik [05](../images/etap4/05-koszty-dzis-jakosc-cennik.png), koszty 7 dni [06](../images/etap4/06-koszty-7d-koszt.png),
  błędy Findera 7 dni z linią 1 % [07](../images/etap4/07-koszty-7d-jakosc-bledy-finder.png).
- k6: doba kontrolna 25.11 na pulpicie – kryterium etapu [11](../images/etap4/11-koszty-doba-kontrolna-2026-11-25.png).
- k6 (Grzegorz, 1.12 po wdrożeniu): oś stanów „All” 24 h [08a](../images/etap4/08a-koszty-stany-24h.png) i 7 dni [08b](../images/etap4/08b-koszty-stany-7d.png),
  doba 1.12 z 6 postojami pakowaczki (strata biegu jałowego – pomarańczowe) [08c](../images/etap4/08c-koszty-stany-pakowaczka-postoje-dzis.png),
  status cennika żółty [09](../images/etap4/09-koszty-status-cennika-zolty.png), „Licznik na żywo” – Finder [10a](../images/etap4/10a-licznik-na-zywo-finder.png),
  wiersz zwinięty [10b](../images/etap4/10b-licznik-na-zywo-finder-wiersz-zwiniety.png) i rozwinięty [10c](../images/etap4/10c-licznik-na-zywo-finder-wiersz-rozwiniety.png).
- Błąd K6-U1 przed poprawką: [20](../images/etap4/20-blad-os-stanow-dzis-trwajacy-stan.png), [21](../images/etap4/21-blad-os-stanow-7d-finder.png) (sekcja „Typowe problemy”).

## Typowe problemy

- **Oś stanów nie rysowała trwającego przedziału** (zrzuty [20](../images/etap4/20-blad-os-stanow-dzis-trwajacy-stan.png),
  [21](../images/etap4/21-blad-os-stanow-7d-finder.png); K6-U1): zapytanie zwraca tylko zmiany stanu w formacie długim (urządzenie
  w kolumnie), Grafana dzieli je na serie, a inne urządzenia mają w tej chwili `null`; `spanNulls` łączy wartości między punktami,
  ale nie przedłuża ostatniej. Przedział trwający do teraz (pasteryzator od 06:00, stały pobór Findera) kończył się na najbliższym
  wierszu. Naprawa: punkt końca każdej serii (koniec ostatniej policzonej minuty; przy starych wynikach – „brak danych” do końca zakresu).
- **`$__timeFilter` to `BETWEEN`** (domknięty z obu stron): minuta na końcu zakresu liczyła się w dwóch stykających się zakresach.
  Panele kosztów używają `[od, do)`.
- **Po wdrożeniu Grafany otwarta wcześniej karta pokazuje starą wersję pulpitu** – przeładować stronę **Ctrl+F5**
  (1.12: po wdrożeniu k6 karta otwarta wcześniej pokazywała starą oś stanów i zielony status cennika).
- **Stała data w panelu dni wolnych:** po dopisaniu roku do `site.yaml` uruchom `python grafana/generate.py` (test pilnuje zgodności).

## Otwarte kwestie (nie blokują zamknięcia etapu 4)

- **E2-PLC1** – obserwacja na panelu (linia 1 %); diagnoza przewodu w etapie 7 albo przy przekroczeniu 1 % (K0-D3).
- **Stawki 2027** dystrybucji i opłaty jakościowej – uzupełnić po taryfie TAURON Dystrybucja 2027 (zatwierdzenie URE, grudzień),
  potem restart analityki i `recompute` od 1.1.2027, jeśli koszt był już liczony na stawkach tymczasowych.
- **Moc bazowa floty** zależy od zakresu (cykl sprężarki chłodni, K6-U2) – ewentualna zmiana na średnią w etapie 5.
- **Restart bazy testowej `aip-test` 1.12** (jeden przebieg, „recovery mode”; K6R-U2): jądro bez wpisów OOM / killed process,
  funkcje zakresowe z nieskończonymi granicami nie wywracają serwera – przyczyna nieustalona, obserwacja (produkcja bez restartu).
  Przy powtórzeniu: zapisać `docker logs` bazy testowej przed sprzątaniem.
- **Histereza stanów** (D4) – na razie niepotrzebna (liczba zmian stanu na dobę w normie).

## Warunek zamknięcia

Punkty 1–9 i 12 sprawdzone przez Claude Code na produkcji i `aip-test`, punkty 10–11 i 13 – zrzuty Grzegorza (13: doba 25.11 na pulpicie,
ręczny arkusz pominięty decyzją Grzegorza), 14 – polecenie OOM (Grzegorz, brak wpisów); pełna doba postojów pakowaczki 1.12 (K6R-U3) dopisana (punkt 6, zrzut 08c); akceptacja Grzegorza.
Spełniony 2.12.2026: akceptacja Grzegorza, `docs/plan.md` – etap 4 „Zakończony”, dokumentacja Word v4 (architekt, rozdział 4.4, zrzuty 01–21 jako Rys. 48–64).
