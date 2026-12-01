# E4-k6 – raport: zamknięcie etapu 4

Data: 2026-12-01 (wdrożenie 10:48–10:49 czasu lokalnego). Plan `e4-k6-plan.md`, review `e4-k6-review.md` (K6-U1…U4).
Produkcja: `9ec18e9` → **`d9b7971`**. Restart tylko `aip-analytics` i `aip-grafana`; dane real i sim bez przerwy.
Czasy lokalne, chyba że „UTC”.

## 1. Pomiary na początku k6

**Grafana po Twoich zrzutach (8:55–9:10):**
- szczyt pamięci **373 MiB (73 %)**, liczony od restartu kontenera w k5 o 08:31;
- to poniżej progu 80 %, więc limit 512 MiB zostaje;
- po wdrożeniu k6 i sprawdzeniu wszystkich paneli wszystkich pulpitów (315 zapytań): 180 MiB.

**Pakowaczka, 1.12 (do 10:46):**
- w analityce 2 z 6 postojów planu modelu:
  - 08:04–08:25: 21 min, 0,388 zł;
  - 08:45–09:06: 21 min, 0,402 zł;
- razem 42 min, 0,641 kWh, 0,790 zł – `energy_state_1m` = `energy_daily`;
- według modelu oba postoje trwają 21,6 i 20,8 min; analityka liczy minuty, w których przeważa bieg jałowy, i daje po 21 min;
- kolejne postoje według modelu: 11:21, 16:18, 18:15, 20:57;
- pełną dobę (oczekiwane 6 postojów, model 103,8 min) podam po północy, jako uzupełnienie tego raportu.

**Uzupełnienie K6R-U3 – pełna doba 1.12** (odczyt 2.12 00:11, produkcja, `energy_state_1m` i `energy_daily`):

| Postój | Minuty | kWh | zł |
| --- | --- | --- | --- |
| 08:04–08:25 | 21 | 0,315 | 0,388 |
| 08:45–09:06 | 21 | 0,326 | 0,402 |
| 11:21–11:35 | 14 | 0,215 | 0,234 |
| 16:19–16:35 | 16 | 0,241 | 0,297 |
| 18:15–18:27 | 12 | 0,180 | 0,222 |
| 20:58–21:16 | 18 | 0,273 | 0,301 |
| **razem (6 postojów)** | **102** | **1,551** | **1,844** |

- **Zgodność z modelem:** wszystkie 6 postojów planu modelu, a początki z dokładnością do minuty (16:18 / 16:19, 20:57 / 20:58). Model ma 103,8 min, analityka 102 min, bo liczy minuty, w których przeważa bieg jałowy.
- **Zgodność z dobą:** `energy_daily`: `idle_waste_min` 102, 1,551 kWh, 1,844 zł – tyle samo co suma minut. Koszt doby pakowaczki 52,12 zł; pokrycie 100 %, więc szacunek = pomiar.
- **Krótsze przerwy:** biegu jałowego w czasie pracy krótszego niż próg (5 min), czyli przerwy technologicznej, nie było (0 ciągów).
- **E2-PLC1:** Finder 1.12 – 300 s błędów, **0,35 % doby**, poniżej progu 1 % z etapu 5.

**E2-PLC1:**
- Finder 25.11–30.11: 0,37–0,57 % doby;
- 1.12 do 10:49: 0,255 %;
- wszystko poniżej progu 1 %.

**Wydajność „Koszty i stany” (produkcja):**

| Zakres | Najwolniejszy panel |
| --- | --- |
| 7 d | oś stanów 0,49 s |
| 31 d | strefy, zmiany i urządzenia 0,31–0,32 s (pomiar k5) |

Historia ma teraz 17 dób, więc pomiar 31 d powtórzymy przy pełnym miesiącu.

## 2. Reguła ostrzeżenia `≤` (D16)

- `coverage_warnings` w usłudze oraz panele „Status cennika” i „Kalendarz dni wolnych”: ostrzeżenie, gdy **koniec ≤ dziś + 30 dni**.
- Testy granicy:
  - 30.11 – brak ostrzeżenia, 1.12 – ostrzeżenie (stawki do 31.12.2026);
  - to samo dla listy dni wolnych w 2027 (30.11.2027 – brak, 1.12.2027 – ostrzeżenie);
  - panel i usługa porównane dla 11 dat.
- Produkcja od 1.12:
  - w logu analityki są dwa WARNING (dystrybucja, opłata jakościowa – koniec 31.12.2026);
  - panel jest żółty: „Stawki 2027 niepotwierdzone (Dystrybucja – składnik zmienny, Opłata jakościowa) – uzupełnić po decyzji URE; obecne do 31.12.2026”.

## 3. K6-U1…U4

- **K6-U1 (oś stanów, zrzuty 20 i 21):**
  - Przyczyna: zapytanie zwraca same zmiany stanu w formacie długim. Grafana dzieli je na serie, a w wierszach innych urządzeń seria ma `null`. `spanNulls` łączy wartości między punktami, ale nie przedłuża ostatniej. Przedział trwający do teraz kończył się więc na najbliższym wierszu ramki.
  - Naprawa: każda seria dostaje punkt końca. Przy świeżych wynikach to koniec ostatniej policzonej minuty, z ostatnim stanem. Przy wynikach starszych niż 5 min – „brak danych” (szary) do końca zakresu.
  - Testy na `aip-test`:
    - przedział sprzed zakresu trwający do końca daje punkty 15:30 i 18:00 z tym samym stanem;
    - urwane wyniki dają szary od 15:00 do końca zakresu.
  - Produkcja (dziś i 7 d): każda seria ma ostatni punkt 10:50 z bieżącym stanem. Finder: 2 punkty (00:00 „praca” i 10:50 „praca”).
  - **Do potwierdzenia na zrzucie 08** (reviewer W1): ciągłe paski Findera i pasteryzatora do prawej krawędzi, w zakresach 24 h i 7 dni. Testy sprawdzają wynik SQL, a samego rysowania w Grafanie nie odtworzy żaden test.
- **K6-U2:** opis „Moc bazowa floty” mówi teraz, że suma zawiera urządzenia pracujące cyklicznie całą dobę (`calendar: always`, cykl postój / praca), dlatego mediana zależy od zakresu.
  - Nazwy urządzenia nie wpisałem, bo zasada 3 zabrania danych urządzeń w kodzie (uwaga reviewera).
  - Definicja bez zmian; ewentualna zmiana na średnią – w etapie 5.
- **K6-U3:** stałe szerokości kolumn w „Postoje” i „Strata na dobę” (urządzenie 190 px, od / do 95 px, minuty 60 px).
  - Czas w liście postojów w formacie „DD.MM HH:mm”.
  - Kafelek straty poszerzony z 4 do 5 kolumn siatki.
- **K6-U4 („Licznik na żywo”, Twoja decyzja):**
  - Na górze zostają U, I, P, Q, PF (kafelki i wykresy) oraz tabela „Wartości w oknie” z wszystkimi 11 wielkościami.
  - S, f, THD U, THD I, kąt U–I i temperatura (6 kafelków i 5 wykresów) są w wierszu **„Jakość zasilania i diagnostyka licznika”**, domyślnie zwiniętym, na dole.
  - Nic nie usunięte. Reviewer porównał wszystkie panele z poprzednią wersją bez `gridPos` i `id`: zapytania, mapowania i komunikaty są identyczne.
  - Na produkcji panele z wiersza zwracają dane Findera.
  - Uwaga: zmieniły się numery paneli, więc stare zakładki „widok panelu” (`viewPanel=`) do tego pulpitu przestaną działać. W repo takich odwołań nie ma.

## 4. Migracja 018 – usunięcie wolnych widoków (K6-U4 z etapu 3)

- **Przed usunięciem sprawdziłem na produkcji:**
  - od `energy_1m_calc` i `reactive_1h_calc` nie zależy żaden widok ani funkcja (`pg_depend`, `pg_proc.prosrc`);
  - w repo nie używają ich usługi, `ops/`, Grafana ani `db/migrate.py` (wcześniej tylko opis panelu energii biernej – poprawiony);
  - `pg_stat_statements` nie jest włączone, więc historii zapytań nie ma.
- **Migracja:** `DROP VIEW` bez `CASCADE`. Na produkcji o 09:48:56 UTC: 18 migracji, widoków nie ma.
  - Zostają `energy_1h_calc`, `energy_daily_check` i `pump_1m_calc`.
- **Testy:**
  - testy etapu 2 (`test_energy_views`, `test_energy_ext`, `test_energy_policies`) przeszły na funkcje `*_range`;
  - test zgodności funkcji z dawnymi widokami (`test_analytics_schema`) tworzy je jako widoki tymczasowe z definicji w 003 i 008, więc dowód z k2 zostaje;
  - `test_energy_1h_filter` porównuje tylko widoki, które 009 odtwarza.
- **Dokumenty:** `data-model.md`, `grafana.md`.

## 5. Testy i reviewer

- **Przebieg cząstkowy** (`tests/grafana`, `tests/db`, `tests/analytics`):
  - pierwszy przebieg miał 2 rodzaje błędów;
  - błąd 1 – granice `'-infinity'` w moich testach: `p_from - 31 dni` wychodzi poza zakres dat. Poprawione na 2000–2100;
  - błąd 2 – jeden test zastał bazę testową w trybie odzyskiwania (`recovery mode`, czyli restart procesu serwera);
  - drugi przebieg: **445 passed, 0 failed**.
- **Awaria bazy testowej (reviewer W2) – przyczyna nieustalona:**
  - na `aip-test` sprawdziłem wywołania funkcji z `'-infinity'` (z urządzeniami i bez) – zwykły błąd albo pusty wynik, serwer działa dalej;
  - reviewer podejrzewa OOM procesu w limicie 896 MiB kontenera testowego;
  - `dmesg` i `journalctl` nic nie pokazały (brak uprawnień bez sudo), log kontenera testowego zniknął razem z nim;
  - w logach produkcyjnej bazy z 24 h nie ma restartu, PANIC ani przerwania sygnałem;
  - zdarzyło się raz w testach, wszystkie kolejne przebiegi są czyste;
  - funkcje zakresowe na produkcji wołają panele ze skończonymi granicami, a `app_reader` ma limit 10 s.
  - **Propozycja na etap 5 albo 7, do decyzji:** w nowej migracji przycinać `p_from` do 1970-01-01 i zapisywać log testowej bazy przed sprzątaniem.
- **Pełny zestaw z `slow`** (`d9b7971`, kod zgodny co do sumy kontrolnej z wdrożonym): **1013 passed, 6 skipped, 0 failed**, 41 min 54 s.
- **Reviewer** (obowiązkowy – migracja): bez blokujących.
  - W1: rysowanie osi potwierdzi zrzut 08.
  - W2: opisane wyżej.
  - Drobne D1–D4 poprawione przed pełnym zestawem: opis mocy bazowej bez nazwy urządzenia, komentarz testu, format czasu bez spacji, szerokość kafelka straty.
  - D5 (numery paneli) odnotowane.

## 6. Wdrożenie

| Krok | Wynik |
| --- | --- |
| `git pull`, `docker compose config -q` | OK, `d9b7971` |
| `migrate` (09:48:53 UTC) | `applied 018_drop_slow_views.sql`, 18 migracji |
| `up -d --build analytics`, `--force-recreate grafana` (09:48:57) | obie healthy po 34 s; pozostałe kontenery bez restartu (collector i ingest 17 h, symulator 10 h) |
| analityka | nadrabia (wszystkie urządzenia do 10:49), WARNING stawek – oczekiwany |
| `prod_panels.py` (wszystkie pulpity, 15 min / 24 h / 7 d) | **315 zapytań, 0 błędów** |

Najwolniejsze są stare panele etapu 2 na surowych pomiarach przy 7 d (oś łącza PLC 3,6 s, „Wartości w oknie” 2,8 s), bez zmian względem etapu 3. „Licznik na żywo” jest przeznaczony na krótkie okna.

## 7. Dokumenty

- **`docs/decisions.md`** – pierwsza wersja:
  - koszty D1–D16, w tym reguła `≤` i coroczna aktualizacja stawek (D16a – kolejność kroków);
  - kalendarz, progi, strata D7;
  - K7R-D2 → K0-D3 (E2-PLC1 tylko obserwacja, próg 1 %);
  - Tailscale i Grafana w tailnecie, usunięcie widoków, limit Grafany;
  - postoje pakowaczki.
- **`docs/stages/etap-4.md`:**
  - kryterium 504,3412 zł;
  - checklista 1–12 z wynikami z 1.12;
  - liczby, zrzuty 01–07 z linkami;
  - typowe problemy (K6-U1 z zrzutami 20 i 21, `BETWEEN`, data dni wolnych);
  - otwarte kwestie.
- **`docs/plan.md`:** etap 4 „do akceptacji”.

## Dla Grzegorza

Zrzuty do `docs/images/etap4/`:

| Plik | Co zawiera | Szczegóły |
| --- | --- | --- |
| **08** | oś stanów | najpierw „All”, zakres 24 h i 7 dni – czy Finder i pasteryzator mają ciągły pasek do prawej krawędzi (K6-U1, W1); wieczorem 1.12 sama pakowaczka z wszystkimi 6 postojami |
| **09** | status cennika | żółty (stawki 2027) |
| **10** | „Licznik na żywo” | dla Findera, z wierszem zwiniętym i po rozwinięciu |

Do zrobienia po zrzutach:
- uzupełnienie: pełna doba postojów 1.12 (po północy);
- odczyt szczytu pamięci Grafany;
- Twoja akceptacja checklisty `etap-4.md`.

Kontrola 25.11 w arkuszu – **do wykonania** (sprostowanie po review K6R-U1: arkusza jeszcze nie liczyłeś; kryterium do tego czasu
potwierdzają dwa niezależne przeliczenia – moje i architekta).

Czekam na review, zrzuty i akceptację.
