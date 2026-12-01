# E5-k3 – raport: silnik oceny stanu (funkcje czyste)

Data: 2026-12-01. Plan `e5-k0-plan.md` (k3), review `e5-k2-report-review.md` (K2R-U2, K2R-U4; „ok” Grzegorza, `anomaly_models` w CLAUDE.md zostaje).

**Bez wdrożenia na produkcję** – produkcja zostaje na `d9b7971`, bez `git pull`; wdrożenie w k5.

## 1. Co powstało

Cztery moduły w `services/analytics/src/analytics/`. Wszystkie bez bazy; usługa (k4) podaje im dane i zapisuje wyniki.

| Moduł | Co liczy |
| --- | --- |
| `condition.py` | minuty do oceny (D3) i mediana krocząca 15 min (odpowiedź 4); poziomy progów (D6) |
| `trend.py` | mediany dobowe; trend log-liniowy z bootstrapem (D4); przedział z minimum P5, domknięciem (K2R-U4) i dolną granicą ≥ 0 (K2R-U2); poziom i „doba czysta” do zamykania (K0-U2) |
| `anomaly.py` | Isolation Forest: nauka deterministyczna, próg, wynik na minutę, wersja modelu (K1R-U4), pokrycie okna nauki (K0-U4) |
| `events.py` | cykl życia zdarzeń: progi drgań i temperatury, trend, IF, `model_unavailable`, diagnostyka danych (PLC, licznik, bieg jałowy) |

**Minuty do oceny (D3, K1R-U2):**
- **start** = przejście z postoju albo z minuty częściowej (start lub stop w środku minuty) do pracy; od startu pomijamy 30 min;
- **luka** (brak wiersza `pump_1m`) i minuta bez próbek obrotów nie są ani startem, ani postojem: krótka luka w pracy **nie odcina** kolejnych 30 min;
- **do decyzji architekta:** luka **dłuższa niż rozgrzewanie** (> 31 min) może ukrywać postój, którego nie widać. Wtedy start liczę od nowa – ostrożnie, kosztem mniej minut oceny. To wychodzi poza dosłowne K1R-U2, a próg jest związany z `warmup_skip_min`, nie osobnym kluczem;
- minuta niepełna (brak którejś wielkości) nie wchodzi do oceny, ale nie przerywa pracy;
- mediana 15 min liczy się tylko z minut do oceny tej samej pracy (nie przez postój ani rozgrzewanie). Progi i IF dostają minutę dopiero przy pełnym oknie 15 minut.

**Zdarzenia:**
- jedno zdarzenie na urządzenie × rodzaj;
- poziom tylko rośnie, przejścia w `details.transitions` (K0-U1);
- `closed_at` = początek ciągu, który zamknął zdarzenie, a chwila potwierdzenia w `details.close_confirmed_at`. Dzięki temu „czas trwania” na pulpicie nie zawiera godziny histerezy.

| Rodzaj | Otwarcie | Zamknięcie |
| --- | --- | --- |
| drgania, temperatura (`machine`) | mediana 15 min ≥ próg ostrzeżenia (od razu krytyczny, gdy ≥ krytyczny) | < 0,9 × próg **ostrzeżenia** przez 60 min oceny; postój ciągu nie przerywa |
| trend (`machine`) | Ostrzeżenie: górna ≤ 30 dni; Alarm: dolna ≤ 14 dni | 2 kolejne doby „czyste” (brak trendu albo dolna > 15,5 **i** górna > 33); natychmiast `threshold_exceeded` przy Alarmie krytycznym z drgań lub `target_reached`; potem bez nowego zdarzenia trendu |
| IF – Informacja (`machine`) | 60 min oceny z rzędu poza progiem, od pierwszej minuty ciągu | 60 min oceny z rzędu w progu |
| `model_unavailable` (`data`) | okno nauki < 90 % oczekiwanych minut (K0-U4) | – (cykl życia w k4) |
| `plc_offline` (`data`) | 5 min bez danych z rzędu; `details.cause` = `link_status` / `no_rows` (K1R-U3); komunikat „brak danych z PLC > 5 min – …” bez twierdzenia, że PLC nie działa | 5 min z danymi (od pierwszej) |
| `meter_errors` (`data`) | błędy > 1 % doby, także w dobie trwającej | pierwsza pełna doba w normie |
| `idle_waste` (`data`, Informacja) | 30 min flagi `idle_waste` z rzędu (minuty bez danych nie przerywają) | pierwsza minuta z danymi bez straty |

**Progi „> 5 min” i „> 30 min” z D10** zaimplementowałem jako „≥ 5 / ≥ 30 minut” z rozdzielczością minuty, zgodnie z testem 1 planu („luka ≥ 5 min”). Do potwierdzenia.

**Trend:**
- ziarno bootstrapu z daty (replay = na żywo);
- bootstrap liczony macierzowo – 2 000 losowań w ułamku sekundy;
- doby z medianą ≤ 0 (błąd czujnika) nie wchodzą do trendu.

**IF:**
- model bez pliku;
- wersja = skrót cech, okna nauki ze strefą czasu, parametrów lasu i progu, bloku `evaluation` (rozgrzewanie, okno mediany) oraz wersji scikit-learn i numpy (K1R-U4, W2 reviewera); `info_after_min` nie wchodzi do wersji;
- **oczekiwane minuty** (K0-U4) = minuty użyte do nauki + minuty okna **bez wiersza** (mogły być pracą). Po retencji `pump_1m` pokrycie spada do 0 i model jest niedostępny.

**Zależności:** `numpy 2.1.3`, `scipy 1.14.1`, `scikit-learn 1.5.2` (wersje z pomiarów wstępnych) w `services/analytics/requirements.txt` i `tests/requirements.txt`. Dockerfile bez zmian – obraz z nimi powstanie w k4.

## 2. Migracja 019 – dopisane (K2R-U2, K2R-U4)

Wybrałem dopisanie do 019 zamiast 020, bo 019 nie jest na produkcji, a `aip-test` odtwarza bazę przy każdym przebiegu:
- CHECK **`trend_daily_lower`**: `days_lower >= 0 AND days_to_target >= 0`;
- kolumna **`interval_clamped`**: przedział domknięty do wyniku, żeby wykres nie udawał bootstrapu.

Testy schematu mają 2 nowe naruszenia i wiersz z dolną granicą 0 i flagą. `docs/data-model.md` uzupełniony.

## 3. Testy

**Nowe testy syntetyczne** (`tests/analytics/test_condition_engine.py`, `test_condition_trend.py`): 53 przypadki, bez bazy, ok. 3 s. Pokrycie listy 1–10 z planu k0:

| Nr | Co sprawdzam |
| --- | --- |
| 1 | luka: brak wyniku IF i brak zdarzenia maszyny; brak danych PLC 5 min → `data/plc_offline` z przyczyną |
| 2 | minuta niepełna nie wchodzi do oceny; błędy licznika > 1 % → `data/meter_errors` |
| 3 | postój i rozgrzewanie nie wchodzą do oceny; stygnięcie po zmianie nie otwiera zdarzenia temperatury |
| 4 | płaskie dane → `slope`; 6 dób → `too_few_days`; szum → `weak_fit`; za każdym razem bez liczby dni |
| 5 | krzywa wykładnicza z szumem 1 %, 4 ziarna: patrz niżej |
| 6 | pojedyncze minuty nad progiem nie otwierają Ostrzeżenia; mediana – otwiera |
| 7 | histereza 59 / 60 min; wartość między 1,62 a 1,8 trzyma zdarzenie; ponowne przekroczenie → nowe zdarzenie |
| 8 | dwa przebiegi dla tych samych minut – jedno zdarzenie z aktualizacją najgorszej wartości; po restarcie `Track.restore` liczniki się nie podwajają |
| 9 | IF: dane z rozkładu nauki ≤ 2 % poza progiem (nauka: 0,5 % z definicji); przesunięcie cech → Informacja po 60 min; determinizm; wersja modelu |
| 10 | komunikaty wszystkich rodzajów zdarzeń bez „awari”, „przewidywan”, „prognoz”; obecne „szacowana liczba dni (kalendarzowych) do przekroczenia progu” i „odchylenie od stanu zdrowego” |

**Test 5 w szczegółach:**
- prawdziwa liczba dni mieści się w przedziale w ≥ 90 % dób (95–100 %);
- Ostrzeżenie pojawia się przed Alarmem, a Alarm co najmniej 10 dni przed przekroczeniem;
- prognoza z dnia Alarmu jest najwyżej 2 doby od prawdy;
- **uczciwie:** przy ziarnie 0 przedział z dnia Alarmu (13,2–16,2) minął prawdę (13,15) o 0,08 doby. Bootstrap reszt mierzy rozrzut dopasowania, a nie niepewność modelu zużycia (por. P5). Dlatego test wymaga pokrycia ≥ 90 %, a nie 100 %.

**Przebiegi na `aip-test`:**
- przed poprawkami reviewera: `tests/analytics`, `tests/db`, `tests/config` – **441 passed, 3 skipped, 0 failed** (12 min 28 s); pominięte to `test_energy_perf`, pomiary uruchamiane przez `tests/run-perf.sh`;
- po poprawkach: `tests/analytics`, `test_condition_schema`, `test_migrations` – **272 passed, 0 failed** (4 min 4 s).

**Sprawdzenie na prawdziwych minutach pompy** (CSV z pomiarów wstępnych, 4.09–1.12; kontener testowy bez sieci, tylko odczyt):

| Wielkość | Silnik k3 | Pomiary wstępne |
| --- | --- | --- |
| minuty do oceny / z pełną medianą 15 min | 62 994 / 61 944 | 62 994 |
| Ostrzeżenie z drgań (mediana 15 min ≥ 1,8) | **20.10 10:02** | 20.10 10:02 |
| Ostrzeżenie z trendu (górna ≤ 30) | **19.11** – 27,2 dnia (24,5–29,9) | 18.11 (bez minimum P5) |
| Alarm z trendu (dolna ≤ 14) | **29.11** – 15,3 dnia (13,8–16,8) → 14.12 | 30.11 (bez minimum P5) |
| prognoza z 1.12 | **13,1 dnia (od 11,8 do 14,4) → 14.12** | 13,1 (12,9–13,3) |
| IF, poza progiem: nauka / 5.10–31.10 / 1.11–28.11 / od 28.11 | 0,50 / 2,77 / **53,5** / **88,8 %** | 0,50 / 2,79 / 10,0 / 6,6 % (cechy minutowe) |
| pierwsza Informacja z IF | 23.11 11:08 (otwarta do dziś) | – |

**Wnioski z tabeli:**
- Minimum przedziału P5 przyspiesza Alarm o dobę (dolna granica jest niższa). Wyprzedzenie przed przekroczeniem (model: 12–14.12) wynosi ok. 14–15 dni.
- Cechy z mediany 15 min usunęły efekt zmiany próbkowania: odsetek minut poza progiem rośnie z zużyciem, zamiast spadać po 28.11.
- Zdarzenie trendu otwiera się na koniec doby (00:00 następnej). Taki był wybór: trend liczony po zakończeniu doby.
- Czas: ocena 126 tys. minut 2,0 s; nauka z importem scikit-learn 2,3 s. Pomiar pamięci – w k4.

## 4. Reviewer

**Werdykt: OK z uwagami, bez blokujących.**

| Uwaga | Rozstrzygnięcie |
| --- | --- |
| **W1** `Infinity` w `events.details` – jsonb odrzuci | poprawione: górna granica otwarta jako `null` z `upper_open: true`; komunikat „co najmniej N, przedział otwarty z góry”; test `json.dumps(allow_nan=False)` |
| **W2** wersja IF bez okna mediany, rozgrzewania i strefy czasu | poprawione (sekcja 1); test na każdy parametr; `info_after_min` poza wersją |
| **W3** długi ciąg minut bez obrotów omijał rozgrzewanie | poprawione: taka minuta liczy się jak luka; test |
| **W4** mediana krocząca nie przechodzi między wywołaniami | **kontrakt dla k4** (opisany w `condition.py`): usługa podaje minuty od początku bieżącej pracy (co najmniej rozgrzewanie + okno przed pierwszą nową minutą), powtórki odfiltrowuje `Track.last`. Przebieg wsteczny „po dobie” (K0-U5) – z zapasem tak samo, żeby replay = na żywo |
| **W5** odtworzenie stanu po restarcie podwoiłoby liczniki | poprawione: `details.last` w otwartym zdarzeniu, `Track.restore(ev)`; test. Licznik ciągu **przed** otwarciem (np. 40 z 60 min poza progiem IF) po restarcie liczy się od nowa – k4 poda zapas minut (jak W4) |
| D1 luka > rozgrzewanie = nowy start | zgłoszone wyżej do decyzji |
| D2 mediana 0 → `log(0)` | poprawione: doby z medianą ≤ 0 pomijane |
| D3, D4 zamknięcie trendu następną dobą; obliczenie trendu w trakcie doby blokuje wynik końcowy | do k4: trend tylko dla dób zakończonych, przebieg wsteczny dzień po dniu |
| D5 „>” vs „≥” w D10 | opisane wyżej, do potwierdzenia |
| D6 dwie definicje minut w pokryciu nauki | ujednolicę w k4 przy odczycie okna nauki z bazy (wspólna funkcja liczenia minut do nauki) |
| D7 `model_unavailable` bez cyklu życia | k4 (jedno otwarte, zamknięcie po udanej nauce) |
| D8 „do ∞” w komunikacie | poprawione (W1) |
| D9 `data-model.md` | uzupełnione |
| D10 luki w testach | dopisane: zamknięcie trendu przez histerezę, `target_reached`, odtworzenie stanu, język wszystkich komunikatów; próg IF w teście ≤ 2 % (nowa próbka, nie dane nauki) |
| D11 testy schematu na `aip-test` | uruchomione (sekcja 3) |
| D12 scipy | komentarz w `requirements.txt` |

## 5. Do k4

- Persystencja i odtwarzanie stanu: `Track.restore` z otwartych zdarzeń. Dla ciągów przed otwarciem – zapas minut (W4, W5).
- K2R-U1: replay odmawia przy wierszach `live` (flaga `--overwrite-live`), zawsze odmawia przy `acknowledged_at`; przejęcie zdarzenia z replay przez pętlę.
- K2R-U3: odświeżanie `pump_1m` z ponawianiem albo zdanie w raporcie.
- Cykl życia `model_unavailable`; trend tylko dla dób zakończonych; Dockerfile, limit 256 MiB, pomiar pamięci; pełny zestaw testów.

## 6. Status

Po poprawkach na `aip-test` (`tests/analytics`, `test_condition_schema`, `test_migrations`): **272 passed, 0 failed** (4 min 4 s). Pełny zestaw – w k4 (K2R decyzja).

Czekam na review i „ok”. Pytania:
1. Luka > rozgrzewanie (31 min) = nowy start – akceptacja?
2. D10: „≥ 5 / ≥ 30 min” zamiast „> 5 / > 30”?
