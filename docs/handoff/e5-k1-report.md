# E5-k1 – raport: config oceny stanu maszyn

Data: 2026-12-01. Plan `e5-k0-plan.md` (k1), review `e5-k0-review.md` (K0-U1…U5, odpowiedzi 1–7), decyzje Grzegorza 1.12:
- P5: minimalny przedział ± max(10 %, 1 doba);
- D9: 256 MiB w k4.

**Bez wdrożenia na produkcję** (patrz „Warunek wdrożenia”). Produkcja dalej na `d9b7971`.

## Co powstało

- **`config/devices.yaml`, pompa `sim_pump_p101` – blok `condition`.** Wszystkie progi i okna są w configu, nie w kodzie:

| Część | Wartości | Źródło |
| --- | --- | --- |
| `norm` | „ISO 10816-1 (ISO 20816-1), klasa I – maszyny do ok. 15 kW” | D1 |
| `vibration` | ostrzeżenie 1,8, krytyczny 4,5 mm/s RMS | D1 |
| `temperature` | 70 / 85 °C | D2 |
| `evaluation` | bez 30 min od startu, mediana 15 min pracy | D3, D6 |
| `events` | zamknięcie < 0,9 × próg ostrzeżenia przez 60 min pracy | D7, K0-U1 |
| `trend` | 14 dób, min. 7, przedział 80 %, bootstrap 2000; minimum przedziału 10 % / 1 doba; Alarm: dolna granica ≤ 14, Ostrzeżenie: górna ≤ 30; zamknięcie: dolna > 15,5 / górna > 33 dni przez 2 obliczenia | D4, D6, P5, K0-U2 |
| `anomaly` | 5 cech, nauka od 5.09 przez 30 dób, kwantyl 0,995, IF wyłączony przy pokryciu okna nauki < 90 %, Informacja po 60 min | D5, D6, K0-U4 |

- **`config/site.yaml` – sekcja `diagnostics` (D10):** PLC offline > 5 min, błędy licznika > 1 % doby, bieg jałowy w pracy > 30 min.
- **`services/analytics/src/analytics/condition_config.py`** (nowy):
  - dataclasses i walidacja; każdy błąd to `ConfigError` z miejscem;
  - reguły:
    - ostrzeżenie < krytyczny;
    - histereza zamknięcia > próg otwarcia (K0-U2);
    - `min_days ≤ window_days`;
    - Alarm (dni) < Ostrzeżenie (dni);
    - ułamki w zakresie;
    - cechy tylko z listy kolumn `pump_1m` (bez powtórzeń);
    - blok tylko dla `kind: pump`;
    - jeden blok na urządzenie;
  - **montaż łożyska wymagany, ze strefą czasu**, a okno nauki nie może zacząć się przed lokalną dobą montażu: 4.09 22:00 UTC = 5.09 00:00, więc 4.09 jest odrzucany, a 5.09 przyjmowany.
- **`analytics/config.py`:**
  - `Site.diagnostics`, `AnalyticsConfig.condition` i `condition_version` – osobny skrót bloków etapu 5;
  - `python -m analytics.config --check` wypisuje podsumowanie oceny stanu;
  - **wersja configu wyników energii bez zmian** – `diagnostics` poza skrótem. Test przypina wartość z produkcji `3953965bf19a6a1b` (`energy_state_1m.config_version` 1.12).
- **`simulator/config.py`:** dopuszcza klucz `condition` przy urządzeniu (symulator go nie używa).
- **Testy:** `tests/analytics/test_condition_config.py`:
  - zatwierdzone wartości;
  - wersja energii = produkcja i bez zmian od nowych bloków; wersja oceny stanu zmienia się z progami;
  - 41 przypadków błędów z miejscem;
  - granica okna nauki;
  - symulator przyjmuje blok;
  - `--check`;
  - brak sformułowań sprzecznych z zasadą 8.

## Wybory Claude Code (do akceptacji, W4 review)

Wartości spoza decyzji:

| Parametr | Wartość | Uzasadnienie |
| --- | --- | --- |
| `trend.min_r2` | **0,8** | „słabe dopasowanie” (D4); na danych 1.12 R² = 0,9994 (pomiary) |
| `trend.min_eval_minutes` | **60** | minuty do oceny, od których doba liczy się jako doba pracy (pomiary: sobota 450, dzień roboczy 930) |
| `anomaly.n_estimators` / `random_state` | **100 / 0** | domyślne scikit-learn i deterministyczna nauka bez pliku (odpowiedź 3) |
| nazwy kluczy | `window_days`, `alarm_lower_days`, `warn_upper_days` (w planie `days`, `alarm_days_lower`) | spójne nazewnictwo w bloku |
| `trend` | trend liczony do `vibration.crit` | (D4) – bez osobnego pola `target`; gdy dojdzie trend temperatury (etap 7), dodamy |

Dwa różne bloki `diagnostics`: w `devices.yaml` (profil PLC – rejestry diagnostyczne) i w `site.yaml` (progi zdarzeń toru danych). Kolizji w kodzie nie ma. Gdyby myliły się w dokumentacji, można zmienić nazwę na `data_diagnostics` – do decyzji.

## Warunek wdrożenia (W1 review) – do decyzji

Config jest montowany z repo do kontenerów. **Stary kod `analytics` odrzuca `diagnostics` w `site.yaml`, a stary `simulator` odrzuca `condition` przy pompie.** Działające kontenery tego nie widzą, bo config czytają przy starcie. Ale `git pull` na produkcji bez przebudowy obu obrazów sprawi, że restart (np. po restarcie komputera) zakończy się `ConfigError` w pętli restartów: bez kosztów i z luką w danych pompy. Collector i ingest tolerują nowe klucze, więc ich nie przebudowujemy.

- **Do k4 nie robię `git pull` na produkcji.** Produkcja zostaje na `d9b7971`, a config etapu 5 trafia tam dopiero z obrazem `analytics` z k4.
- **Wdrożenie w k4 (propozycja):** `git pull` → `docker compose build analytics simulator` → `up -d analytics simulator`.
  - Restart symulatora oznacza lukę danych sim ok. 55 s (przeliczenie pamięci sum dobowych), potem `--fill-gaps` i okno `data_windows` – jak w k4b.
  - Następnie `python -m analytics.config --check` w nowym obrazie i porównanie skrótu energii z `energy_state_1m` (W2).
  - D9 mówi „restart tylko `aip-analytics`”, więc **restart symulatora to dodatek – do zgody**.
- **Alternatywa bez restartu symulatora:** bloki `condition` na najwyższym poziomie `devices.yaml`, np. `condition: {sim_pump_p101: …}`, poza wpisem urządzenia. Stary symulator ich nie sprawdza. Wada: progi nie są „przy urządzeniu” (D1).
- **Rekomendacja: pierwsza opcja** – symulator i tak będzie restartowany przy wymianie łożyska (D12).

## Testy

- Pierwszy przebieg na `aip-test` (`tests/analytics`, `tests/config`, `tests/simulator`, przed poprawkami review): **381 passed, 3 skipped, 0 failed** (16 min 47 s).
- Po poprawkach review (`tests/analytics`, `tests/config`): **227 passed, 0 failed** (2 min 45 s).
- **Reviewer** – bez blokujących w kodzie. Poprawione:
  - W2: test przypięty do wersji z produkcji;
  - W3: montaż łożyska wymagany, ze strefą czasu, testy granicy 4.09 / 5.09;
  - D-a: `min_train_coverage` w (0, 1];
  - D-c: blok `condition` dwa razy dla tego samego id → błąd;
  - D-d: 14 nowych przypadków testów.
- Opisane wyżej: W1 (wdrożenie) i W4 (wybory).
- Bez zmian:
  - D-b: `date.fromisoformat` przyjmuje też `20260905` – istniejący pomocnik etapu 4;
  - D-e: jawny cel trendu – etap 7;
  - D-g: format `1.0%` w CLI.

## Uwaga o dostępie do IPC

1.12 ok. 15:30 laptop odmawiał lokalnie połączeń TCP do IPC przez Tailscale (`connect … Permission denied`), choć `tailscale ping` odpowiadał w 19 ms. Pracowałem przez sieć stanowiska (`192.168.0.215`). To problem po stronie laptopa (zapora lub oprogramowanie ochronne), nie IPC – do sprawdzenia przez Grzegorza. Nocny odczyt postojów pakowaczki (etap 4) idzie przez Tailscale; jeśli się nie połączy, powtórzę go przez sieć stanowiska.

## Dalej

k2 – migracja 019:
- `anomaly_scores` (minuta);
- `events`;
- `anomaly_models`;
- `trend_daily`;
- uprawnienia;
- `data-model.md` i lista tabel w CLAUDE.md (odpowiedź 1).

Czekam na review i „ok” – w tym na decyzję o restarcie symulatora w k4.
