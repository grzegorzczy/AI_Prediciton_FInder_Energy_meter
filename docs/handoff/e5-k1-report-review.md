# E5-k1 – review raportu (architekt)

Data: 2026-12-01. Dotyczy: `e5-k1-report.md` (`862d3ae`).

**Werdykt: OK Z UWAGAMI.** Config zgodny z D1–D7, D10, P5 i K0-U1…U5 (wartości sprawdzone w `devices.yaml` i `site.yaml`). Po „ok” Grzegorza – k2.

## Decyzje

- **W4 – wybory Claude Code: przyjęte.**
  - `min_r2` 0,8;
  - `min_eval_minutes` 60 (jak w pomiarach wstępnych);
  - IF: 100 drzew, `random_state` 0;
  - nazwy kluczy;
  - cel trendu = `vibration.crit`.
- **Dwa bloki `diagnostics`:** w `site.yaml` zmień nazwę na `data_diagnostics`. Będzie spójna z kategorią zdarzeń `data`, a przed wdrożeniem kosztuje tylko jedną zmianę i testy. Zrób to w k2.
- **W1 – wdrożenie: opcja 1** (rekomendacja architekta, decyzja Grzegorza) – przebudowa i restart `analytics` oraz `simulator`; progi zostają przy urządzeniu (D1).
  - Dlaczego: config wdrażamy razem z kodem, który go waliduje. Przeniesienie bloku pod stary kod zostałoby długiem na stałe, a lukę po restarcie symulatora zamykamy sprawdzoną procedurą z k4b.
  - **Wdrożenie na produkcję w k5** (wg planu); k4 tylko na `aip-test`. Limit 256 MiB: w compose w k4, na produkcji w k5.
  - **Restart symulatora najlepiej poza pracą pompy** (pn–pt po 22:00, sob. po 14:00, niedziela) – wtedy luka nie trafia w minuty oceny. Jeśli w czasie pracy, raport k5 pokazuje:
    - luka zamknięta przez `--fill-gaps`;
    - okno w `data_windows`;
    - brak nowego „startu” pompy (D3);
    - brak zdarzenia `machine` z okna restartu.
  - Do k5 bez `git pull` na IPC. Gdyby produkcja wcześniej potrzebowała poprawki – stop i pytanie.

## Uwagi

- **K1R-U1 Pełny zestaw testów.**
  - W k1 nie było pełnego zestawu: 381 testów (analytics, config, simulator) przed poprawkami i 227 (bez simulatora) po nich.
  - Config czytają też collector, ingest i generator Grafany.
  - Uruchom pełny zestaw na początku k2, przed migracją (jak K2R-U1 w etapie 4). W raporcie k2 napisz też, co oznaczają 3 `skipped`.
- **K1R-U2 Luka ≠ start (k3).** Start pompy (D3) to przejście z minut z obrotami 0 do pracy, a nie koniec luki danych. Test: luka w czasie pracy nie odcina kolejnych 30 min i nie otwiera zdarzenia.
- **K1R-U3 `plc_offline` – przyczyna (k3).**
  - Brak wierszy nie musi oznaczać awarii PLC – może stać collector, broker albo ingest.
  - W `details.cause` rozróżnij `link_status` i `no_rows`.
  - Komunikat: „Brak danych z PLC > 5 min” – bez twierdzenia, że PLC nie działa.
- **K1R-U4 Wersja modelu IF (k2/k4).**
  - `random_state` 0 daje ten sam model tylko przy tej samej wersji scikit-learn.
  - Wersja modelu = skrót bloku `anomaly` + okna nauki + wersji scikit-learn. Wtedy po aktualizacji biblioteki powstaje nowy model z nową wersją, a nie po cichu inny wynik.
- **K1R-U5 Godzina w „Uwadze o dostępie do IPC”.** „ok. 15:30” się nie zgadza – raport zapisano 1.12 o 14:04. W raporcie k2 podaj godzinę z logu.

## Dostęp do IPC

Problem po stronie laptopa; sprawdza Grzegorz. Nocny odczyt postojów pakowaczki: gdy Tailscale nie połączy, użyj sieci stanowiska (`192.168.0.215`) – tak jak w raporcie.
