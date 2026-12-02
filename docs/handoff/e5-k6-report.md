# E5-k6 – raport: Grafana – pulpit „Alarmy” i ocena stanu na „Pompie”

Data: 2026-12-02. Podstawa: `e5-k6-plan.md` (`a012762`), `e5-k6-review.md` (pyt. 1–3, K6-U1…U4).
Kod: `7c61e7e`, wdrożony na produkcję (`git pull`, bez restartu kontenerów). Grafana tylko czyta (`app_reader`), bez Alerting,
bez migracji, bez zmian w usługach i w `docker-compose.yml`.

## 1. Co powstało

**Pulpit „Alarmy” (`aip-alarmy`, domyślnie 90 dni – pyt. 3, odświeżanie 1 min):**
- kafelki otwartych zdarzeń maszyny wg poziomu (Alarm krytyczny – czerwony, Alarm – pomarańczowy, Ostrzeżenie – żółty, Informacja –
  niebieski) i osobny kafelek **diagnostyki danych (fioletowy)**;
- „Otwarte zdarzenia – maszyna” i „– diagnostyka danych”: poziom, urządzenie (z dopiskiem SYMULACJA), rodzaj, od kiedy, czas trwania,
  najgorsza wartość, próg, komunikat, **źródło**: „na żywo” albo „przy wdrożeniu (przebieg wsteczny)” (K6-U3);
- „Historia przejść”: otwarcia, wzrosty poziomu i zamknięcia z powodem – w zakresie `[od, do)`;
- „Zamknięte w zakresie” (czas trwania, najwyższy poziom, powód zamknięcia);
- panel „Jak czytać”: poziomy D6 z progami z configu, dane ≠ maszyna, przebieg wsteczny, zasada 8.

**„Pompa” – ocena stanu (D11):**
- **linie progów** (przerywane) z `config/devices.yaml`, blok `condition`: drgania 1,8 / 4,5 mm/s na „Drgania – minuty pracy”
  i „Trend drgań z minut pracy”, temperatura 70 / 85 °C;
- kafelek **„Stan oceny”**: najwyższy poziom otwartego zdarzenia (dziś: „Alarm: Trend drgań do progu (od doby 19.11.2026);
  otwartych zdarzeń: 3”);
- kafelek **„Szacowana liczba dni do przekroczenia progu 4,5 mm/s”** (dziś: „Alarm (poziom doby): 12,9 dni (od 11,6 do 14,1) – ok.
  14.12 (13.12–15.12); przedział poszerzony do minimum; stan na 01.12.2026”). Po przekroczeniu progu (`target_reached`) – „Próg
  4,5 mm/s przekroczony … zob. Alarm krytyczny z drgań na pulpicie „Alarmy”” (**K6-U1**, w danych testowych);
- **„Trend drgań do progu – prognoza z ostatniej doby”** (panel typu „trend”, oś z datami także w przyszłości, najwyżej 60 dni):
  mediany dób pracy z okna dopasowania, dopasowanie przedłużone do progu, **pas 80 % jako dwie krzywe dochodzące do progu w dniu
  dolnej i górnej granicy** i gruby odcinek na linii 4,5 mm/s = przedział daty (pyt. 2 – znacznik dni granic bez kursora); przy
  otwartej górnej granicy tylko dolna krzywa; podpis „z przedziału szacowanej liczby dni, nie z rozrzutu pomiarów”;
- **„Szacowana liczba dni – historia”**: liczba dni i pas dla każdej doby, linie 14 (Alarm, pomarańczowa) i 30 dni (Ostrzeżenie,
  żółta) – widać przecięcia 19.11 i 29.11;
- **„Odchylenie od stanu zdrowego (Isolation Forest)”**: **próg modelu − wynik** (0 = próg, > 0 = poza progiem – pyt. 1) i słupki
  dobowego odsetka minut poza progiem; opis: IF potwierdza dryf, nie wyprzedza progów i nie ekstrapoluje zmiany jednej cechy (K3R-U3).

**Umowa dat (zmiana po reviewerze, pkt 4):** liczba dni liczona od **środka doby obliczenia** (12:00) – mediana doby opisuje całą dobę.
Daty zgadzają się z raportami k3/k5: 1.12 + 12,9 dnia → **14.12**; 29.11 + 15,3 → 14.12. Przy północy wychodziło 13.12.

Pliki: `grafana/generate.py`, `grafana/dashboards/alarmy.json` (nowy), 8 pozostałych JSON (link „Alarmy”; „Pompa” – nowe panele),
`tests/grafana/test_grafana_alarms.py` (nowy), poprawki w `test_grafana_generator/provisioning/panels/sim_panels.py`,
`tests/grafana/prod_panels.py` (`$pump` z configu – wcześniej zapytania „Pompy” szły z dosłownym `$pump` i zwracały 0 wierszy bez błędu),
`tests/run-tests.sh` (log bazy testowej przed sprzątaniem – sekcja 4), `docs/grafana.md`.

## 2. Uwagi review planu

| Uwaga | Wykonanie |
| --- | --- |
| Pyt. 1 – IF jako próg − wynik | tak; w tabelach „0,073 (odchylenie)”, próg „0 (próg modelu)” |
| Pyt. 2 – pas z dwóch krzywych + znacznik dni | tak; odcinek przedziału daty na linii progu; przy `upper_open` tylko dolna krzywa, kafelek: „co najmniej X, przedział otwarty z góry” |
| Pyt. 3 – „Alarmy” 90 dni | tak; historia od 20.10 na jednym ekranie |
| K6-U1 | kafelek dla `target_reached` – tekst o przekroczeniu, czerwony, odnośnik do Alarmu krytycznego; test |
| K6-U2 | test tekstów widocznych (tytuły, opisy, treść paneli tekstowych, mapowania, linki, napisy i nazwy kolumn z SQL) na wszystkich 9 pulpitach; wyjątki z komentarzem: „awaria PLC”, „(awarie, zaniki)”, „nie wyglądał na awarię” (etap 2 – łącze i zasilanie, nie maszyna) |
| K6-U3 | `data` z dopiskiem „(dane)”, kolor fioletowy (pierwsza reguła mapowania), nigdy czerwony; źródło w każdej tabeli i w historii |
| K6-U4 | sekcje 4–6 |

## 3. Reviewer

Pierwszy przebieg agenta przerwał restart sesji; drugi – pełny raport. **Blokujące:** powtórzyć pełne testy po poprawkach – zrobione
(sekcja 4). **Ważne – poprawione:**
1. błędy licznika (`unit = 'share'`, ułamek doby) pokazywały „0,014 share” → teraz „1,4 %” (próg „1 %”); brak jednostki – bez spacji;
2. powód zamknięcia `below_hysteresis` dla trendu miał opis progu („90 % przez 60 min”) → osobny tekst dla trendu (granice dni powyżej
   15,5 / 33 przez 2 doby);
3. daty w kafelku o dzień za wcześnie (x = 0 o północy) → środek doby (wyżej);
4. etykieta kafelka dni mogła przeczyć „Stanowi oceny” (histereza zdarzenia) → „Alarm (poziom doby): …”, „Poniżej progów (poziom doby)”;
5. próg trendu w tabeli „14 dni” przy wyniku 15,3 wyglądał na niespełniony → „dolna granica ≤ 14 dni” / „górna granica ≤ 30 dni”;
6. parametry configu wpisane w teksty (14 dób, 30 dób, 60 min, 15 min, 90 %, 14 / 30) → wszystkie z bloku `condition` (zasada 3).

**Drobne – poprawione:** kolory linii 14 / 30 (pomarańczowa / żółta), oś prognozy najwyżej 60 dni, mediany tylko z dób dopasowania
(`eval_minutes ≥ 60`, mediana > 0), otwarcie `model_unavailable` (puste `transitions`) w historii, sformułowanie przy otwartej
górnej granicy. **Przyjęte bez zmian:**
- progi z **pierwszej** pompy z blokiem `condition` (pulpit statyczny; dziś jedna pompa) – opisane w kodzie; przy kilku pompach
  o różnych progach (etap 7) – progi z `events.threshold` albo pulpit na pompę;
- czas 90 dni zmierzony na produkcyjnym wolumenie (pkt 8 reviewera) – sekcja 5;
- ryzyka wyświetlania (panel „trend” z osią liczbową i jednostką `time: DD.MM`, `fillBelowTo`, kolejność reguł regex) – do
  potwierdzenia na zrzutach; test sprawdza, że wtyczka „trend” jest w Grafanie 13.0.2.

## 4. Testy (`aip-test`)

- **Pełny `tests/grafana` z `AIP_SLOW_PANELS=1`: 206 passed, 0 failed** (14 min 22 s), w tym `test_grafana_alarms.py` – 18 testów
  (generator: źródła, słowniki z CHECK migracji 019 i z kodu usługi, kolory, słowa zakazane, progi z configu przez podmianę configu,
  opisy; panele przez API: kafelki, tabele, historia, zamknięte, „Stan oceny”, kafelek dni w 5 wariantach, krzywe prognozy dochodzą
  do progu w dniu granic ± 1 h, pas bez nieskończoności, odsetek IF = ręczne przeliczenie, czasy 1 / 7 / 30 / 90 dni < 1 s).
- Wcześniejsze przebiegi: 66/5 (oczekiwania testów), 204/2 (regex `LATERAL`, wyjątek „awarię”), **204 passed, 1 failed, 2 errors** –
  regex aliasu `e.` w teście i **restart bazy testowej w trakcie migracji 019** („server closed the connection unexpectedly”, potem
  „recovery mode”) – **drugi raz** po 1.12 (K6R-U2). Logu bazy nie było (sprzątanie). Od teraz `tests/run-tests.sh` zapisuje log
  bazy testowej do `~/aip-test-db-last.log` przed sprzątaniem; kolejny przebieg – bez restartu. Produkcja bez restartu bazy (4 dni).

## 5. Produkcja

- **Wdrożenie 14:11:** `git pull --ff-only` → `7c61e7e`; Grafana wczytała pulpity sama (provisioning co 30 s), bez błędów w logu;
  7 kontenerów healthy, Grafana bez restartu (`StartedAt` 1.12 09:49, `RestartCount` 0).
- **`prod_panels.py`** (wszystkie pulpity, zakresy 15 min / 6 h / 24 h / 7 d): **480 zapytań, 0 błędów**. Nowe panele 7 d:
  „Otwarte – maszyna” 3 wiersze, „Historia przejść” 1 (Alarm 29.11 w 7 dniach), prognoza 75 punktów, historia dni 88 dób, IF 512
  punktów; czasy przez API 134–198 ms (z narzutem `docker exec`).
- **Czasy dla 90 dni (K6-U4, produkcyjny wolumen, `psql` tylko do odczytu):** „Alarmy” 0,4–10,6 ms; „Stan oceny” 2,7 ms; kafelek dni
  5,0 ms; prognoza 6,7 ms; historia dni 1,2 ms; **IF: wynik 74,9 ms, odsetek dobowy 126,7 ms** (63 tys. minut, część chunków
  skompresowana). `prod_panels.py` odmawia zakresów > 7 d na produkcji (k8) – zostawiłem.
- **Wyświetlane wartości = baza:** 3 otwarte zdarzenia (drgania – Ostrzeżenie od 20.10 10:02, trend – Alarm od doby 19.11, IF –
  Informacja od 23.11 11:08, wszystkie „przy wdrożeniu”), 2 zamknięte `plc_offline` z 24.11 („dane wróciły”), kafelek dni = ostatnia
  doba `trend_daily` (1.12: 12,9 / 11,6 / 14,1).
- **Pamięć Grafany:** `memory.peak` **387,7 MiB z 512 MiB (75,7 %)** – szczyt od startu 1.12 09:49 (zrzuty etapu 4 i praca
  w przeglądarce), przed zrzutami k6; bieżąco 172 MiB po `prod_panels.py`. Kryterium ≤ 80 % = 409,6 MiB – zapas 22 MiB. **Odczyt po
  Twoich zrzutach (K6-U4)** – w następnym kroku; jeśli przekroczy 80 %, propozycja: limit 640 MiB (suma limitów +128 MiB) albo
  restart Grafany przed sesją zrzutów.

## 6. Zrzuty do zrobienia (Grzegorz, `docs/images/etap5/`, przed zrzutem Ctrl+F5)

| Plik | Pulpit i ustawienia | Co ma być widoczne |
| --- | --- | --- |
| `01-alarmy-90d-otwarte.png` | „Alarmy”, zakres domyślny (90 dni) | kafelki (Alarm 1, Ostrzeżenie 1, Informacja 1, dane 0), „Otwarte – maszyna” (3 wiersze, kolory poziomów, źródło „przy wdrożeniu (przebieg wsteczny)”), „Otwarte – diagnostyka danych” (pusta) |
| `02-alarmy-90d-historia.png` | „Alarmy”, 90 dni, przewinięte w dół | „Historia przejść” (drgania 20.10 → trend Ostrzeżenie 19.11 → IF 23.11 → zamknięcia PLC 24.11 fioletowe → trend Alarm 29.11), „Zamknięte w zakresie” (2 × PLC offline), „Jak czytać” |
| `03-pompa-7d-kryterium.png` | „Pompa”, Pompa P-101, ostatnie 7 dni | **kryterium, pkt 2:** kafelek „Stan oceny” (Alarm), kafelek „Szacowana liczba dni…” (12,9 dni → ok. 14.12), „Drgania – minuty pracy” z liniami 1,8 i 4,5 mm/s – drgania ok. 3,6 mm/s, **poniżej 4,5** |
| `04-pompa-trend-do-progu.png` | „Pompa”, dowolny zakres, przewinięte do paneli trendu | „Trend drgań do progu” (punkty median, linia do 4,5 mm/s, pomarańczowy pas, czerwony odcinek 13.12–15.12; daty na osi X) i „Szacowana liczba dni – historia” (pas, linie 14 i 30) |
| `05-pompa-90d-odchylenie.png` | „Pompa”, zakres 90 dni | „Odchylenie od stanu zdrowego” (wzrost od listopada, linia 0, słupki odsetka do ok. 96 %) i „Trend drgań z minut pracy” z liniami progów |
| `06-pompa-7d-temperatura.png` (opcjonalnie) | „Pompa”, 7 dni | „Temperatura łożyska” z liniami 70 / 85 °C (dziś ok. 63–65 °C – poniżej) |

Szczególnie proszę sprawdzić na zrzucie 04: czy daty na osi X są czytelne (panel „trend” z osią liczbową) i czy pas jest wypełniony.
Jeśli nie – poprawię w k7 (np. oś w dniach od dziś).

## 7. Dalej

Po zrzutach: odczyt `memory.peak` Grafany, poprawki z Twojego przeglądu zrzutów. k7 – zamknięcie etapu 5 (pełne testy, checklista,
decyzje D1–D12, zrzut Alarmu krytycznego po przekroczeniu ok. 12–14.12, K5R-U1 odświeżanie agregatów w `--fill-gaps`, usunięcie
obrazów `pre-e5k5`). Czekam na review i „ok”.
