# E4-k5 – plan (krótki): Grafana „Koszty i stany” (D15)

Data: 2026-12-01. Podstawa: `e4-k0-plan.md` (wiersz k5), `e4-decyzje.md` D15/D16, K0-U5…U7, K0-D3, K3 (`within_resolution`),
K4R-U2, `e4-k4b-report-review.md`. Grafana tylko czyta (`app_reader`, SELECT na `energy_state_1m`, `energy_daily`, `tariffs` –
już nadane w 015). Bez zmian w bazie, usługach i symulatorze.

## 0. Najpierw (pierwsza pozycja raportu k5)

- **Strata biegu jałowego pakowaczki za 1.12** (pierwsza doba z postojami): z `energy_state_1m` – liczba postojów (ciągi
  `idle_waste`), minuty, kWh, zł; z `energy_daily` – `idle_waste_min/_wh/_zl` (doba jeszcze niezamknięta, więc wartości bieżące;
  ponowny odczyt po północy). Oczekiwane: 6 postojów, 60–150 min. Porównanie z modelem symulatora (te same postoje z ziarna).
- **E2-PLC1 za 30.11:** udział `meter_error_s` Findera w dobie (jedno zapytanie, K0-D3), próg 1 %.

## 1. Dashboard `aip-koszty` „Koszty i stany” (`grafana/generate.py` → `grafana/dashboards/koszty.json`)

Podpis w opisie i na górze: **„koszt zmienny energii netto”** (bez opłat stałych, bez VAT). Urządzenia sim z „(SYMULACJA)”
(ten sam mechanizm co w innych dashboardach). Zmienna urządzenia (wiele / wszystkie). Domyślny zakres: dziś.

| Wiersz | Panele | Źródło |
| --- | --- | --- |
| Koszt | kafelki: dziś / wczoraj / 7 dni / ten miesiąc (zł, kWh); dziś – oznaczenie „doba trwa” | `energy_daily` (zamknięte doby) + `energy_state_1m` (dziś) |
| Rozbicie | koszt wg urządzeń, wg stref (szczyt / pozaszczyt), wg zmian, wg składników ceny (etykiety z `tariffs.label`) | `energy_daily.cost_by_component_zl`, `energy_state_1m` (strefa, zmiana) |
| Stany | oś stanów: off / idle / run, **`no_data` szary**, nie czerwony; adnotacje `data_windows` jako przyczyna braku (K0-U7); idle_waste wyróżniony | `machine_states()`, `data_windows` |
| Bieg jałowy | strata: h, kWh, zł na urządzenie i doba; lista postojów (od–do, min, zł) | `energy_state_1m.idle_waste`, `energy_daily.idle_waste_*` |
| Poza pracą | pobór w czuwaniu (`off`) i „zostawione po zmianie” (`idle`/`run`), zł; moc bazowa urządzeń `shifts` i floty (mediana sumy mocy w `off_hours`, opis: flota łączy real i sim – K0-U6) | `energy_daily.off_hours_*`, `base_power_w`, `energy_state_1m` |
| Jakość danych | udział `meter_error_s` Findera na dobę z **linią 1 %** (E2-PLC1); pokrycie i szacunek z uzupełnieniem (pokrycie ≥ 0,5) obok kosztu zmierzonego | `energy_daily` |
| Status cennika i kalendarza | „stawki tymczasowe od …” (D16; koniec znanych stawek < 30 dni – ostrzeżenie), koniec listy dni wolnych (K0-U5), aktualne stawki składników | `tariffs`, `energy_state_1m.price_provisional` |

Link do nowego dashboardu w nawigacji pozostałych (generator dopisuje sam). `within_resolution` (K3): panel tylko z wynikiem
dziennym z kontroli (porównanie całki z przyrostem licznika), jeśli zmieści się w < 1 s; inaczej zostaje w `ops/kontrola-dnia.sql`
i opiszę to w raporcie.

## 2. Testy (`tests/grafana/`)

- generator: struktura, uid, unikalne tytuły, „(SYMULACJA)”, podpis „koszt zmienny energii netto”, `no_data` szary, linia 1 %;
- panele na `aip-test` (`slow`): każde zapytanie wykonuje się kontem `app_reader`, zwraca dane, **czas < 1 s** dla zakresu
  dziś / 7 dni / miesiąc; zgodność liczb: suma kafelka „wczoraj” = suma `energy_daily` (do 0,01 zł); oś stanów bez dziur w minutach;
- pełny zestaw przed wdrożeniem (jeden przebieg naraz, blokada flock).

Reviewer: nie jest obowiązkowy (bez zmian collector / ingest / broker / migracje) – uruchomię go i tak na generatorze, bo panele
kosztów to kryterium etapu.

## 3. Wdrożenie i pomiar

`git pull` na produkcji, restart tylko `aip-grafana` (provisioning). **K4R-U2:** szczyt pamięci Grafany przy pierwszym otwarciu
nowego dashboardu (zakres dziś i miesiąc, `memory.peak` cgroup); > 80 % z 512 MiB → propozycja limitu 640 MiB z nową sumą budżetu
do decyzji (nie zmieniam sam). Zrzuty – Grzegorz (`docs/images/etap4/03-…`): dziś, 7 dni, oś stanów pakowaczki z postojami.

## Pliki

`grafana/generate.py`, `grafana/dashboards/koszty.json` (+ linki w pozostałych `*.json` z generatora), `tests/grafana/…`
(nowy test paneli kosztów, ewentualnie wspólne helpery), `docs/handoff/e4-k5-report.md`.

## Ryzyka

- Zapytania „miesiąc” po `energy_state_1m` (do 31 × 1 440 × 6 wierszy) – rozbicia liczę z `energy_daily`, `energy_state_1m` tylko
  dla doby bieżącej i osi stanów.
- Pamięć Grafany – pomiar wyżej, decyzja o limicie po stronie Grzegorza.

Commit w tym kroku: `CLAUDE.md` (reguła języka), `e4-k4b-report-review.md`, zrzuty k4 (`01-…`, `02-…`; link w `etap-4.md`
przy zamknięciu etapu w k6), ten plan. Czekam na review i „ok”.
