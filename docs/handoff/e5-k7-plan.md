# E5-k7 – plan: zamknięcie etapu 5

Status: **DO PRZEGLĄDU**. Data: 2026-12-02.

Podstawa:
- `e5-k6-visual-review-2.md`: k6, k6b i k6c przyjęte; kryterium pkt 2 (Alarm z trendu przy drganiach < 4,5 mm/s) spełnione na zrzucie 03; do poprawy S1–S4.
- `e5-k5-report-review.md`: K5R-U1 i K5R-U3.
- `e5-k6c-report-review.md`: miara pamięci `anon` i `oom_kill`, K6c-U1.
- `e5-k0-plan.md` (wiersz k7) i `e5-decyzje.md` (D12).

Zrzuty 01–08 i 21 są w `docs/images/etap5/`. Commituję je z tym planem razem z plikami architekta (`e5-k6-visual-review-2.md`, `e5-k6c-report-review.md`), bez zmian.

## Cel kroku

Domknąć etap 5:
- poprawki S1–S4;
- narzędzie `--fill-gaps`, które samo odświeża agregaty;
- porządki (obrazy `pre-e5k5`);
- druga połowa kryterium pkt 2 – **zrzut Alarmu krytycznego po przekroczeniu 4,5 mm/s** (ok. 12–14.12);
- decyzja D12 i jej wykonanie;
- `docs/stages/etap-5.md` z checklistą dla Grzegorza.

**Podział na dwa kroki (decyzja K7-D4).** Alarm krytyczny pojawi się najwcześniej 12.12, więc część pracy może powstać teraz:

| Krok | Kiedy | Zakres | Koniec |
| --- | --- | --- | --- |
| **k7a** | po „ok” tego planu | S1–S4, K5R-U1, D1 (opis „Wieku”), usunięcie `pre-e5k5`, skrypt pamięci `anon`, `prod_panels.py` z ostrzeżeniem o pustych panelach, szkic `etap-5.md`, `decisions.md` D1–D12; przy wariancie D12 [b] – też kod i testy wymiany łożyska (bez wdrożenia) | raport `e5-k7a-report.md`, zrzuty 09–11 |
| **k7b** | ok. 12–15.12, po pojawieniu się Alarmu krytycznego | sprawdzenie na produkcji, zrzuty 12–13, liczby kryterium pkt 1 (wyprzedzenie, trafienie prognozy), wykonanie D12 (przy [b]), ostateczna checklista, pełne testy, reviewer | raport `e5-k7b-report.md`, checklista do akceptacji |

## 1. Poprawki z przeglądu wizualnego (S1–S4) – k7a

| Id | Przyczyna (sprawdzona) | Poprawka |
| --- | --- | --- |
| **S1 „Stan oceny” – data poziomu** | Zapytanie kafelka bierze `details.opened_day` (trend) albo `opened_at`, czyli otwarcie zdarzenia, a nie chwilę obecnego poziomu. Zdarzenie trendu eskaluje w miejscu: Ostrzeżenie 19.11 → Alarm 29.11 (K0-U1). Tak samo przy Alarmie krytycznym: drgania eskalują zdarzenie otwarte 20.10. | Data z **ostatniego wpisu `details.transitions`** (czyli przejścia na obecny poziom), a w nawiasie początek zdarzenia. Przykłady: „Alarm: trend drgań do progu od doby 29.11.2026 (zdarzenie od doby 19.11.2026)” i „Alarm krytyczny: drgania od 14.12.2026 10:17 (zdarzenie od 20.10.2026 10:02)”. Przy jednym przejściu tekst bez zmian. Dla rodzajów dobowych (trend, błędy licznika) dobę liczę tak, żeby dla pierwszego przejścia wychodziła `opened_day` (test pilnuje tej zgodności). Poprawka jest ważna do zrzutu Alarmu krytycznego. |
| **S2 „Trend drgań z minut pracy (ostatnie 90 dni)”** | Panel **ma** `timeFrom = 90d`. Na zrzucie 04 był jednak **zakres bezwzględny** („2026-11-25 21:25:26 to 2026-12-02 21:25:34”, po zoomie albo z linku), a przy takim zakresie Grafana pomija `timeFrom`. To ta sama przyczyna co K7C-V1 w etapie 3. Dane 90 dni są w SQL, ale oś pokazuje zakres pulpitu. | Panel typu **trend** z osią X z danych (pole „Data”), jak „Trend drgań do progu”, który na zrzucie 04 ma własną oś 16.11–16.12 niezależnie od zakresu. Oś wtedy **zawsze** obejmuje 90 dni, a tytuł zostaje prawdziwy. Lekcja z V1: na polu X żadnych `min`/`max`/`axisSoft*` (test z k6b obejmie oba nowe panele). **Ryzyko:** słupki „Minuty pracy” (prawa oś) w panelu trend. Jeśli Grafana 13 ich nie narysuje, zmienię je na punkty albo linię schodkową. **Wariant zapasowy:** zostawić `timeFrom` i zmienić tytuł na „… (dane z 90 dni)”. |
| **S3 „Wiersze na minutę w bazie” – „Brak danych” przy 7 dniach** | **Zamierzone:** zapytanie ma warunek „zakres ≤ 24 h”, a opis kończy się zdaniem „Panel dla zakresów do 24 godzin”. Bez tego zapytanie liczyłoby `count(*)` po surowych pomiarach z 7 dni, czyli ok. 8 mln wierszy. Na zrzucie 21 widać jednak tylko „Brak danych”, bez wyjaśnienia. | Tekst przy braku wartości: „Panel tylko dla zakresów do 24 h – wybierz krótszy zakres”. Do `prod_panels.py`: **ostrzeżenie** (nie błąd) dla panelu, który zwraca 0 wierszy. Wyjątki z listy w skrypcie, każdy z powodem: panele z warunkiem zakresu (wykrywane po znaczniku w SQL) i panele, które bywają puste z natury (np. błędy w zakresie). Podsumowanie: liczba zapytań, błędów i ostrzeżeń. Ta sama luka co wcześniej z `$pump`. |
| **S4 „Szacowana liczba dni – historia”** | Jak S2: panel ma `timeFrom = 90d` i dane 90 dni w SQL, ale przy zakresie bezwzględnym oś szła za pulpitem. | Jak S2: panel trend z osią X z danych, zawsze 90 dni. Widać wtedy przecięcie 30 dni (19.11) i 14 dni (29.11). |

**Przy okazji (drobne z raportów, bez zmian zapytań):**
- **D1 z k6c:** opis „Wieku ostatniego odczytu” uzupełniony o „pomarańczowy od 10 s, czerwony od 60 s; brak odczytu od ponad 1 h – czerwony napis”.
- **Kosmetyka z k6b:** w „Odchyleniu od stanu zdrowego” pusta siatka zamiast „No data” przy zakresie bez minut pracy. Do opisu panelu dopisuję „pusta siatka = brak minut pracy w zakresie”. Zmiana mechanizmu przerw z V4 nie wchodzi w grę.

Wdrożenie S1–S4 i D1: `git pull --ff-only`, bez restartu kontenerów (provisioning co 30 s).

## 2. K5R-U1 – `--fill-gaps` odświeża agregaty sam – k7a

**Stan dziś:**
- Narzędzie `simulator.backfill` działa kontem `app_reader` (tylko odczyt, K5-D1).
- Na końcu wypisuje polecenia `CALL refresh_continuous_aggregate(…)`, które trzeba ręcznie wykonać kontem administratora.
- Polityki agregatów same odświeżają tylko ostatnie 7 dni (agregaty minutowe) i 30 dni (godzinowe). Luka starsza niż te okna zostaje w agregatach na zawsze, jeśli ktoś zapomni o tych poleceniach.

**Decyzja K7-D1 – kto odświeża:**

| Wariant | Opis | Ocena |
| --- | --- | --- |
| **(a) skrypt `docs/ops/sim-fill-gaps.sh` (propozycja)** | Jedno polecenie: `sh docs/ops/sim-fill-gaps.sh --from … --to … [--devices …]`. Skrypt: 1) uruchamia narzędzie z `--fill-gaps` (jak dziś, konto `app_reader`); 2) przy kodzie 0 wykonuje polecenia odświeżenia z wyniku narzędzia przez `psql` **w kontenerze bazy**, kontem administratora tak jak runbook (`docker compose exec timescaledb …`; hasło zostaje w kontenerze bazy, skrypt nie czyta `.env`); 3) sprawdza po odświeżeniu, że agregaty mają minuty z zakresu. Opcja `--no-refresh` jest dla nocnego wgrywania pod strażnikiem, gdzie odświeżenie idzie po wznowieniu kompresji. Kod ≠ 0, gdy narzędzie albo odświeżenie się nie uda. | Bez nowych uprawnień, bez przebudowy obrazu i bez restartu. Narzędzie wypisuje polecenia w stałej postaci (jeden `CALL` na linię), a test pilnuje, że skrypt je wykonuje. |
| (b) odświeżanie w samym narzędziu | Narzędzie łączy się drugim kontem, które może odświeżać. Według dokumentacji TimescaleDB odświeżenie wymaga właściciela agregatu, więc w praktyce byłby to administrator, a jego hasło trafiłoby do `simulator-tools`. | Odrzucam: łamie zasadę najmniejszych uprawnień (K5-D1), a obraz trzeba przebudować. |

Runbook `jumo-ipc-setup.md`: procedury „uzupełnienie luk” i „wymiana łożyska” idą przez skrypt. Kroki 5 i 7 nocnego wgrywania zostają, ale ze skryptem.

**Test (`tests/ops/fill-gaps-test.sh`, projekt `aip-test`, jeden przebieg naraz):**
- usunięcie minut pompy i licznika **sprzed 10 dni** (poza oknem polityk);
- `sim-fill-gaps.sh` → kod 0;
- `pump_1m` i `energy_1m` mają te minuty z wartościami zgodnymi z `measurements`;
- przypadek błędu: odświeżenie z błędem (np. agregat o złej nazwie w wariancie testowym) → kod ≠ 0 i czytelny komunikat;
- `--no-refresh` niczego nie odświeża.

## 3. Porządki i pamięć – k7a

- **Obrazy `pre-e5k5` (K5R-U3):** dziś `aip-analytics:pre-e5k5` (136 MB) i `aip-simulator:pre-e5k5` (137 MB). Żaden kontener ich nie używa (`aip-analytics` i `aip-simulator` chodzą na `:local`).
  - Najpierw `docker ps -a --filter ancestor=…` (pusty wynik), potem `docker rmi aip-analytics:pre-e5k5 aip-simulator:pre-e5k5`.
  - Droga powrotu od teraz: commit sprzed zmiany i `docker compose build`, jak w etapach 2–4.
  - Wpis w raporcie: `docker images` przed i po, odzyskane miejsce.
- **Pamięć (decyzja z review k6c):** skrypt `docs/ops/mem-anon.sh` (bez `sudo`). Dla każdego kontenera `aip-*` z cgroup podaje: `anon` / `memory.max` (%), `oom_kill`, informacyjnie `memory.peak`. Kryterium: `anon` ≤ 80 % i `oom_kill` = 0. Wynik dla wszystkich kontenerów trafia do `etap-5.md` (zasada twarda 2).
- **K6c-U1:** nie czytam plików przez kontener Grafany. Źródła Grafany (gdyby były potrzebne) tylko z hosta albo z obrazu w osobnym kontenerze.

## 4. Alarm krytyczny – zrzut (kryterium pkt 2, druga połowa) – k7b

**Oczekiwane:**
- Model daje pierwsze przekroczenie 4,5 mm/s w pracy w sob. 12.12 albo pon. 14.12; prognoza z 1.12 to 14.12 (13.12–15.12).
- Alarm krytyczny wymaga mediany 15 min pracy ≥ 4,5 mm/s (D6).
- Zdarzenie drgań otwarte 20.10 (Ostrzeżenie) **eskaluje** do Alarmu krytycznego.
- Zdarzenie trendu zamyka się z powodem `threshold_exceeded`.
- Kafelek dni pokazuje „próg 4,5 mm/s przekroczony” (K6-U1).

**Jak się dowiemy:** kafelek „Alarm krytyczny” na „Alarmach” = 1, czerwony. Grzegorz daje znać, a ja nie sprawdzam stanu cyklicznie. Gdy Alarm krytyczny nie pojawi się do 15.12 włącznie (koniec przedziału prognozy), raport k7b to opisze i podam przyczynę z danych (mediany dobowe z `trend_daily`). To też wynik kryterium pkt 1: czy prognoza trafiła w przedział.

**Sprawdzenie na produkcji (k7b):**
- `events`: rodzaj, przejścia, chwila eskalacji vs pierwsza mediana 15 min ≥ 4,5 z `pump_1m`;
- zamknięcie zdarzenia trendu;
- `prod_panels.py` 0 błędów;
- `mem-anon.sh`.

**Liczby kryterium pkt 1 do `etap-5.md`:**
- wyprzedzenie, czyli Alarm z trendu (29.11) → Alarm krytyczny, w dobach;
- czy faktyczna data mieści się w przedziale prognozy z dnia Alarmu (29.11: 15,3 dnia, 13,8–16,8 → 14.12) i z 1.12.

**Zrzuty Grzegorza (Ctrl+F5, zakres względny z listy, nie zoom):**

| Plik | Ustawienia | Co ma być widać |
| --- | --- | --- |
| `12-alarmy-alarm-krytyczny.png` | „Alarmy”, 90 dni | kafelek „Alarm krytyczny” 1 (czerwony); w historii przejść drgania: Ostrzeżenie 20.10 → Alarm krytyczny; trend zamknięty „próg przekroczony” |
| `13-pompa-alarm-krytyczny.png` | „Pompa”, 7 dni | „Stan oceny”: „Alarm krytyczny: drgania od … (zdarzenie od 20.10.2026 …)” (S1); kafelek dni „próg przekroczony”; drgania na linii 4,5 albo nad nią |

## 5. D12 – co po przekroczeniu 4,5 mm/s (decyzja K7-D3, Grzegorz)

| | **[a] Zostawić stan krytyczny** | **[b] Wymiana łożyska symulatora (propozycja)** |
| --- | --- | --- |
| Co się dzieje | Alarm krytyczny otwarty bez końca: zamknięcie wymaga < 90 % progu ostrzeżenia (1,62 mm/s) przez 60 min pracy (`events.close_ratio`, D7), a to już nie nastąpi. Ok. 20.12 łożysko przekroczy 70 °C, więc pojawi się Ostrzeżenie z temperatury. Od ok. 3.01.2027 koniec krzywej: drgania stoją na 7,0 mm/s (log raz). | Po zrzutach 12–13 (np. wt. 15.12 ok. 22:30, po II zmianie, poza pracą) nowa `bearing_installed_at`, czyli x = 0, drgania ok. 1,1 mm/s, łożysko 52 °C. Zdarzenia drgań (1,1 < 1,62 mm/s) i temperatury (52 < 63 °C) zamykają się histerezą po 60 min pracy. To **pierwsze zamknięcie na żywych danych** (D7), dziś sprawdzone tylko testami. Historia zdarzeń zostaje (pełny cykl Ostrzeżenie → Alarm → Alarm krytyczny → zamknięcie). Nowy cykl 120 dób: 1,8 mm/s ok. 48 dób po wymianie (ok. początek lutego), 4,5 mm/s ok. 99 dób. |
| Zmiany | brak | `config/devices.yaml`: `bearing_installed_at` i `anomaly.train_from`. Migracja `0NN_data_windows_sim_reset.sql` (szablon z runbooka, granice z bazy). **Kod analytics (mała zmiana):** okno trendu zaczyna się od doby montażu łożyska. Dziś trend tego nie robi: runbook zakłada podział na granicy `sim_reset`, a kod go nie ma. Bez zmiany przez ok. 14 dób pracy dopasowanie mieszałoby stare i nowe łożysko, czyli „brak trendu” z ujemnym nachyleniem; ze zmianą trend wraca po 7 dobach pracy (`min_days`). |
| IF | bez zmian | Walidacja configu wymaga `train_from` ≥ montaż łożyska, więc stare okno nauki (5.09) przestaje być dozwolone i analytics nie wystartuje bez zmiany. **Propozycja:** `train_from` = doba po wymianie, czyli nowa wersja modelu. Przez 30 dób IF jest niedostępny: zdarzenie `data` „model niedostępny”, ścieżka K0-U4 już przetestowana. Potem model uczy się sam na nowym okresie zdrowym (D5: „po wymianie + 30 dób”). Alternatywa (nie proponuję): stary model dalej, co wymagałoby osłabienia walidacji. |
| Restarty | brak | `simulator` i `analytics` (config czytany przy starcie). Luka symulatora ok. 1 min → `sim-fill-gaps.sh`, czyli pierwsze użycie K5R-U1 na produkcji. Liczniki energii nietknięte (K2R-D2), PLC i dane prawdziwe bez zmian. |
| Ryzyka | alarm świecący zawsze przestaje ostrzegać (ten sam argument co K6c-U2); demo etapów 6–7 pokazuje pompę stale w stanie krytycznym | 30 dób bez IF; zmiana w trendzie wymaga testów i reviewera. Przebieg wsteczny **nie** jest potrzebny (K2R-U1 nie dotyczy). |

**Rekomendacja: [b], w k7b, dopiero po zrzutach 12–13.** Demo zostaje aktualne, pokazuje pełny cykl życia zdarzenia na żywych danych i sprawdza procedurę wymiany łożyska, która w produkcie jest zwykłym zdarzeniem utrzymaniowym. Kod i testy [b] powstają w k7a, a wdrożenie po „ok” w k7b. Przy [a] wracamy do decyzji najpóźniej w etapie 7 (prawdziwe czujniki).

**Testy [b] (k7a, `aip-test`):**
- trend: doby sprzed montażu nie wchodzą do okna; po wymianie „brak trendu: mniej niż 7 dób”, potem wynik z nowych dób;
- config: nowa data montażu i `train_from` przechodzą walidację, a stare `train_from` daje czytelny błąd;
- ciąg syntetyczny: Alarm krytyczny, wymiana, 60 min pracy < 90 % progu ostrzeżenia → zamknięcie, powód w `details.close_reason`;
- symulator: drgania ok. 1,1 mm/s od nowej daty.

## 6. `docs/stages/etap-5.md` – checklista (szkic w k7a, wersja ostateczna w k7b)

Struktura jak `etap-4.md`: cel i „gotowe, gdy”, co powstało, konwencje, checklista, wyniki kroków k0–k7, liczby, zrzuty, typowe problemy, otwarte kwestie, warunek zamknięcia.

Checklista – polecenia, które Grzegorz wykona sam na IPC (`ssh jumo@jumo-ipc`, katalog `~/ai-predykcja`):

1. `docker compose ps`: 7 kontenerów healthy, bez restartów.
2. `sh docs/ops/mem-anon.sh`: każdy kontener `anon` ≤ 80 % limitu, `oom_kill` = 0.
3. Progi w configu: `grep -n "warn_mm_s\|warn_c\|norm:" config/devices.yaml` → 1,8 / 4,5 mm/s, 70 / 85 °C, ISO 10816-1 kl. I.
4. **Kryterium pkt 1** (przebieg wsteczny): zapytanie SQL (gotowe w checkliście) → Ostrzeżenie z drgań 20.10, Ostrzeżenie z trendu 19.11, Alarm z trendu 29.11, Alarm krytyczny `<data>`; wyprzedzenie `<N>` dób.
5. **Kryterium pkt 2** (na żywo): zrzuty 03 (Alarm przy 3,65 mm/s) i 12–13 (Alarm krytyczny).
6. **Kryterium pkt 3** (testy syntetyczne): jedno polecenie `pytest` na `aip-test` dla analytics. Brak danych i błąd komunikacji nie tworzą anomalii, przy płaskich danych jest brak trendu, działa histereza. Oczekiwane: 0 failed.
7. Zasada 8: test słów zakazanych na pulpitach (polecenie) → passed; na „Pompie” jest „szacowana liczba dni do przekroczenia progu”.
8. Diagnostyka danych osobno od maszyny: „Alarmy” → zamknięte `plc_offline` fioletowe, nie czerwone.
9. Jedno otwarte zdarzenie na urządzenie × rodzaj: zapytanie SQL → 0 duplikatów.
10. Grafana i czat tylko czytają: zapytanie o uprawnienia `app_reader` → tylko SELECT.
11. Model IF: `anomaly_models` – wersja, okno nauki, liczba minut, próg.
12. `sim-fill-gaps.sh` na krótkim zakresie → kod 0, „brakujących minut po 0”, agregaty odświeżone.
13. `docker images | grep pre-e5k5` → pusto.
14. D12: przy [b] – nowa `bearing_installed_at`, okno `sim_reset` w `data_windows`, zdarzenia drgań i temperatury zamknięte, drgania ok. 1,1 mm/s; przy [a] – wpis decyzji.

**Też w k7a:**
- `docs/decisions.md`: D1–D12 etapu 5 i decyzje z kroków (miara pamięci `anon`, K2R-U1, K6-U1…U3, napis „brak odczytu”);
- `docs/plan.md`: stan etapu 5 (w k7b „zakończony” po akceptacji Grzegorza);
- `docs/grafana.md`: S1–S4.

## 7. Pliki

| Plik | Zmiana | Krok |
| --- | --- | --- |
| `grafana/generate.py` + `grafana/dashboards/pompa.json`, `diagnostyka.json`, `przeglad.json` | S1, S2, S4, S3 (tekst braku wartości), D1 opis, opis IF | k7a |
| `tests/grafana/test_grafana_alarms.py`, `test_grafana_generator.py`, nowe przypadki | S1 (przejścia: jedno / dwa, dobowe / minutowe, zgodność z `opened_day`); S2/S4: oś X z danych, 90 dni niezależnie od zakresu pulpitu (zapytanie z zakresem 7 dni bezwzględnym), test z k6b na pole X | k7a |
| `tests/grafana/prod_panels.py` | ostrzeżenie dla 0 wierszy + lista wyjątków z powodem | k7a |
| `docs/ops/sim-fill-gaps.sh` (nowy), `tests/ops/fill-gaps-test.sh` (nowy), `docs/ops/jumo-ipc-setup.md` | K5R-U1 | k7a |
| `services/simulator/src/simulator/backfill.py` | tylko gdy potrzebna stała postać poleceń odświeżenia (bez zmian działania) | k7a |
| `docs/ops/mem-anon.sh` (nowy) | pamięć `anon` / `oom_kill` | k7a |
| przy [b]: `services/analytics/src/analytics/trend.py`, `condition_service.py`, testy analytics, `tests/simulator` | okno trendu od montażu łożyska | k7a (kod), k7b (wdrożenie) |
| przy [b]: `config/devices.yaml`, `db/migrations/0NN_data_windows_sim_reset.sql` | wymiana łożyska | k7b |
| `docs/stages/etap-5.md` (nowy), `docs/decisions.md`, `docs/plan.md`, `docs/grafana.md`, `docs/data-model.md` (przy [b]) | dokumentacja | k7a szkic, k7b ostatecznie |

Bez zmian: architektura, `docs/modbus-map.md`, PLC (tylko odczyt), kontenery JUMO smartWARE, limity pamięci.

## 8. Jak sprawdzę, że działa

- `tests/grafana` w całości (`AIP_SLOW_PANELS=1`), `tests/ops/fill-gaps-test.sh`, przy [b] testy analytics i symulatora – wszystko na `aip-test`, jeden przebieg naraz.
- Reviewer: w k7a po kodzie, w k7b przed checklistą.
- Produkcja po k7a: `git pull --ff-only`, Grafana bez restartu; `prod_panels.py` 0 błędów (ostrzeżenia z wyjaśnieniem); odczyt S1 przez API (dziś: „Alarm: trend drgań do progu od doby 29.11.2026 (zdarzenie od doby 19.11.2026)”); `mem-anon.sh`.
- **Zrzuty po k7a** (Ctrl+F5):

| Plik | Ustawienia | Co ma być widać |
| --- | --- | --- |
| `09-pompa-stan-oceny-od-doby.png` | „Pompa”, 7 dni | „Stan oceny” z datą poziomu i datą zdarzenia (S1) |
| `10-pompa-trend-90d-zakres-bezwzgledny.png` | „Pompa”, **zaznaczony myszą fragment** (zakres bezwzględny, jak zrzut 04) | „Trend drgań z minut pracy” i „Szacowana liczba dni – historia” nadal na osi 90 dni (S2, S4) |
| `11-diagnostyka-wiersze-7d.png` | „Stan i diagnostyka”, 7 dni | „Wiersze na minutę” z tekstem „Panel tylko dla zakresów do 24 h…” (S3) |

## 9. Ryzyka i założenia

- **Panel trend ze słupkami (S2):** niesprawdzone w Grafanie 13. Mam wariant zapasowy (sekcja 1) i zdecyduję po teście API i zrzucie.
- **Termin Alarmu krytycznego** wynika z modelu i prognozy, nie jest pewny (wahanie ± 3 %, okres 6 h, mediana 15 min). Gdy go nie będzie do 15.12, k7b to opisze, a etap czeka.
- **Doba przejścia trendu (S1):** zakładam, że `at` przejścia to chwila obliczenia dobowego (koniec doby). Sprawdzę na produkcji, a test pilnuje zgodności z `opened_day`.
- **[b]:** zakładam, że analytics po zmianie `train_from` przechodzi ścieżką „okno nauki niepełne → IF wyłączony” (K0-U4) i po 30 dobach uczy model sam. Sprawdzę testem przed wdrożeniem; jeśli nie, opiszę i zapytam.
- Odświeżenie agregatu dla zakresu sprzed 10 dni w skompresowanych chunkach: czas na produkcji nieznany. W teście zmierzę go dla doby i podam w raporcie.

## 10. Poza zakresem

- **K6c-U2** (próg „Epizodów błędu licznika” wg udziału doby 1 %) – etap 7, diagnoza RS485.
- Tryb przyspieszony `sim_pump_demo` (D12, „do pokazów niezależnie”) – nie istnieje w kodzie; ewentualnie etap 6/7.
- Potwierdzanie zdarzeń (`ack`, D7) – etap 6/7.
- Word v5 – dokument projektu, pisze architekt (notka k6c w dzienniku zmian).
- K5R-U2 (Tailscale w sesji Claude Code) – obserwacja, bez zmian.

## 11. Decyzje do review

1. **K7-D4:** podział na k7a (teraz) i k7b (po Alarmie krytycznym) – propozycja: tak.
2. **K7-D1:** odświeżanie agregatów przez skrypt `sim-fill-gaps.sh` (wariant a) – propozycja: tak.
3. **S2/S4:** panele trend z osią X z danych (zawsze 90 dni) zamiast `timeFrom` – propozycja: tak; zapasowo zmiana tytułu.
4. **K7-D3 (D12):** [a] zostawić stan krytyczny / **[b] wymiana łożyska ok. 15.12 po zrzutach** (propozycja); przy [b] IF niedostępny 30 dób i trend od doby montażu.
5. **S3:** ostrzeżenie o pustych panelach w `prod_panels.py` jako ostrzeżenie, nie błąd – propozycja: tak.

Czekam na review i „ok”. Nie zaczynam k7a.
