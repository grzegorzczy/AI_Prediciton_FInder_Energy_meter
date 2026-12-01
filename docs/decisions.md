# Decyzje projektowe (rejestr)

Pierwsza wersja: 1.12.2026, zamknięcie etapu 4. Zapisy szczegółowe i uzasadnienia: `docs/handoff/` (plan, raport i review
każdego kroku), decyzje etapu 4: `docs/handoff/e4-decyzje.md`. Tu – stan obowiązujący, w skrócie, z odnośnikiem do źródła.
Zmiana decyzji = nowy wpis z datą (starych nie kasujemy, oznaczamy jako zastąpione).

## Koszty energii (etap 4)

| Id | Decyzja | Źródło |
| --- | --- | --- |
| D1 | Energia do kosztów = **całka mocy czynnej** z `energy_1m` (tylko obecne próbki; brak próbek = NULL, nigdy 0). Stan licznika (krok 100 Wh) tylko jako kontrola dobowa (`within_resolution`) | e4-decyzje |
| D2 | Wyniki w **`energy_state_1m`** (urządzenie × minuta, pełna siatka minut) i **`energy_daily`** (doba lokalna × urządzenie); `machine_states` to funkcja nad minutami | e4-decyzje, K0-U1 |
| D3 | Usługa `aip-analytics` liczy co 60 s minuty starsze niż 2 min, ponownie ostatnie 2 h; zapis idempotentny; zmiana configu → `recompute` okresu (CLI) | e4-decyzje, K3R-U1 |
| D4, D5 | Stany `off` / `idle` / `run` / `no_data` z progów mocy w `config/devices.yaml` (blok `analytics`), bez histerezy; `no_data` = pokrycie minuty < 50 % | e4-decyzje |
| **D7** | **Strata biegu jałowego** = cały ciąg minut `idle` w czasie pracy dłuższy niż `idle_waste_after_min` (5 min) – liczony w całości, nie od 6. minuty (decyzja Grzegorza 30.11.2026). Pobór poza pracą: czuwanie (`off`) i „zostawione po zmianie” (`idle`/`run`) – tylko urządzenia `calendar: shifts` | e4-k3-report-review |
| D6, D12 | **Kalendarz** w `config/site.yaml`: zmiany I 06–14 (pn–sob), II 14–22 (pn–pt), przerwy 10:00/15, 13:30/30, 18:00/15; niedziele i święta – poza pracą. Czas w bazie UTC, doba / zmiana / strefa w `Europe/Warsaw` (doba 23 / 25 h); minuta należy do strefy wg lokalnego czasu początku | e4-decyzje |
| D8, D10 | **Taryfa C22a** (TAURON Dystrybucja, Wrocław + TAURON Sprzedaż) jako lista składników: energia, dystrybucja zmienna, jakościowa, OZE, kogeneracyjna, mocowa – każdy z harmonogramem i wersjami stawek (`valid_from` / `valid_to`, źródło). Stawki 2026 rzeczywiste (TD 2026: 0,2758 / 0,1968 zł/kWh, s. 43; strefy s. 12) | e4-decyzje, e4-k1 |
| Kryterium etapu 4 (1.12.2026) | Koszt doby kontrolnej 25.11.2026 = **504,3412 zł** potwierdzony **trzema przeliczeniami**: aplikacja vs CSV z surowych pomiarów (Claude Code), CSV × ceny godzin (architekt), pulpit „Koszty i stany” dla doby 25.11 (zrzut 11). Ręczny arkusz pominięty – decyzja Grzegorza | etap-4.md |
| D9 | Wszędzie **„koszt zmienny energii netto”**: zł/kWh × kWh, bez VAT i opłat stałych | e4-decyzje |
| D11 | Okna `data_windows` w etapie 4 tylko opisują przyczynę braku danych; obecnych próbek z kosztów nie usuwamy | e4-decyzje |
| **D16** | **Kolejne lata:** aplikacja przełącza się na nowe stawki sama w dniu `valid_from`; brak stawki na dzień → ostatnia znana z flagą `provisional` (koszt oznaczony jako tymczasowy). **Ostrzeżenie** (log usługi + panel „Status cennika”) gdy koniec wpisanych stawek **≤ dziś + 30 dni** (reguła `≤` – decyzja Grzegorza 1.12.2026: stawki do 31.12 ostrzegają od 1.12); ta sama reguła dla końca listy dni wolnych (K0-U5) | e4-decyzje, e4-k5-report-review |
| D16a | **Coroczna aktualizacja (grudzień):** dopisać w `config/site.yaml` nowe wersje stawek (dystrybucja, jakościowa, OZE, kogeneracyjna, mocowa – z taryfy i informacji Prezesa URE) i kolejny rok dni wolnych; **starych wersji nie edytować**. Potem: `python -m analytics.config --check`, restart `aip-analytics`, `python grafana/generate.py` (data dni wolnych w panelu), restart `aip-grafana`, a gdy koszt był już liczony na stawkach tymczasowych – `recompute` za ten okres (`docs/ops/jumo-ipc-setup.md`) | K0-D3, D16 |
| D13 | Rola **`app_analytics`**: SELECT na pomiarach, agregatach, `devices`, `data_windows`; zapis tylko do tabel analityki. `energy_state_1m`: kompresja po 14 dniach, retencja 1 rok; `energy_daily` bez retencji. Kontener 128 MiB | e4-decyzje |
| D14 | Rejestry Findera o podwyższonej rozdzielczości – odłożone (etap 7 albo wcale) | e4-decyzje |
| D15 | Grafana „Koszty i stany”: kafelki dób lokalnych, rozbicia, oś stanów (brak danych szary), bieg jałowy, poza pracą, błędy licznika z linią 1 %, status cennika; zakres paneli [od, do) (bez podwójnej minuty granicznej) | e4-decyzje, e4-k5 |

## Dane i infrastruktura

| Id | Decyzja | Źródło |
| --- | --- | --- |
| K6-U4 (E3) → E4-k6 | Wolne widoki `energy_1m_calc` i `reactive_1h_calc` (LAG po całej historii, ok. 20 s na roku danych) **usunięte migracją 018**; zastępują je funkcje `energy_1m_calc_range` / `reactive_1h_calc_range` (te same wzory, LAG w zakresie) | e4-k2, e4-k6 |
| K2R-U2 | Testy na `aip-test` – jeden przebieg naraz (blokada `flock`, kod 75 dla drugiego) | e4-k2-report-review |
| 30.11.2026 | Dostęp do IPC przez **Tailscale** (`jumo-ipc`, 100.102.169.119); Grafana widoczna w tailnecie (`http://jumo-ipc:3000`), poza nim – bez zmian (sieć stanowiska). „Use Tailscale subnets” na laptopie wyłączone | e4-k1 |
| K4R-U2 | Grafana 512 MiB – zostaje: szczyt 373 MiB (73 %) po pracy z nowym pulpitem w przeglądarce, 165 MiB przy samych zapytaniach paneli; próg zmiany 80 % (K7B-D3) | e4-k5, e4-k6 |

## Licznik i PLC

| Id | Decyzja | Źródło |
| --- | --- | --- |
| **K7R-D2 → K0-D3** | **E2-PLC1 (błędy RS485 Findera): tylko obserwacja.** Decyzja Grzegorza 29.11.2026 zastępuje K7R-D2 („diagnoza przed etapem 4”): przewodu nie ruszamy; panel „Błędy licznika prawdziwego na dobę” z linią **1 %** – powyżej wracamy do diagnozy przewodu, poza tym diagnoza w etapie 7. Wartości: 29.11 – 0,42 %, 30.11 – 0,57 % | e4-k0-review |

## Symulator (dane demo)

| Id | Decyzja | Źródło |
| --- | --- | --- |
| K4R-U1 (E4-k4b) | Pakowaczka czeka na produkt: 3 postoje na każde 8 h zmiany, 10–25 min, moc biegu jałowego, od doby `waits_from` 2026-12-01 (historia bez zmian) – żeby strata biegu jałowego miała treść w demo | e4-k4b |
