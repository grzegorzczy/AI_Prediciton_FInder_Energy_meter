# Decyzje projektowe (rejestr)

Pierwsza wersja: 1.12.2026, zamknięcie etapu 4; etap 5 dopisany 2.12.2026 (E5-k7a). Zapisy szczegółowe i uzasadnienia: `docs/handoff/` (plan, raport i review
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

## Ocena stanu maszyn, anomalie i alarmy (etap 5)

Źródło: `docs/handoff/e5-decyzje.md` (decyzje Grzegorza 1.12.2026), plany, raporty i review `e5-k0` … `e5-k7`. Wartości
w `config/devices.yaml` (blok `condition` pompy) i `config/site.yaml` (`data_diagnostics`), nie w kodzie.

| Id | Decyzja | Źródło |
| --- | --- | --- |
| D1 | Progi drgań wg **ISO 10816-1 (ISO 20816-1), klasa I** (maszyny do ok. 15 kW): **Ostrzeżenie 1,8**, **Alarm krytyczny 4,5 mm/s RMS**; pole `norm` przy urządzeniu. Norma pomp ISO 10816-7 – do sprawdzenia w etapie 7 dla prawdziwej pompy | e5-decyzje |
| D2 | Temperatura łożyska: **Ostrzeżenie 70 °C, Alarm krytyczny 85 °C** (dla prawdziwej maszyny – z DTR producenta) | e5-decyzje |
| D3 | Do oceny tylko **minuty pracy** z `pump_1m` (wszystkie próbki obrotów > 0), bez pierwszych 30 min po starcie; luka > 31 min w pracy = nowy start. Brak danych ≠ zero ≠ postój; błąd komunikacji ≠ anomalia maszyny | e5-decyzje, e5-k3 |
| D4 | **Trend do progu:** dobowa mediana drgań z minut do oceny, ostatnie 14 dób pracy, regresja liniowa logarytmu, przedział 80 % z bootstrapu reszt, poszerzony do ± max(10 %, 1 doba) (P5). Wynik: **„szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s: N (od A do B)”**; bez wyniku („brak trendu”) przy nachyleniu ≤ 0, < 7 dobach pracy albo R² < progu (zasada 8) | e5-decyzje, P5, K0-U2/U3 |
| D5 | **Isolation Forest** = „odchylenie od stanu zdrowego” (nie diagnoza): cechy drgania, temperatura, prąd, przepływ, obroty (mediana 15 min); nauka na **pierwszych 30 dobach po montażu łożyska**, próg = kwantyl 99,5 % wyników nauki; model deterministyczny, bez pliku, wersja = skrót configu i bibliotek. Za mało minut w oknie (< 90 %) – model niedostępny, zdarzenie diagnostyki danych (K0-U4) | e5-decyzje, K0-U4, K1R-U4 |
| D6 | Poziomy: **Informacja** – IF poza progiem ≥ 60 min pracy; **Ostrzeżenie** – mediana 15 min ≥ 1,8 mm/s albo ≥ 70 °C albo górna granica dni ≤ 30; **Alarm** – dolna granica dni ≤ 14; **Alarm krytyczny** – mediana 15 min ≥ 4,5 mm/s albo ≥ 85 °C | e5-decyzje |
| D7 | Cykl zdarzenia w `events`: jedno otwarte na urządzenie × rodzaj, eskalacja w tym samym zdarzeniu (przejścia w `details.transitions`), **zamknięcie z histerezą** (< 90 % progu ostrzeżenia przez 60 min pracy; trend – 2 doby „czyste”, K0-U2); potwierdzanie (`ack`) – etap 6/7 | e5-decyzje, K0-U1, K0-U2 |
| D8 | Liczy usługa **`analytics`** (bez nowego kontenera, bez Grafana Alerting): ocena co 5 min, trend raz na dobę i po starcie; jedna ścieżka kodu dla pętli i **przebiegu wstecznego** (`replay`, K2R-U1: odmawia nadpisania wyników na żywo bez flagi, nie rusza potwierdzonych zdarzeń) | e5-decyzje, K2R-U1 |
| D9 | `aip-analytics` **256 MiB** (scikit-learn, nauka ok. 30 tys. minut) – decyzja Grzegorza po pomiarze | e5-decyzje, e5-k4 |
| D10 | **Diagnostyka danych** osobno od stanu maszyny (kategoria `data`, kolor fioletowy, nigdy czerwony – K6-U3): PLC bez wierszy > 5 min, błędy licznika > 1 % doby, bieg jałowy > 30 min w pracy (Informacja), model IF niedostępny | e5-decyzje, K6-U3 |
| D11 | Grafana: pulpit **„Alarmy”** i ocena stanu na „Pompie” (linie progów, „Stan oceny”, trend z pasem niepewności, historia dni do progu, odchylenie IF); po przekroczeniu progu kafelek dni pokazuje „próg 4,5 mm/s przekroczony”, nie „brak trendu” (K6-U1); test słów zakazanych na tekstach widocznych (K6-U2); zdarzenia z przebiegu wstecznego oznaczone (K6-U3) | e5-decyzje, e5-k6 |
| **D12** | **Po przekroczeniu 4,5 mm/s – wariant [b]: symulowana wymiana łożyska** (decyzja Grzegorza 2.12.2026), po zrzutach Alarmu krytycznego, poza pracą pompy (K7-U2). Nowa `bearing_installed_at` i **ręcznie nowe `anomaly.train_from`** (nie wcześniej niż pierwsza pełna doba lokalna po montażu; ręczna decyzja = zmiana `train_from` w configu; automatyczna nauka po zapełnieniu okna zgodna z D5 – K7-U3). Do końca okna nauki bez nauki i jedno zdarzenie Informacja „uczenie modelu … po wymianie łożyska – okno nauki <od>–<do>” (diagnostyka danych). Trend liczy doby od pierwszej pełnej doby lokalnej po montażu (`trend_from`). Okno `sim_reset` „wymiana łożyska (symulacja)” wyłącza tylko lukę restartu, minuty po wymianie zostają (K7-U4) | e5-k7-plan, e5-k7-review |
| Kryterium etapu 5 | Alarm z trendu **29.11.2026** (15,3 dnia, 13,8–16,8) przed przekroczeniem 4,5 mm/s; wyprzedzenie i trafienie przedziału (29.11 i 1.12) – liczby w k7c (K7-U5; przy chybieniu opis z danych, bez zmiany progów) | e5-k5, e5-k7, e5-k7b-plan |
| Pamięć (review k6c) | Miara pamięci kontenera = **`anon`** z `memory.stat` (bez pamięci podręcznej plików) / `memory.max`; kryterium **`anon` ≤ 80 % i `oom_kill` = 0**; `memory.peak` tylko informacyjnie. **Wyjątek – TimescaleDB:** zapas liczony z **`anon` + `shmem`** (`shared_buffers` zajmują limit i bez swapu nie są odzyskiwalne; review k7a). Pomiar: `docs/ops/mem-anon.sh` | e5-k6c-report-review, e5-k7a, e5-k7a-report-review |
| K5R-U1 / K7-U1 | Luki symulatora: `docs/ops/sim-fill-gaps.sh` – narzędzie `--fill-gaps` (konto tylko do odczytu) + odświeżenie agregatów kontem administratora w kontenerze bazy; wykonywane wyłącznie linie `CALL refresh_continuous_aggregate` dla 5 znanych agregatów, inaczej nic | e5-k5-report-review, e5-k7-review |
| K6c | Kafelki z kilkoma progami barwione progami (`color.mode = thresholds`); **brak odczytu od ponad 1 h – czerwony napis** „brak odczytu” zamiast starej wartości | e5-k6c |
| K6c-U1 | Plików nie czytamy przez kontener Grafany (zaburza miarę pamięci) – tylko z hosta | e5-k6c-report-review |
| S2/S4 (k7a) | Wykresy „ostatnie 90 dni” mają **własną oś czasu z danych** (panel typu trend), niezależną od zakresu pulpitu – także po zaznaczeniu fragmentu myszą; wariant zapasowy (tytuł „dane z 90 dni”) – decyzja po zrzucie 10 | e5-k7-plan, e5-k7-review |
| **Podział etapu 5** | Decyzja Grzegorza 3.12.2026: nie czekamy na Alarm krytyczny. **k7b** – zamknięcie bez wyniku na żywo (3.12); **k7c** (ok. 14–16.12) – Alarm krytyczny na żywo, zrzuty 12–13, liczby kryterium (K7-U5), wymiana łożyska D12 [b] z planem do review (K7aR-U2), uzupełnienie Worda. Dawny zakres „k7b” z `e5-k7-plan.md` to teraz k7c | e5-k7b-plan, e5-k7b-review |
| **Wyjątek od „jeden etap naraz”** | Decyzja Grzegorza 3.12.2026: **etap 6 rusza równolegle z k7c**; praca Claude Code nad etapem 6 dopiero po zamknięciu k7b. **Do końca k7c:** bez zmian modelu pompy w symulatorze i configu oceny pompy (blok `condition` w `config/devices.yaml`); restart `analytics` i `simulator` tylko w k7c; **bez wdrożeń etapu 6 na produkcję 14–16.12 i w dniu wymiany łożyska**; restart collectora (np. dla nazwy kodu 166) dopiero po k7c (K7b-U3) | e5-k7b-plan, e5-k7b-review |
| **Plan do wyjazdu v2 (E6)** | Decyzja Grzegorza 6.12.2026, **v2 zastępuje v1** (wiersz niżej – dalej obowiązuje, poza zmianami): wyjazd w **pt 11.12**, więc **ostatni dzień pracy to czw 10.12**; w pt przed wyjazdem tylko `docker compose stop chat ollama` i kontrola reszty produkcji (przy późniejszym wyjeździe – zapas). **k8 w czw 10.12 rano**, najpóźniej do południa, nawet bez k5 i k7; pobieramy tylko wybrany model albo podpinamy wolumen `aip_ollama` (decyzja w planie k8). Nowe **Z8**: porównanie kandydatów (Q01–Q20 + R1–R5 + warianty P7) w **nocy śr 9.12 → czw 10.12 na `aip-test`** z Ollamą z `aip-bench`, wybór modelu w czw rano; **kryterium 17/20 na produkcji w czw 10.12 po południu**. Z7: k7 (Gemini, atrapa HTTP) równolegle w pn 7.12, strona k6 we wt 8.12. `GEMINI_API_KEY` do czw 10.12 rano | e6-plan-do-wyjazdu-v2 |
| **Plan do wyjazdu (E6)** | Decyzja Grzegorza 6.12.2026: cały etap 6A (k2–k8, z SQL k5 i Gemini k7) gotowy do **pt 11.12**. Zmienia granice **A1, A3, U5** i tryb pracy (Z1–Z7): k7c **po powrocie** – sygnał o Alarmie krytycznym przed wyjazdem nie zatrzymuje etapu 6 (tylko godzina w najbliższym raporcie), zakazy k7c bez zmian (model i config oceny pompy, restart `analytics` i `simulator`); **k8 w czw 10.12, przed k7c, wyłącznie dodawanie** (021, `ollama`, `chat` przez `up -d --no-deps`, Grafana z pulpitem „Czat AI” w osobnym oknie); prawdziwy model na IPC dozwolony do pt 11.12, wieczorem `docker compose stop chat ollama` do końca k7c; k2–k7 bez osobnego planu (plan = rozdz. 3 `e6-k0-plan.md`), `reviewer` tylko w k2, k5, k7, raport ≤ 1 strona; informacyjny przebieg Q01–Q20 na kandydacie w k4; kod bez bazy równolegle w osobnym worktree, gdy krok czeka na review; kolejność ratunkowa: rdzeń k2, k3, k4, k6, k8 + 20 pytań, potem k5, k7, Word | e6-plan-do-wyjazdu |
| **K7aR-U1** | Restarty bazy testowej = **segfault modułu TimescaleDB 2.32.1** przy tworzeniu obiektów 019 na świeżej bazie (dziennik jądra 1.12, 2.12 ×2), nie OOM. Decyzja Grzegorza 3.12.2026 – **[a] + [b]**: obraz bazy bez zmian; `tests/run-tests.sh` zapisuje log bazy testowej z datą przy każdym przebiegu (tylko skrypt testów, bez produkcji). **Zasada od etapu 6:** migracja na produkcję dopiero po **≥ 3 przebiegach tej migracji na świeżej bazie `aip-test` bez segfaultu** (dziennik jądra), a każdy plan migracji produkcyjnej ma kryterium zatrzymania **„awaria bazy przy migracji”**. [c] (inna wersja TimescaleDB) – etap 7, po sprawdzeniu informacji o wydaniach | e5-k7b-report, e5-k7b-report-review |
| K7aV-U1 / K7b-U2 | **Wartość spoza mapowania w panelu stanu = czerwony „wartość nieznana”** (kod błędu licznika: „kod nieznany”), nigdy kolor „brak błędu”: mapowanie zakresu za mapowaniem wartości i stały czerwony kolor pola, dla wszystkich paneli stanu (osie stanów i kafelki „Stan licznika”, „Stan PLC” – review k7b W1). Kod 166 – w panelu „166 kod nieznany”; nazwa dopiero po potwierdzeniu z dokumentacji CODESYS, razem z wpisem w collectorze (K7b-U3) | e5-k7a-visual-review, e5-k7b-review |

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
