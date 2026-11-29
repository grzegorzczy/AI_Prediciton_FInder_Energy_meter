# E4-k0 – plan etapu 4: analityka energii (stany, koszty, zmiany, pobór poza pracą)

Data: 2026-11-29. Podstawa: `e4-decyzje.md` (D1–D16, zasada „brak danych ≠ zero ≠ postój”, decyzje Grzegorza 29.11 18:33).
Etap 3 zakończony (`86ffdd2`). Po „ok” Grzegorza i review architekta – k1. Każdy krok: plan → kod → testy → raport → stop.

## Cel i kryterium

Usługa `services/analytics` (kontener `aip-analytics`) liczy co minutę dla każdego licznika: stan (`off` / `idle` / `run` /
`no_data`), kategorię czasu (`work` / `break` / `off_hours`, zmiana), strefę i cenę taryfy, energię i **koszt zmienny netto**,
z pokryciem i sekundami braku (`meter_error_s`, `gap_s`). Wyniki w tabeli `energy_state_1m`; Grafana „Koszty i stany” i czat
(etap 6) tylko czytają. **Gotowe, gdy:** koszt doby kontrolnej **25.11.2026** z aplikacji = wyliczenie ręczne Grzegorza
z niezależnego CSV (różnica ≤ 0,1 %), energia doby w granicy rozdzielczości licznika, braki Findera widoczne osobno.

## Model obliczeń (jak to będzie liczone)

Wejście: `energy_1m` (agregat ciągły z etapu 2) – `active_power_n`, `active_power_sum`, `meter_error_seconds`; `poll_interval_s`
z `devices.meta`. Dla minuty `m` urządzenia o okresie próbek `p` (1 s):

| Wielkość | Wzór | Uwagi |
| --- | --- | --- |
| `coverage` | `active_power_n × p / 60` | 0…1 |
| `meter_error_s` | `meter_error_seconds × p` | tylko real (sim nie ma `meter_status`) |
| `gap_s` | `60 − (active_power_n + meter_error_seconds) × p`, min. 0 | brak jakiejkolwiek próbki (PLC offline, collector/IPC, symulator) |
| `energy_wh` | `active_power_sum × p / 3600` | **tylko z obecnych próbek**; brak próbek = NULL, nie 0 (D1, reguła 1) |
| `state` | `no_data`, gdy `coverage < 0,5`; inaczej średnia `active_power_sum / active_power_n` wobec `off_below_w`, `run_above_w` | bez histerezy (D4); przy `no_data` energia z obecnych próbek nadal liczona |
| `time_category`, `shift` | z `config/site.yaml` wg lokalnego początku minuty | `work` / `break` / `off_hours`; urządzenia `always` – bez strat biegu jałowego |
| `zone`, `price_zl_kwh`, `price_components` | suma składników taryfy obowiązujących w lokalnym początku minuty (miesiąc × typ dnia × godzina, wersja stawki wg `valid_from`) | `price_provisional`, gdy któryś składnik bez stawki na ten dzień (D16) |
| `cost_zl` | `energy_wh / 1000 × price_zl_kwh` | NULL przy braku energii |
| `idle_waste` | `idle` w `work` w ciągu idle dłuższym niż `idle_waste_after_min` (5 min) | ciąg liczony po minutach; przy przeliczaniu okna sięgamy do minut wcześniejszych |

**Doba (D3 reguła 3):** koszt zmierzony = suma `cost_zl`; szacunek z uzupełnieniem = koszt / pokrycie doby, tylko przy pokryciu
≥ 0,5 (jak `energy_daily_check`) – dwie liczby, nigdy jedna. Moc bazowa = mediana średnich minut w `off_hours` (D7).

## Kroki

| Krok | Co | Pliki | Sprawdzalne |
| --- | --- | --- | --- |
| **k1 – config** | **E3-O1**: walidacja sekcji głównej `devices.yaml` (typy, zakresy, `ConfigError`); **`config/site.yaml`**: strefa czasowa, zmiany i przerwy, dni wolne 2026–2027, taryfa C22a jako składniki z harmonogramami i wersjami stawek (2026 + znane 2027, D8, D10, D16); **blok `analytics`** przy każdym liczniku (progi niżej); **dni wolne w kalendarzu symulatora od 24.12.2026**; wspólny walidator configu (używany przez `analytics`, testy i CLI `python -m analytics.config --check`). Potwierdzenie dwóch pozycji z tekstu taryfy TD 2026 (strefy 0,2758/0,1968 dla C22a, jakościowa C22a od 1.02) | `config/devices.yaml`, `config/site.yaml`, `services/analytics/src/analytics/{config,calendar,tariff}.py`, `services/collector/src/collector/config.py` (E3-O1), `services/ingest/.../config.py`, `tests/analytics/test_{config,calendar,tariff}.py`, `tests/config/…` | testy bez bazy: każdy błąd configu → `ConfigError` z miejscem; dni wolne = niezależne wyliczenie (algorytm Wielkanocy + daty stałe, w tym 24.12 od 2025); ceny godzinowe 25.11.2026 = tabela z `e4-decyzje.md` (0,8671 / 1,0865 / 1,2322), sobota 1,0128 / 0,8671; przełączenia 1.02.2026, 1.01.2027, 1.04.2027; doby 23/25 h; symulator: próbki dni przed 24.12.2026 identyczne jak przed zmianą (determinizm) |
| **k2 – baza** | Migracja **015**: rola `app_analytics` (SELECT na `measurements`, agregatach, `devices`, `data_windows`; zapis tylko do tabel analityki); tabele `energy_state_1m` (hypertable, kompresja po 14 dniach, retencja 1 rok), `energy_daily` (podsumowanie doby × urządzenie, bez retencji), `tariffs` (odbicie configu: składnik, strefa, wersja, stawka, `provisional`, źródło); funkcja `machine_states(device, from, to)` (przedziały stanów z minut, D2); **K6-U4**: funkcje z zakresem czasu zamiast wolnych widoków `energy_1m_calc`, `reactive_1h_calc` (stare widoki zostają do k6). `app_reader` SELECT na nowym. `db/migrate.py`: trzecia rola z hasłem `APP_ANALYTICS_PASSWORD`. `docs/data-model.md` (`machine_states` jako funkcja, nowe tabele) | `db/migrations/015_analytics.sql`, `db/migrate.py`, `.env.example`, `docs/data-model.md`, `tests/db/test_analytics_schema.py` | testy na `aip-test`: uprawnienia (analytics nie pisze do `measurements`, reader nie pisze nigdzie), kompresja/retencja, `machine_states` na danych syntetycznych, funkcje K6-U4 = stare widoki na tym samym zakresie i < 1 s; **reviewer** (migracja) |
| **k3 – usługa** | `analytics`: obliczenie minuty (tabela wyżej), kategorie, taryfa z ostrzeżeniem 30 dni (D16), pętla co 60 s (minuty starsze niż 2 min, przeliczenie ostatnich 2 h, upsert), pierwszy start = cała historia, `recompute --from --to`, synchronizacja `tariffs`, dzienne podsumowanie, WARNING przy zmianie configu bez przeliczenia, health jak w ingest. Bez pandas (Python + psycopg, `zoneinfo`) | `services/analytics/{Dockerfile,requirements.txt}`, `src/analytics/{main,compute,store,health}.py`, `docker-compose.yml` (`aip-analytics`, `mem_limit: 128m`), `docker-compose.test.yml`, `tests/analytics/…` | **testy obowiązkowe (zasada nadrzędna, pkt 5):** epizod 4 s → stan bez zmian, 56 s pokrycia, 4 s `meter_error_s`; minuta z samymi błędami → `no_data`, energia NULL; PLC offline → `gap_s`; do tego: progi, strefy, przerwa 13:30, idle 5 min, `always`, cena tymczasowa, idempotencja (2 × przeliczenie = te same wiersze), spóźnione dane w oknie 2 h, DST; przebieg na `aip-test` na historii sim; **reviewer** |
| **k4 – wdrożenie** | Grzegorz: `APP_ANALYTICS_PASSWORD` w `.env` (polecenie podam; `.env` nie czytam). `git pull`, `docker compose up -d --build migrate analytics` (bez restartu collectora, ingestu, brokera); przeliczenie historii (sim od 14.11, Finder od 23.11); pomiar RAM (`memory.peak`) i czasu; **kontrola 25.11**: koszt z aplikacji, CSV z surowych `measurements` (24 godziny lokalne, Wh z 3 miejscami), `within_resolution`, braki Findera; liczba zmian stanu na dobę (D4 – czy potrzebna histereza) | `docs/ops/jumo-ipc-setup.md` (analytics, recompute, coroczna aktualizacja stawek), `tests/analytics/control_day.sql` (zapytanie niezależne) | CSV dla Grzegorza → arkusz `SUMA.ILOCZYNÓW` z cenami godzin; różnica ≤ 0,1 % |
| **k5 – Grafana** | Dashboard **„Koszty i stany”** (D15): koszt dziś / wczoraj / 7 dni / miesiąc (urządzenia, strefy, zmiany, składniki), oś stanów (`no_data` szary), bieg jałowy (h, kWh, zł), pobór poza pracą (off / zostawione), moc bazowa, udział `meter_error_s` Findera z linią 1 %, status cennika, „(SYMULACJA)”; etykieta „koszt zmienny energii netto” | `grafana/generate.py`, `grafana/dashboards/koszty.json`, `tests/grafana/…` | testy generatora i paneli (`slow`), czasy < 1 s, wdrożenie (restart tylko `aip-grafana`), zrzuty Grzegorza |
| **k6 – zamknięcie** | Pełne testy, **reviewer**, usunięcie wolnych widoków K6-U4 po sprawdzeniu, że nic ich nie używa; `docs/decisions.md` (pierwsza wersja: taryfa, kalendarz, progi, procedura grudniowej aktualizacji stawek); `docs/stages/etap-4.md`; Word v4 – architekt | `docs/decisions.md`, `docs/stages/etap-4.md`, migracja 016 (usunięcie widoków) | checklista do akceptacji Grzegorza |

## Progi urządzeń (D5) – środek między poziomami mocy modelu symulatora

| Urządzenie | `calendar` | `off_below_w` | `run_above_w` | Skąd (parametry modelu w `devices.yaml`) |
| --- | --- | --- | --- | --- |
| Finder (real) | `always` | 3 | 3 | decyzja Grzegorza (sterownik ok. 7 W, bez pasma idle) |
| Pasteryzator | `shifts` | 1 300 | 7 500 | off 0,15 / idle 2,5 kW; praca ≈ 0,65 × 18 + 0,35 × 2,5 = 12,6 kW |
| Agregat chłodniczy | `always` | 200 | 5 000 | sprężarka stoi 0,4 kW (= idle), pracuje 9,5 kW; off tylko przy braku zasilania |
| Mieszalnik | `shifts` | 180 | 3 000 | off 0,05 / pauza 0,3 / mieszanie 5,8 kW |
| Pakowaczka | `shifts` | 500 | 1 800 | off 0,12 / idle 0,9 / praca 3,2 kW ± 15 % (min. 2,72) |

`idle_waste_after_min: 5` dla wszystkich `shifts`. Pompa P-101 poza etapem (bez `active_power`, K0-D9).

## Zasoby

Suma limitów `aip-*` dziś 2 496 MiB (+ `migrate` 64 MiB chwilowo) → **2 624 MiB** z `aip-analytics` 128 MiB (budżet 16 GB,
smartWARE 0,4–1 GB). Zużycie zmierzone w k3 (`aip-test`) i k4 (produkcja). `energy_state_1m`: ok. 7 200 wierszy/dobę
(5 liczników), rok ok. 2,6 mln wierszy – po kompresji kilkadziesiąt MB.

## Ryzyka

| Ryzyko | Postępowanie |
| --- | --- |
| Błąd ceny lub godziny strefy w configu = cichy błąd kosztów | walidator (k1): pełne godziny, ciągłość wersji, brak nakładania; test cen godzinowych dnia kontrolnego |
| Zmiana kalendarza symulatora zmienia historię lub pamięć sum dobowych | dni wolne tylko od 24.12.2026 (11.11 jest w historii pompy – nie dopisujemy); test: próbki do 23.12 bez zmian; restart symulatora krótki, `--fill-gaps` dla okna |
| Spóźnione dane (kolejka brokera do ok. 64 min) | przeliczanie ostatnich 2 h przy każdym przebiegu, upsert |
| Ciąg idle przecina granicę okna przeliczenia | okno odczytu poszerzone o `idle_waste_after_min` wstecz |
| Brak stawek 2027 (dystrybucja, jakościowa) | ostatnia znana stawka z `provisional`, WARNING, komunikat w Grafanie, ostrzeżenie 30 dni wcześniej; `recompute` po wpisaniu |
| Nie da się potwierdzić dwóch pozycji z tekstu taryfy (k1) | zatrzymuję się i proszę o fragment taryfy TD 2026 (zasada 7) – bez zgadywania |

## Do decyzji / potwierdzenia przed k1

1. **Tabela `energy_daily`** (podsumowanie doby, bez retencji, D13) jako druga tabela obok `energy_state_1m` – liczona przez
   usługę po zamknięciu doby i przy `recompute`. Alternatywa: widok nad `energy_state_1m` (wtedy retencja 1 roku obejmuje też doby).
2. **Składniki ceny w wierszu jako `jsonb`** (`price_components`, np. `{"energia": 0.6268, "dystrybucja": 0.1968, …}`) + suma
   `price_zl_kwh` – pozwala rozbić koszt na składniki bez zmiany schematu przy nowym składniku. Alternatywa: kolumna na składnik.
3. **E2-PLC1:** w review k7 diagnoza przewodu „przed etapem 4”; w `e4-decyzje.md` obserwacja z linią 1 % (powyżej – wracamy do
   przewodu). Rozumiem, że diagnoza czeka na wynik panelu (k5) – proszę potwierdzić.
4. **Hasło `APP_ANALYTICS_PASSWORD`** – Grzegorz dopisuje do `.env` przed k4 (jak konto symulatora w k7b).
