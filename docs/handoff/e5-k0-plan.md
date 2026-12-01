# E5-k0 – plan etapu 5: anomalie i alarmy

Data: 2026-12-01. Podstawa: `e5-decyzje.md` (D1–D12, decyzje Grzegorza 1.12) i `e5-pomiary-wstepne.md`.

**Cel etapu:** rozszerzenie usługi `analytics` (bez nowego kontenera, D8) o trzy niezależne sygnały dla pompy:
- progi drgań i temperatury (D1, D2);
- trend do progu – **„szacowana liczba dni do przekroczenia progu” z przedziałem** (D4);
- Isolation Forest – **„odchylenie od stanu zdrowego”** (D5).

Do tego zdarzenia z cyklem życia (D6, D7), diagnostyka toru danych (D10) i Grafana „Alarmy” (D11).
Nigdy „przewidywanie awarii” (zasada 8). Brak danych i błąd komunikacji to nie anomalia maszyny.

**Gotowe, gdy:** alarm pojawia się **przed** czerwonym progiem na danych symulatora.

Sprawdzenie – sekcja „Kryterium” z `e5-decyzje.md`:
1. przebieg wsteczny od 5.09;
2. na żywo: Alarm z trendu aktywny przed przekroczeniem, potem Alarm krytyczny ok. 12–14.12;
3. testy syntetyczne.

Wstępnie (pomiary): Alarm z trendu od 30.11, prognoza 14.12 – wyprzedzenie ok. 14 dni.

## Kroki

| Krok | Co | Pliki | Sprawdzalne |
| --- | --- | --- | --- |
| **k1 – config** | Blok **`condition`** przy pompie w `config/devices.yaml` – wszystkie progi w configu, nie w kodzie (szczegóły pod tabelą). Sekcja **`diagnostics`** w `config/site.yaml` (D10): PLC offline > 5 min, błędy licznika > 1 % doby, bieg jałowy w pracy > 30 min. Walidacja `ConfigError` jak E3-O1 (zakresy, kolejność progów warn < crit, okna ≥ 1) | `config/devices.yaml`, `config/site.yaml`, `services/analytics/src/analytics/config.py`, `tests/analytics/test_condition_config.py` | testy configu (błędne wartości → `ConfigError`); `python -m analytics.config --check` na produkcyjnym configu |
| **k2 – baza** | Migracja **019**: `anomaly_scores`, `events`, `anomaly_models`, `trend_daily` (szczegóły pod tabelą); uprawnienia (`app_analytics` zapis do nowych, `app_reader` SELECT); `docs/data-model.md` | `db/migrations/019_condition.sql`, `docs/data-model.md`, `tests/db/test_condition_schema.py` | testy na `aip-test`: kolumny, CHECK, unikalność otwartego zdarzenia, uprawnienia (reader nie pisze, analytics nie pisze do `measurements`), kompresja i retencja; **reviewer** (migracja) |
| **k3 – silnik (funkcje czyste)** | `condition.py` (szczegóły pod tabelą) | `services/analytics/src/analytics/{condition,trend,anomaly,events}.py`, `requirements.txt` (numpy, scikit-learn – wersje przypięte), `tests/analytics/test_condition_*.py` | **testy syntetyczne** (lista niżej) bez bazy; pełne pokrycie reguł D6 i D7 |
| **k4 – usługa** | W pętli `analytics` co 5 min (szczegóły pod tabelą). CLI **`condition-replay --from --to`** – przebieg wsteczny „jakby wtedy” (kryterium, punkt 1). Dockerfile (numpy, scikit-learn), `mem_limit` wg decyzji D9 | `services/analytics/src/analytics/{engine,store,main}.py`, `services/analytics/Dockerfile`, `docker-compose.yml`, `tests/analytics/test_condition_db.py`, `tests/test_compose_limits.py` | testy na `aip-test` (baza + historia pompy z `sim_history`); pomiar RAM i czasu; **reviewer** |
| **k5 – wdrożenie i przebieg wsteczny** | Pierwsza nauka IF, przebieg wsteczny od 5.09, zapis do tabel; restart tylko `aip-analytics` (ewentualnie zmiana limitu – za zgodą). Raport kryterium (szczegóły pod tabelą) | `docs/handoff/e5-k5-report.md`, okno `data_windows` (migracja 020, jeśli restart zostawi lukę) | tabela kryterium (punkt 1); `memory.peak` < 80 % limitu; zdarzenia otwarte na produkcji = wynik przebiegu wstecznego dla „dziś” |
| **k6 – Grafana** | Pulpit **„Alarmy”** (D11): otwarte i zamknięte zdarzenia, poziom, wartość, próg, czas trwania, rodzaj (maszyna / diagnostyka danych). Na „Pompa”: linie progów 1,8 / 4,5 mm/s i 70 / 85 °C (z configu przez generator), mediana dobowa z dopasowaniem trendu i pasem 80 % do przekroczenia, wynik IF z progiem; etykiety zgodne z zasadą 8 | `grafana/generate.py`, `grafana/dashboards/{alarmy,pompa}.json`, `tests/grafana/test_grafana_alarms.py` | testy generatora i paneli (< 1 s); zrzuty Grzegorza; szczyt pamięci Grafany |
| **k7 – zamknięcie** | Pełne testy, reviewer, `docs/stages/etap-5.md` (checklista), `docs/decisions.md` (D1–D12), punkt 2 kryterium na żywo: zrzut Alarmu z trendu przed przekroczeniem i Alarmu krytycznego po przekroczeniu (ok. 12–14.12); decyzja D12 (co po przekroczeniu) | `docs/stages/etap-5.md`, `docs/decisions.md`, `docs/plan.md` | checklista do akceptacji Grzegorza |

**k1 – zawartość bloku `condition` przy pompie:**
- `norm: "ISO 10816-1 klasa I"`;
- `vibration_warn_mm_s: 1.8`, `vibration_crit_mm_s: 4.5`;
- `temperature_warn_c: 70`, `temperature_crit_c: 85`;
- `warmup_skip_min: 30`, `median_window_min: 15`, `close_ratio: 0.9`, `close_after_min: 60`;
- trend: `days: 14`, `min_days: 7`, `min_r2`, `alarm_days_lower: 14`, `warn_days_upper: 30`, `bootstrap: 2000`;
- IF: `train_from: 2026-09-05`, `train_days: 30`, `quantile: 0.995`, `info_after_min: 60`.

**k2 – migracja 019:**
- **`anomaly_scores`:** minuta × urządzenie, hypertable, kompresja 14 dni, retencja 1 rok. Kolumny: `score`, `is_outside`, `model_version`, `features` jsonb.
- **`events`:**
  - kolumny: `id`, `device_id`, `category` `machine` / `data`, `kind` `vibration` / `temperature` / `trend` / `anomaly` / `plc_offline` / `meter_errors` / `idle_waste`, `severity` `info` / `warning` / `alarm` / `critical`;
  - czasy: `opened_at`, `updated_at`, `closed_at`;
  - wartości: `value_worst`, `threshold`, `message` (po polsku), `details` jsonb (np. dni do progu z przedziałem), `acknowledged_at` (etap 6/7);
  - **indeks unikalny: jedno otwarte zdarzenie na urządzenie × rodzaj** (D7).
- **`anomaly_models`:** wersja, urządzenie, zakres nauki, liczba minut, cechy, próg, wersja scikit-learn, `created_at`.
- **`trend_daily`:** doba × urządzenie – mediana, liczba minut, nachylenie, R², dni do progu, granice przedziału, status `ok` / `brak trendu` z powodem.

**k3 – zawartość `condition.py`:**
- minuty do oceny (D3: praca, bez 30 min od startu, bez minut z brakiem danych);
- mediana krocząca 15 min;
- progi (D1, D2);
- trend D4: `ln(mediana)` liniowo, bootstrap reszt, „brak trendu” przy nachyleniu ≤ 0, mniej niż 7 dób albo R² < progu;
- IF (D5): nauka deterministyczna z `random_state`, próg z kwantyla;
- reguły zdarzeń D6 i cykl życia D7: otwarcie, aktualizacja najgorszej wartości, zamknięcie z histerezą < 90 % progu przez 60 min pracy, bez duplikatów;
- diagnostyka D10 jako osobna kategoria.

**k4 – pętla `analytics` co 5 min:**
- `anomaly_scores` dla nowych minut;
- progi z mediany 15 min;
- zdarzenia;
- diagnostyka D10 z istniejących danych: `link_status`, `energy_daily.meter_error_s`, `energy_state_1m.idle_waste`;
- trend raz na dobę (po północy) i po starcie;
- nauka IF przy starcie, gdy brak modelu tej wersji w `anomaly_models` (deterministyczna, 0,35 s).

**k5 – raport kryterium (punkt 1):**
- data pierwszego Ostrzeżenia (drgania i trend);
- data pierwszego Alarmu z trendu;
- data przekroczenia 4,5 mm/s – na razie z modelu, faktyczna po 12–14.12;
- wyprzedzenie w dniach;
- czy prognoza z dnia Alarmu mieści się w przedziale.

## Testy syntetyczne (kryterium, punkt 3, i reguły)

Dane syntetyczne w `tests/analytics` (funkcje czyste) i `tests/analytics/test_condition_db.py` (baza `aip-test`):

1. **Brak danych nie tworzy anomalii:** luka w minutach pompy (brak wierszy `pump_1m`) – żadnego wyniku IF ani zdarzenia maszyny dla tych minut; luka ≥ 5 min PLC → zdarzenie `data/plc_offline`, nie `machine`.
2. **Błąd komunikacji ≠ anomalia:** minuty niepełne (część próbek), `meter_status ≠ 0` Findera – nie wchodzą do oceny; udział błędów > 1 % doby → `data/meter_errors`.
3. **Postój i rozgrzewanie:** minuty bez pracy i pierwsze 30 min po starcie nie wchodzą do oceny (D3); stygnięcie po zmianie nie otwiera zdarzenia temperatury.
4. **Brak trendu:**
   - płaskie dane → „brak trendu (nachylenie ≤ 0)”;
   - 6 dób → „za mało dób”;
   - szum bez trendu → „słabe dopasowanie”;
   - w żadnym z tych przypadków nie ma liczby dni.
5. **Trend wykładniczy:** syntetyczna krzywa z szumem – szacowana liczba dni w przedziale zawierającym prawdziwą datę przekroczenia; Alarm (dolna granica ≤ 14) przed przekroczeniem.
6. **Progi z medianą 15 min:** pojedyncze minuty powyżej progu (wahanie) nie otwierają Ostrzeżenia; mediana 15 min ≥ 1,8 otwiera.
7. **Histereza zamykania (D7):** wartość < 90 % progu krócej niż 60 min pracy – zdarzenie zostaje otwarte; 60 min – zamyka się; ponowne przekroczenie otwiera nowe zdarzenie.
8. **Bez duplikatów:** dwa przebiegi pętli dla tych samych minut – jedno otwarte zdarzenie, aktualizacja najgorszej wartości.
9. **IF:** dane z rozkładu nauki → ≤ ok. 0,5 % minut poza progiem; przesunięcie cech → Informacja po ≥ 60 min pracy poza progiem; determinizm (dwa razy ta sama wersja modelu i wyniki).
10. **Język:** testy generatora i komunikatów – brak „przewidywania awarii”; obecne „szacowana liczba dni do przekroczenia progu” i „odchylenie od stanu zdrowego”.

## Zasoby (D9)

- Pomiar: import, nauka i ocena – szczyt cgroup **135 MiB**, procesu do 190 MiB. Dzisiejsza analityka: szczyt 36 MiB.
- **Propozycja:** `aip-analytics` **128 → 256 MiB**, suma limitów 2 688 → 2 816 MiB.
- **Decyzja Grzegorza przed k4** – do tego czasu limit bez zmian.
- Obraz `analytics` urośnie o ok. 140 MB.

## Pytania do review (architekt / Grzegorz)

1. **Tabela `trend_daily`:** nowa tabela spoza listy w CLAUDE.md (lista wymienia `anomaly_scores`, `events`). Potrzebna do wykresu trendu z pasem w Grafanie i do przebiegu wstecznego. Alternatywa: tylko `events.details` i liczenie w Grafanie – bez pasa niepewności. **Propozycja: dodać** i dopisać do CLAUDE.md, tak jak w etapie 4 dopisano `energy_state_1m`.
2. **`anomaly_scores` co minutę** (D8), a nie co 10 min (`data-model.md`). Ok. 900 wierszy na dobę pracy. **Propozycja: minuta** i aktualizacja `data-model.md`.
3. **Model IF bez pliku:** nauka deterministyczna przy starcie z ustalonego okna (0,35 s), w bazie tylko metadane i wersja (`anomaly_models`). Bez wolumenu i bez pickle (kontener `read_only`). Dane nauki zostają w `pump_1m` (retencja 1 rok). **Propozycja: tak.**
4. **Cechy IF z mediany kroczącej 15 min** zamiast średniej minutowej. Pomiar: historia ma 1 próbkę na minutę, na żywo 60, więc rozrzut drgań w obrębie doby spada z 2,8 % do 1,2–1,4 %. **Propozycja: tak.**
5. **Minimalna szerokość przedziału trendu** (np. ±10 % liczby dni). Na danych symulatora bootstrap daje ±0,2 doby, czyli dokładność, której prawdziwa maszyna nie da. **Do decyzji.**
6. **Temperatura z mediany 15 min pracy** (D6), nie dobowej: mediana dobowa jest o ok. 1,3 °C niższa przez rozgrzewanie po 30 min. **Propozycja: zgodnie z D6.**
7. **Stan dziś:** Ostrzeżenie z drgań świeci od 20.10, a Alarm z trendu od 30.11 (pomiary). Po wdrożeniu (k5) oba będą otwarte od razu, z datą otwarcia z przebiegu wstecznego, nie z dnia wdrożenia. **Propozycja: tak** – historia zdarzeń jak „jakby wtedy”.

Czekam na review i „ok”.
