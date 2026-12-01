# E4-k5 – raport: Grafana „Koszty i stany” (D15)

Data: 2026-12-01 (wdrożenie 08:31 czasu lokalnego). Plan `e4-k5-plan.md`, review `e4-k5-review.md` (K5-U1…U4). Produkcja:
`3fe16c5` → **`9ec18e9`**. Restart tylko `aip-grafana`. Czasy lokalne, chyba że „UTC”.

## 0. Najpierw: strata pakowaczki 1.12 i E2-PLC1 30.11

**Pakowaczka, 1.12 (do 08:28, pierwsza zmiana z postojami):**

| Źródło | Postoje | Minuty | kWh | zł |
| --- | --- | --- | --- | --- |
| `energy_state_1m` (ciągi `idle_waste`) | 1: 08:04–08:25 | 21 | 0,315 | 0,388 |
| `energy_daily` (doba w toku) | – | `idle_waste_min` 21 | 0,315 | 0,388 |
| model symulatora (plan doby z ziarna) | 6: 08:03:42–08:25:19, 08:45, 11:21, 16:18, 18:15, 20:57 | 103,8 łącznie | – | – |

- Pierwszy postój z modelu (21,6 min) analityka liczy od pierwszej pełnej minuty biegu jałowego: 08:04–08:24, czyli 21 minut.
- Minuta 08:03 jest mieszana: średnia moc wypada powyżej progu idle, więc liczy się jako praca.
- Cena 1,232 zł/kWh to suma składników w szczycie (0,6935 + 0,2758 + 0,0332 + 0,0073 + 0,0030 + 0,2194).
- Energia: 0,9 kW × 21 min = 0,315 kWh – zgodne.
- Pozostałe 5 postojów jest jeszcze przed nami. Pełną dobę (oczekiwane 6 postojów, ok. 100 min) podam w raporcie k6. Na pulpicie widać je od teraz.

**E2-PLC1, 30.11 (Finder):**
- `meter_error_s` = 492 s z 86 400 s, czyli **0,569 %** – poniżej progu 1 %;
- pokrycie doby 0,994, luki 2 s;
- 29.11: 0,417 %.

## 1. Dashboard `aip-koszty` „Koszty i stany”

Dashboard generuje `grafana/generate.py` (sekcja 8, `koszty.json`); każdy pulpit ma link do nowego.

Nagłówek wyjaśnia, co pokazują liczby: **„Koszt zmienny energii netto”** (stawki zmienne, bez opłat stałych i VAT, doby lokalne) oraz znacznik SYMULACJA. Zmienna **Liczniki** pozwala wybrać kilka liczników, domyślnie wszystkie.

| Wiersz | Panele |
| --- | --- |
| Koszt | Kafelki dziś / wczoraj / 7 dób / ten miesiąc (zł i kWh) z `energy_daily` po `local_day` (K5-U2); w opisie **„flota (real + symulacja)”** (K5-U3) |
| Status | **Status cennika** (reguła D16 jak w usłudze, K5-U4) i **Kalendarz dni wolnych** (K0-U5); kolor według komunikatu |
| Rozbicie | Koszt wg urządzeń, stref, zmian (z przerwami) i składników ceny; koszt na dobę za 31 dób, słupki na licznik |
| Stany | Oś stanów: wyłączona / bieg jałowy / praca / **bieg jałowy – strata** / **brak danych (szary)**; adnotacje `data_windows` (K0-U7) |
| Bieg jałowy | Strata (h, kWh, zł), lista postojów (od–do), strata na dobę |
| Poza pracą | Czuwanie i „zostawione po zmianie” (urządzenia `shifts`), moc bazowa; **moc bazowa floty** (mediana sumy w `off_hours`, K0-U6) |
| Jakość danych | Udział błędów licznika prawdziwego na dobę z **czerwoną linią 1 %** (E2-PLC1); pokrycie, koszt zmierzony i z uzupełnieniem, stawki tymczasowe |
| Cennik | Stawki obowiązujące dziś ze źródłem |

**Decyzje i odstępstwa od planu (do akceptacji):**

1. **Status cennika: ta sama reguła co ostrzeżenie usługi** (`koniec < dziś + 30`).
   - Stawki dystrybucji i opłaty jakościowej kończą się 31.12, a 1.12 + 30 dni to 31.12. Ostrzeżenie (żółte: „Stawki 2027 niepotwierdzone (Dystrybucja – składnik zmienny, Opłata jakościowa) – uzupełnić po decyzji URE; obecne do 31.12.2026”) zapala się więc **od 2.12**, a nie od 1.12 – tak samo jak WARNING w logu analityki.
   - Dziś panel jest zielony: „Stawki wpisane do 31.12.2026”.
   - Treść z 2.12 sprawdza test. Zrzut z ostrzeżeniem da się zrobić od jutra.
   - Gdyby ostrzeżenie miało świecić już dziś, trzeba zmienić regułę na `≤` w obu miejscach (usługa i panel) – do decyzji.
2. **Oś stanów: zakres do 7 dni**, jak pozostałe osie stanów. Na 31 dobach zapytanie zbliżało się do 1 s, a dla dłuższych okresów są panele dobowe.
3. **Panele zakresu używają przedziału [od, do)**, a nie `$__timeFilter`. `$__timeFilter` to `BETWEEN`, więc minuta na końcu zakresu liczyłaby się w dwóch stykających się zakresach. Wykrył to test zakresu z dobą 25 h.
4. **Składniki ceny (K5-U1):**
   - doby lokalne w całości w zakresie są liczone z `energy_daily.cost_by_component_zl`, a z minut tylko brzegi zakresu;
   - na produkcji czas spadł z 0,79 s do 0,20 s, a wynik jest ten sam (test sum dla 6 kształtów zakresu);
   - strefy i zmiany zostają na minutach z filtrem na `bucket`.
5. **`within_resolution`** zostaje na „Energia i profil” (panel kontroli z licznikiem wzorcowym) i w `ops/kontrola-dnia.sql`. Bez nowego panelu.

## 2. Testy

- `tests/grafana/test_grafana_costs.py`. Dane: minuty dwóch liczników od 20.10 (z dobą 25 h 25.10 i luką w wynikach), doby zapisane SQL-em usługi (`UPSERT_DAY`), cennik przez `Store.sync_tariffs`. Sprawdzają:
  - zgodność kafelków z dobami lokalnymi, także w chwilach 00:30 lokalnie (data UTC inna) i dla doby 25 h;
  - „wczoraj” = `energy_daily` = minuty;
  - rozbicia: suma = koszt minut dla 6 kształtów zakresu;
  - oś stanów: brak danych na szaro, luka = brak danych, strata o 10:20;
  - kafelek straty bez danych = „Brak danych”, nie 0;
  - moc bazową floty;
  - błędy na dobę;
  - status cennika i dni wolnych dla 8 dat zgodny z `coverage_warnings`;
  - kolory komunikatów;
  - czas każdego panelu < 1 s dla zakresów dziś / 7 d / 31 d.
- Testy generatora: 8 pulpitów i 8 linków; provisioning z `aip-koszty`.
- **Pełny zestaw z `slow`** (przed review): **996 passed, 1 failed, 6 skipped** (42 min). Jedyny błąd: test provisioningu miał na sztywno listę 7 pulpitów – poprawiony.
- Po poprawkach z review cały `tests/grafana`: **159 passed, 0 failed** (23 skipped – panele na historii symulatora, `slow`). Zmiany po pełnym zestawie dotyczą tylko generatora Grafany i jego testów.
- Najwolniejsze zapytanie na danych testowych: 149 ms.

**Reviewer** – bez blokujących. Poprawione:
- **W1:** test dób w chwilach 00:00–02:00 lokalnie;
- **W2:** test sum składników dla 6 kształtów zakresu;
- **W3:** luka albo koniec wyników analityki na osi stanów pokazuje się jako „brak danych”, a nie jako przeciągnięty poprzedni stan;
- **W4:** strata bez danych = NULL;
- **W5:** status cennika składa części – stawki tymczasowe nie zasłaniają już ostrzeżenia o końcu stawek innych składników;
- **drobne:**
  - moc bazowa floty bez minut `no_data` i porównana z liczbą wybranych liczników;
  - opis bez nazwy urządzenia (zasada 3);
  - „poza pracą” nie gubi doby bez mocy bazowej;
  - lista postojów grupowana po urządzeniu;
  - opisy (data dni wolnych z generatora, doba w toku w udziale błędów);
  - asercje kolorów.

**W6 (wydajność na danych produkcyjnych):** zmierzone na produkcji przez API Grafany kontem `app_reader`. Dane od 14.11, czyli 17 dób, 5 liczników, a chunki starsze niż 14 dni są skompresowane.

| Zakres | Najwolniejsze panele |
| --- | --- |
| 31 d | wg zmian 322 ms, wg stref 316 ms, wg urządzeń 308 ms, moc bazowa floty 257 ms |
| 7 d | oś stanów 447 ms |

Liniowo dla pełnych 31 dób z danymi: strefy i zmiany ok. 0,6 s, poniżej 1 s. Pomiar powtórzę w k6, gdy historia będzie dłuższa.

## 3. Wdrożenie i pamięć (K4R-U2)

| Krok | Wynik |
| --- | --- |
| `git pull`, `docker compose config -q` | OK, `9ec18e9` |
| `up -d --no-deps --force-recreate grafana` (07:31:05 UTC) | healthy po 16 s; inne kontenery bez restartu, wszystkie 7 healthy |
| pamięć przed (szczyt od startu kontenera 30.11) | 391 MiB / 512 MiB |
| po starcie | 155 MiB |
| **pierwsze otwarcie** – wszystkie panele `aip-koszty` dla dziś, 7 d, miesiąca i 31 d | **szczyt 165 MiB (32 %)** |

Daleko poniżej 80 %, więc nie proponuję limitu 640 MiB. Wcześniejsze 391 MiB to szczyt po wielu godzinach pracy wszystkich pulpitów. Szczyt odczytam jeszcze raz po Twoich zrzutach z przeglądarki i podam w k6.

## Dla Grzegorza (zrzuty do `docs/images/etap4/03-…`)

Otwórz „Koszty i stany” (link w nagłówku każdego pulpitu) i zrób zrzuty:
1. koszty dziś (zakres domyślny);
2. 7 dni (zakres „Last 7 days”);
3. oś stanów pakowaczki 1.12 z postojami: zmienna Liczniki = Pakowaczka, zakres dziś;
4. panel błędów Findera z linią 1 %;
5. status cennika – **od 2.12**, wtedy pokaże żółte ostrzeżenie D16 (dziś jest zielony; patrz decyzja 1).

## Dalej

k6 – zamknięcie etapu:
- pełna doba postojów 1.12;
- `docs/decisions.md`, `etap-4.md` z linkami do zrzutów 01–02 (k4) i 03-… (k5);
- usunięcie wolnych widoków po sprawdzeniu, że nic ich nie używa.

Czekam na review i „ok”. Do decyzji: reguła ostrzeżenia cennika `<` (zostaje, od 2.12) albo `≤` (od dziś, zmiana także w usłudze).
