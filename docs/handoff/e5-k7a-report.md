# E5-k7a – raport (zamknięcie etapu 5, część A)

Data: 2026-12-03. Podstawa: `e5-k7-plan.md` (`8accc2c`), `e5-k7-review.md` (`97da9f5`, K7-U1…U6), decyzja Grzegorza 2.12:
**„Ok, D12 [b], k7a”**. Kod: `e77f925`, dokumentacja `b625f68`; Grafana wdrożona 3.12 ok. 10:05 (`git pull --ff-only` z `24657c1`, bez restartu kontenerów). Analityka (kod D12 [b])
**nie** wdrożona – obraz `aip-analytics:local` bez zmian, wdrożenie w k7b razem z wymianą łożyska (K7-U2).

## 1. Poprawki z przeglądu wizualnego (S1–S4) i drobne

| Id | Co zmienione | Jak sprawdzone |
| --- | --- | --- |
| **S1** „Stan oceny” | Data z **ostatniego przejścia poziomu** (`details.transitions[-1].at`), w nawiasie początek zdarzenia. Rodzaje dobowe (trend, błędy licznika): doba = doba lokalna chwili przejścia − 1 s (przejście zapisuje się o 00:00 doby następnej) – dla pierwszego przejścia daje dokładnie `opened_day`. Jedno przejście – tekst jak dotąd | testy: dwa przejścia (dobowe i minutowe), jedno przejście, zgodność reguły doby z usługą (`test_level_day_rule_matches_the_service`); produkcja – odczyt przez API (pkt 4) |
| **S2** „Trend drgań z minut pracy (ostatnie 90 dni)” | Panel **typu trend** z osią X z danych (pole „Data”, ms) i wierszami-wartownikami „teraz − 90 dni” i „teraz” – oś zawsze 90 dni, niezależnie od zakresu pulpitu (także zaznaczonego myszą). `timeFrom` usunięty. Granice wartości tylko w nadpisaniach serii (lekcja k6b V1); słupki „Minuty pracy” zostały | `test_own_axis_spans_90_days_for_any_dashboard_range` (zapytanie przez API Grafany z zakresem bezwzględnym 7 dni i 2 h), test z k6b obejmuje oba panele; dane symulatora: 90 dni ± 300 s, 65–74 doby pracy, wzrost |
| **S3** „Wiersze na minutę w bazie” | Przy zakresie > 24 h tekst „Panel tylko dla zakresów do 24 h – wybierz krótszy zakres” (`noValue`); zapytanie bez zmian | test odcisków etapu 2 (zmiana tylko tekstu braku wartości) |
| **S4** „Szacowana liczba dni … – historia” | Jak S2 | jak S2; historia bez wartowników = 15 wierszy |
| D1 (k6c) | Opis „Wieku ostatniego odczytu”: kolory i „brak odczytu od ponad 1 h – czerwony napis” | test odcisków etapu 2 |
| k6b | Opis „Odchylenia od stanu zdrowego”: „Pusta siatka = brak minut pracy w zakresie (postój)” | – |
| K7-U4 | Nowa tabela „Alarmy” → **„Okna danych w zakresie”** (`data_windows`: od, do, rodzaj po polsku, opis, „wyłączone z oceny”); rodzaj `sim_reset` = „wymiana łożyska (symulacja)” | test: każdy rodzaj z migracji ma polską nazwę; okno wymiany łożyska widoczne w tabeli przez API |

Wariant zapasowy S2/S4 (tytuł „dane z 90 dni”) – niepotrzebny, jeśli zrzut 10 pokaże oś 90 dni.

## 2. K5R-U1 / K7-U1 – `docs/ops/sim-fill-gaps.sh`

`sh docs/ops/sim-fill-gaps.sh --from … --to … [--devices …] [--no-refresh]`:
1. narzędzie `simulator.backfill --fill-gaps` (konto `app_reader`, bez zmian w narzędziu);
2. przy kodzie 0 – odświeżenie agregatów w kontenerze bazy kontem administratora (`docker compose exec timescaledb psql`,
   hasło zostaje w kontenerze, `.env` nieczytany);
3. dla zakresu ≤ 2 doby – kontrola brakujących minut urządzeń sim w `pump_1m` i `energy_1m`.

**K7-U1:** do psql trafiają wyłącznie linie dokładnie w postaci
`CALL refresh_continuous_aggregate('<energy_1m|energy_ext_1m|energy_1h|energy_ext_1h|pump_1m>', '<chwila ISO>Z', '<chwila ISO>Z');`.
Kandydaci = wszystko po znaczniku „odśwież agregaty kontem administratora” **oraz** każda linia zaczynająca się od `CALL` w całym
wyniku; jedna nieznana linia → kod 3, **nic nie wykonane**. Lista widoków = `simulator.backfill.REFRESH_VIEWS` (test pilnuje
zgodności i tego, że wzorzec przyjmuje dokładnie polecenia generowane przez narzędzie).

Test `tests/ops/fill-gaps-test.sh` (`aip-test`, 3.12): **wszystkie przypadki OK**, kod 0.

| Przypadek | Oczekiwane | Wynik |
| --- | --- | --- |
| obca linia w bloku poleceń (`DROP TABLE devices;`) | kod 3, agregaty i `devices` nietknięte | OK |
| `CALL` na nieznany widok (`measurements`) poza blokiem | kod 3, nic nie wykonane | OK |
| data spoza ISO 8601 (`…'; DROP TABLE devices; --`) – przegląd A1 | kod 2 przed narzędziem, nic nie wykonane | OK |
| `--from=X` | kod 2 z podpowiedzią | OK |
| narzędzie kończy się kodem 1 | kod 1, bez odświeżania | OK |
| `--no-refresh` | kod 0, agregaty bez minut z zakresu | OK |
| odświeżenie tylko energii (pompa pominięta) | kod 5, „pump_1m – brakujących minut 10” | OK |
| pełny przebieg, minuty sprzed 10 i 12 dni (poza oknem polityk) | kod 0, `pump_1m` / `energy_1m` = 30/30 minut | OK |
| `--devices pump` | kod 0, kontrola tylko `pump_1m` | OK |
| **pomiar:** 1 doba licznika co 1 s (518 400 wierszy) w skompresowanym chunku | 1440 minut w `energy_1m` | **odświeżenie 4 s, z kontrolą 5 s** |

## 3. D12 [b] – kod i testy wymiany łożyska (bez wdrożenia)

- **Trend od nowego łożyska.** `ConditionConfig.trend_from` = pierwsza pełna doba lokalna po `bearing_installed_at` (montaż
  o północy lokalnej – ta doba; w ciągu doby – następna). `fit_trend(…, since)` pomija doby wcześniejsze. Dla obecnego configu
  (montaż 4.09 22:00 UTC = 5.09 00:00 lokalnie) `trend_from` = 5.09 – historia bez zmian.
- **IF po wymianie (K7-U3).** Dopóki okno nauki trwa (`train_to` > teraz) – **bez nauki** (także gdy pokrycie już wystarcza),
  przyczyna `window_open` i **jedno** zdarzenie diagnostyki danych (fioletowe) z poziomem Informacja:
  „Informacja: uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – okno nauki 16.12.2026–14.01.2027; ocena
  odchylenia od 15.01.2027, progi i trend działają dalej” (przykład dla wymiany 15.12). Ponowna próba **zaraz po końcu okna**
  (nie po dobie), model uczy się sam (D5) i zamyka zdarzenie („model nauczony”). Gdy po końcu okna minut jest za mało –
  Informacja zamknięta („zmiana przyczyny”), otwarte Ostrzeżenie o brakach danych (K0-U4); to samo przy kolejnej wymianie
  z otwartą Informacją (nowe okno).
- **Ręczna decyzja = zmiana `train_from` w configu** (walidacja odrzuca okno sprzed montażu – czytelny błąd z miejscem).
- Runbook: procedura wymiany (pn–pt po 22:00, `sim-fill-gaps.sh` na lukę restartu, okno `sim_reset` tylko na lukę – K7-U4).

Testy (nowe):
- trend: doby starego łożyska poza oknem – „za mało dób”, potem dopasowanie tylko z nowych (płaskie → brak trendu);
- config: `trend_from` dla montażu o północy CEST, 22:30 CET i północy CET; nowa data montażu ze starym `train_from` albo
  z `train_from` = doba montażu (22:30) → błąd, z pierwszą pełną dobą → `train_to` 14.01.2027;
- DB (ciąg syntetyczny): doba starego łożyska 5 mm/s i 88 °C, potem 1,1 mm/s i 55 °C → zdarzenia drgań i temperatury
  (Alarm krytyczny) zamknięte histerezą (`below_hysteresis`) pierwszej doby nowego łożyska; jedno zdarzenie Informacja
  z datami okna, brak wyników IF; trend `too_few_days` od nowej doby; po końcu okna – zmiana przyczyny;
- DB: okno nauki trwa przy wystarczającym pokryciu – brak modelu i jedna Informacja; ten sam proces 5 min po końcu okna – model
  z oknem [D0, D0+7), zdarzenie zamknięte „model nauczony”;
- symulator: drgania ok. 1,1 mm/s od nowej daty montażu – istniejący test `test_bearing_replacement_resets_the_pump_but_not_the_energy_counters`.

**Po drodze (przegląd i testy):**
- Pierwsza wersja uczyła model także w trwającym oknie, gdy pokrycie przekroczyło 90 % (reviewer W1: ok. 1 doby przed końcem
  okna – model z niepełnego okna), i ponawiała próbę dopiero po dobie (W2). Poprawione jak wyżej, test
  `test_if_waits_for_the_end_of_the_training_window_even_with_enough_minutes`.
- Walidacja dopuszczała `train_from` = doba montażu w ciągu doby (W3: minuty starego łożyska w oknie nauki). Teraz
  `train_from` ≥ pierwsza pełna doba po montażu (= `trend_from`); komunikat „… przed pierwszą pełną dobą po montażu łożyska (…)”.
- Przebieg wsteczny dób sprzed wymiany liczy trend bez `trend_from` (C1) – historia 29.11 i 1.12 (K7-U5) nie zginie.
- **Świadoma różnica (do wiadomości architekta):** test „nadrabianie = porcje” zaczyna porcje od końca okna nauki (D0+7).
  W trwającym oknie przebieg na żywo nie liczy IF dla minut okna i potem ich nie nadrabia, a przebieg wsteczny uruchomiony po
  oknie policzy je nowym modelem (z założenia ok. 0,5 % minut nauki wypada poza progiem, więc może otworzyć Informację IF
  w oknie). Tak było już przed k7a przy pokryciu < 90 %. Runbook: nie uruchamiać `condition-replay --overwrite-live` od daty
  wymiany bez potrzeby.

## 4. Porządki, pamięć, produkcja

- **Obrazy `pre-e5k5` usunięte** (2.12 23:41): `docker ps -a --filter ancestor=…` puste → `docker rmi` – `aip-analytics:pre-e5k5`
  (136 MB) i `aip-simulator:pre-e5k5` (137 MB), razem ok. 273 MB. Droga powrotu: commit sprzed zmiany i `docker compose build`.
- **`docs/ops/mem-anon.sh`** (bez sudo; pliki cgroup czytelne – K7-U6 bez zatrzymania; brak pliku ≠ brak uprawnień – osobny
  komunikat), produkcja 2.12 23:41:

| Kontener | anon MiB | limit MiB | anon % | shmem MiB | peak MiB | oom_kill |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| aip-analytics | 81 | 256 | 31,8 | 0 | 111 | 0 |
| aip-collector | 25 | 128 | 19,2 | 0 | 35 | 0 |
| aip-grafana | 146 | 512 | 28,5 | 0 | 512 | 0 |
| aip-ingest | 27 | 128 | 20,8 | 0 | 38 | 0 |
| aip-mosquitto | 2 | 64 | 2,7 | 0 | 8 | 0 |
| aip-simulator | 22 | 128 | 17,0 | 0 | 33 | 0 |
| aip-timescaledb | 30 | 1536 | 2,0 | 406 | 1536 | 0 |

  Kryterium (`anon` ≤ 80 %, `oom_kill` = 0) spełnione wszędzie. `peak` Grafany i bazy = limit, bo liczy pamięć podręczną
  plików (stąd miara `anon`); `shmem` bazy to bufory PostgreSQL (`shared_buffers`) – też zajmują limit i bez swapu nie są
  odzyskiwalne, więc zapas bazy oceniam po `anon` + `shmem` (ok. 28 %; uwaga reviewera B4).
- **Produkcja po wdrożeniu Grafany (3.12 ok. 10:08):**
  - `python3 tests/grafana/prod_panels.py`: **484 zapytania, 0 błędów, 0 ostrzeżeń** (zakresy 15m / 6h / 24h / 7d); lista
    „puste z natury” wypisywana zawsze, z powodem przy każdym panelu;
  - S1 przez API (`/api/ds/query`, zapytanie kafelka): **„Alarm: Trend drgań do progu od doby 29.11.2026 (zdarzenie od doby
    19.11.2026); otwartych zdarzeń: 3”** – zgodnie z planem;
  - S2/S4: „Trend drgań z minut pracy (ostatnie 90 dni)” 79 wierszy (77 dób + 2 wartowniki), „… – historia” 91 – przy każdym
    zakresie pulpitu tyle samo;
  - `mem-anon.sh` po wdrożeniu: wszystkie `ok`, kod 0; Grafana `anon` 180 / 512 MiB (35,2 %), baza `anon` + `shmem` 424 / 1536 MiB;
  - `docker images | grep pre-e5k5` – pusto.

## 5. Dokumentacja

- `docs/decisions.md` – sekcja etapu 5: D1–D12 (D12 [b] z K7-U3), kryterium, miara pamięci `anon`, K5R-U1/K7-U1, k6c, S2/S4.
- `docs/stages/etap-5.md` – **szkic**: checklista 14 punktów (pkt 2 i 13 sprawdzone w k7a), wyniki kroków, zrzuty, typowe problemy.
- `docs/plan.md` – stan etapu 5; `docs/grafana.md` – odczyt S1–S4, „Okna danych”, `prod_panels.py`; `docs/data-model.md` –
  `trend_from`, zdarzenie `window_open`; `docs/ops/jumo-ipc-setup.md` – `sim-fill-gaps.sh`, `mem-anon.sh`, procedura wymiany łożyska.

## 6. Testy i reviewer

Testy na `aip-test` (3.12, jeden przebieg naraz, po wszystkich poprawkach):

| Zestaw | Wynik |
| --- | --- |
| `tests/analytics` (po W1–W3) | **257 passed**, 0 failed (6 min) |
| `tests/analytics/test_condition_{config,db,trend}.py` (po ostatnich drobnych) | **96 passed** |
| `tests/grafana`, `AIP_SLOW_PANELS=1` | **221 passed**, 0 failed (14 min 22 s) |
| `tests/simulator/test_sim_backfill.py`, `test_sim_pump.py` | **23 passed** |
| `tests/simulator` (cały, przed poprawkami po reviewerze – bez zmian w symulatorze) | passed, 3 pominięte (pomiary `run-perf.sh`) |
| `sh tests/ops/fill-gaps-test.sh` | wszystkie przypadki OK |

Po drodze:
- Pierwszy przebieg analityki: 1 failed (opisane w sekcji 3) i 2 errors – **restart bazy testowej** `aip-test` w trakcie
  („server closed the connection”, „not yet accepting connections”, ten sam objaw co K6R-U2 w etapie 4); powtórzone osobno – passed.
- Grafana: 1 failed – strażnik „SYMULACJA nie z nazw urządzeń” łapał klucze `sim_reset` / `sim_backfill` (rodzaje okien
  z migracji, nie urządzenia). Test zawężony: wycina tylko te dwa klucze słownika, reszta sprawdzenia bez zmian.

**Reviewer** (agent `reviewer`; dwa pierwsze uruchomienia zawiesiły się bez wyniku, przegląd podzielony na dwie części):
- Grafana (S1–S4, testy): **ważnych usterek brak**. Drobne wzięte: `transitions = null` (zagnieżdżony CASE), test granic osi Y
  w S2/S4. Do zrzutu 10: czy panel trend rysuje adnotacje okien `data_windows` (prawdopodobnie nie – oś liczbowa); jeśli nie,
  okno wymiany łożyska widać w tabeli „Okna danych w zakresie” i na wykresach czasu „Pompy”. Pozostawione: początek osi może
  wypaść do ok. doby przed „teraz − 90 dni” (pierwsza doba danych), asercja testu opiera się na fixture.
- Skrypty i D12 [b]: **3 ważne – poprawione** (W1, W2, W3 w sekcji 3); drobne wzięte: A1 (walidacja dat), A2 (kod 4 przy
  błędzie kontroli), A3 (`--from=X`), B1–B3, B5, C1, C3. Pozostawione: C2 (`source = live` zdarzenia modelu w przebiegu
  wstecznym – jak przed k7a), A4 (wcięte `CALL` → kod 3, bezpieczna porażka).
- Druga runda (tylko poprawki): **ważnych brak**; poprawione: kod wyjścia przy braku `oom_kill` (2, nie 1), pusta odpowiedź
  psql w kontroli (kod 4), komunikat walidacji „przed pierwszą pełną dobą po montażu łożyska”, opis w raporcie.

## 7. Zrzuty do zrobienia (Grzegorz, Ctrl+F5)

| Plik | Ustawienia | Co ma być widać |
| --- | --- | --- |
| `09-pompa-stan-oceny-od-doby.png` | „Pompa”, 7 dni | „Stan oceny”: „Alarm: Trend drgań do progu od doby 29.11.2026 (zdarzenie od doby 19.11.2026)” (S1) |
| `10-pompa-trend-90d-zakres-bezwzgledny.png` | „Pompa”, **fragment zaznaczony myszą** na dowolnym wykresie czasu (zakres bezwzględny, jak zrzut 04) | „Trend drgań z minut pracy (ostatnie 90 dni)” i „Szacowana liczba dni – historia” nadal na osi ok. 4.09–3.12 (S2, S4) |
| `11-diagnostyka-wiersze-7d.png` | „Stan i diagnostyka”, 7 dni | „Wiersze na minutę w bazie”: „Panel tylko dla zakresów do 24 h – wybierz krótszy zakres” (S3) |

## 8. Następny krok

Stop – czekam na review architekta i „ok” Grzegorza. k7b (ok. 12–15.12): Alarm krytyczny na żywo, zrzuty 12–13, liczby
kryterium pkt 1 (K7-U5), potem wymiana łożyska (D12 [b], pn–pt po 22:00), ostateczna checklista.
