# E5-k2 – raport: migracja 019 (ocena stanu maszyn)

Data: 2026-12-01. Plan `e5-k0-plan.md` (k2), review `e5-k1-report-review.md` (K1R-U1…U5, `data_diagnostics`).

**Bez wdrożenia na produkcję.** Migracja 019 trafi na produkcję w k5 razem z obrazem `analytics` i restartem symulatora (decyzja Grzegorza 1.12). Produkcja zostaje na `d9b7971`, bez `git pull`.

## 1. Pełny zestaw testów przed migracją (K1R-U1)

`aip-test`, `862d3ae` (k1), z `AIP_SLOW_PANELS=1`: **1060 passed, 6 skipped, 0 failed** (42 min 15 s).

Wszystkie 6 pominiętych to pomiary uruchamiane osobno przez `tests/run-perf.sh`:
- 3 × `test_energy_perf`;
- 1 × `test_sim_backfill_e2e` – pilotaż jednej doby;
- 2 × `test_sim_perf_cache`.

**3 `skipped` z k1** (przebieg `tests/analytics`, `tests/config`, `tests/simulator`) to `test_sim_backfill_e2e` i 2 × `test_sim_perf_cache` – pomiary, nie błędy.

## 2. Migracja `019_condition.sql`

| Tabela | Co | Najważniejsze reguły (CHECK, klucze) |
| --- | --- | --- |
| `anomaly_models` | metadane modelu IF – model bez pliku (odpowiedź 3), wersja = skrót bloku `anomaly`, okna nauki i wersji scikit-learn (K1R-U4) | PK `(device_id, model_version)`; okno `[train_from, train_to)`; `expected_minutes` (K0-U4); `threshold` = kwantyl 0,005 `score_samples` |
| `anomaly_scores` | odchylenie od stanu zdrowego na **minutę oceny** (odpowiedź 2); hypertable, kompresja 14 dni (`segmentby device_id`), retencja 1 rok | `is_outside = score < threshold`; FK `(device_id, model_version)` → `anomaly_models`; `source` live / replay |
| `trend_daily` | szacowana liczba dni (kalendarzowych) do przekroczenia progu na dobę (odpowiedź 1) | statusy `ok` / `no_trend` (z powodem `slope` / `too_few_days` / `weak_fit`) / `target_reached`; przy `ok` dolna ≤ wynik ≤ górna, dolna skończona, górna może być `Infinity`; poza `ok` bez liczb; `interval_floor_applied` (P5) |
| `events` | zdarzenia z cyklem życia (D6, D7) | **jedno otwarte na urządzenie × rodzaj** (indeks częściowy, oba pochodzenia); `category` `machine` / `data` powiązana z `kind` (błąd komunikacji nigdy nie jest `machine`); eskalacja w tym samym wierszu (K0-U1); `source` live / replay; indeksy `opened_at` i `closed_at` |

**Uprawnienia:**
- `app_analytics`:
  - SELECT `pump_1m`, `pump_1m_calc` (wcześniej nie miał);
  - zapis, aktualizacja i usuwanie wyników i zdarzeń – usuwanie potrzebne dla przebiegu wstecznego, wariant (a);
  - **modele tylko dopisuje**.
- `app_reader`: SELECT.
- `app_writer`: bez dostępu.
- Migracja tylko dodaje obiekty – na istniejące tabele wpływa jedynie FK do `devices` (krótka blokada przy tworzeniu).

**`config/site.yaml`:** sekcja `diagnostics` → **`data_diagnostics`** (review k1), z kodem i testami. Wersja wyników energii bez zmian (test przypięty do produkcji).

**Dokumentacja:**
- `docs/data-model.md` – nowe tabele, w tym `anomaly_scores` co minutę zamiast okna 10 min;
- **CLAUDE.md** – lista tabel uzupełniona o `trend_daily` (zgoda: odpowiedź 1) i **`anomaly_models`**. O tę drugą nie było wprost pytania, choć jest w planie k0 – **proszę Grzegorza o potwierdzenie**.

## 3. Testy

- **`tests/db/test_condition_schema.py`** (nowy, 28 przypadków: 7 testów + 21 naruszeń CHECK):
  - jedno otwarte zdarzenie, także przy innym pochodzeniu; eskalacja w jednym wierszu z `transitions`; po zamknięciu można otworzyć nowe;
  - 21 naruszeń CHECK sprawdzanych **po nazwie ograniczenia**;
  - wynik IF wymaga modelu; ta sama wersja dla dwóch urządzeń daje osobne modele;
  - trend we wszystkich trzech statusach, w tym `Infinity`;
  - hypertable, kompresja (`segmentby` i `orderby`), retencja;
  - uprawnienia analityki (modele tylko dopisuje, bez zapisu do `measurements`);
  - reader **po wyłączeniu bariery read-only** – zapis odrzuca brak uprawnień, nie tryb sesji (B1 review);
  - zdarzenia diagnostyki dla `plc-01` i licznika.
- **`tests/db`, `tests/analytics`, `tests/config`** (`aip-test`):
  - wynik: 395 passed, **1 failed**, 3 skipped;
  - błąd: `test_pump_aggregates::test_values_and_running_flag` trafił na równoległe odświeżanie `pump_1m` przez zadanie TimescaleDB (`LockNotAvailable: concurrent refresh`), dwa razy z rzędu;
  - przyczyna: pomocnik `refresh` tego testu nie ponawiał, w przeciwieństwie do `refresh_all`. Migracja 019 dokłada dwa zadania w tle (kompresja i retencja `anomaly_scores`), więc harmonogram na świeżej bazie się przesunął i wyścig zaczął trafiać regularnie;
  - poprawka tylko w teście (ponawianie jak w `refresh_all`);
  - powtórka `test_pump_aggregates` + `test_condition_schema`: **42 passed**.
- Pełny zestaw po migracji – w k4, przed wdrożeniem, razem z kodem usługi.

## 4. Reviewer (obowiązkowy – migracja)

| Uwaga | Rozstrzygnięcie |
| --- | --- |
| **B1** test readera był czerwony (`default_transaction_read_only` przed uprawnieniami) | poprawione: `SET default_transaction_read_only = off`, potem INSERT / UPDATE / DELETE na wszystkich tabelach → brak uprawnień |
| **W1** przebieg wsteczny a klucze (`source` poza PK / indeksem – replay zderzy się z zapisem z pętli) | **wariant (a) – do akceptacji:** replay liczy zakres od nowa (usuwa wiersze zakresu obu pochodzeń, wstawia wyliczone); `source` = pochodzenie wiersza; `events.source` jako kolumna (filtr w Grafanie), poza indeksem „jedno otwarte”. W k5 replay od 5.09 przed startem pętli – bez kolizji. Alternatywa (b) – `source` w indeksie – pozwalałaby na dwa otwarte zdarzenia tego samego rodzaju naraz |
| **W2** trend: górna granica nieskończona, próg osiągnięty, częściowe pola | `days_upper` może być `Infinity`; status `target_reached`; poza `ok` granice NULL (CHECK). Uwaga do k3: przedział z percentyli bootstrapu nie musi zawierać wyniku z dopasowania – k3 domknie przedział do wyniku (CHECK by go odrzucił) |
| **W3** dwuznaczny opis progu IF | opis: kwantyl **0,005** `score_samples` (w configu `quantile: 0.995`) |
| D1 uprawnienia | modele tylko INSERT; DELETE tylko na wynikach i zdarzeniach (replay) |
| D2 klucz modelu | PK `(device_id, model_version)`, FK z `anomaly_scores` |
| D3 indeks zamkniętych | `events_closed_at` |
| D4 FK do devices | spełniony na produkcji (`plc-01`, liczniki, pompa – synchronizuje ingest); na świeżej bazie w k4 zdarzenia dopiero po synchronizacji urządzeń |
| D5 wpływ na produkcję | tylko nowe obiekty; replay za okres skompresowany – porcjami po dobie (K0-U5) |
| D6 testy | CHECK-i nazwane i sprawdzane po nazwie; przypadki `no_trend` z liczbami, granice, kompresja |
| D7, D8 | zasada 8 zachowana; zmiana nazwy kompletna |
| D9 | `anomaly_models` w CLAUDE.md – do potwierdzenia przez Grzegorza |

## 5. K1R-U5 – godzina problemu z Tailscale

- Raport k1 podał „ok. 15:30”. **Dokładnej godziny nie da się ustalić z logów dostępnych bez sudo.**
- `last` na IPC pokazuje tylko sesje interaktywne (ostatnia z Tailscale: 1.12 14:43, wciąż aktywna). Polecenia z kluczem w trybie wsadowym nie zostawiają tam śladu.
- Laptop nie zapisuje nieudanych połączeń `ssh`.
- Pewne jest tylko tyle: pierwsza nieudana próba (`scp: Connection closed`) była w kroku k1, po zapisaniu raportu z pomiarów (14:04). Godziny 15:30 nie potwierdzam i wycofuję.
- Od początku k2 Tailscale znów działa (`ssh jumo@jumo-ipc` OK).

## Dalej

k3 – silnik (funkcje czyste), uwzględniając:
- K0-U1 i K0-U2 (eskalacja, zamykanie trendu);
- K1R-U2 (luka ≠ start);
- K1R-U3 (`plc_offline` z `details.cause`);
- W2 (domknięcie przedziału, `target_reached`);
- testy syntetyczne z planu.

Czekam na review i „ok”, w tym na akceptację wariantu (a) dla przebiegu wstecznego i potwierdzenie `anomaly_models` w CLAUDE.md.
