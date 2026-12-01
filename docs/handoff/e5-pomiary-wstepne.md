# E5 – pomiary wstępne (przed planem k0)

Data: 2026-12-01 (ok. 13:20–14:00 lokalnie). Podstawa: `e5-decyzje.md` (D3, D4, D5, D9). Dane: produkcja, `pump_1m_calc`
urządzenia `sim_pump_p101` od montażu łożyska (4.09 22:00 UTC) do 1.12 13:22.

**Metoda:**
- Eksport minut przez `psql` w kontenerze bazy (bez hasła, bez `.env`) do CSV: 126 144 wiersze.
- Analiza w tymczasowym kontenerze bez sieci, na obrazie jak `analytics` (`python:3.12.16-slim-trixie` + PyYAML, psycopg) z dodatkami: numpy 2.1.3, scipy 1.14.1, scikit-learn 1.5.2.
- Obraz usunięty po pomiarze. Skrypty i CSV w `~/e5-pomiary` na IPC (4 MB, poza repo).
- Model do porównania: `simulator.pump` z repo (krzywa `curve(x, k = 3)` i model temperatury), nie przybliżenie.
- Produkcji nie zmieniałem: żadnego restartu ani zmiany limitu.

## 1. Dane pompy od 5.09 (D3)

| Wielkość | Wartość |
| --- | --- |
| minuty siatki (4.09 22:00 UTC – 1.12 13:22 UTC) | **126 143**, siatka pełna: 0 luk, 0 minut bez którejś z 5 metryk (`--fill-gaps` w etapie 3) |
| minuty pracy (wszystkie próbki obrotów > 0) | **65 243** |
| minuty częściowe (start i stop w środku minuty) | 0 – model zaczyna i kończy zmianę na pełnej minucie |
| starty pracy | 75 – jeden na dobę pracy, przerwy w zmianie nie zatrzymują pompy |
| odcięte pierwsze 30 min po starcie | 2 250 min (3,4 %) |
| **minuty do oceny (D3)** | **62 994**; doby pracy: 75 (dzień roboczy 930 min, sobota 450 min, 1.12 do 13:22 – 414 min) |
| okno nauki IF (D5, 5.09–4.10) | **20 850 minut** do oceny (szkic zakładał ok. 30 tys. minut wszystkich) |
| próbkowanie | **historia do 28.11 12:41 UTC: 1 próbka na minutę** (wgrywanie 84 dób); **na żywo: 1 próbka na sekundę** – minuta to średnia z ok. 60 próbek (ważne, punkt 4) |
| okna `data_windows` | pompy dotyczą tylko `sim_backfill` (wgrywanie 28.11) i `deploy` (28.11, 30.11) – bez luk w minutach pompy |

## 2. Mediany dobowe na tle modelu

Mediana dobowa z minut do oceny. Model = symulator bez szumu i bez wahania 6 h. Temperatura modelu liczona o 14:00, czyli po pełnym nagrzaniu.

| Doba | Drgania [mm/s] | Model | Temp. łożyska [°C] | Model 14:00 | x |
| --- | --- | --- | --- | --- | --- |
| 9.09 | 1,140 | 1,138 | 53,7 | 55,1 | 0,038 |
| 7.10 | 1,490 | 1,489 | 55,3 | 56,6 | 0,272 |
| 21.10 | **1,780** | 1,782 | 56,6 | 57,9 | 0,388 |
| 4.11 | 2,200 | 2,198 | 58,4 | 59,7 | 0,505 |
| 18.11 | **2,790** | 2,788 | 61,0 | 62,3 | 0,622 |
| 25.11 (doba kontrolna e4) | 3,170 | 3,170 | 62,7 | 64,0 | 0,680 |
| 30.11 | 3,489 | 3,487 | 64,1 | 65,4 | 0,722 |
| **1.12** (do 13:22) | **3,536** | 3,555 | **63,5** | 65,7 | 0,730 |

- **Drgania:** zgodne z modelem co do 0,01 mm/s, także z tabelą architekta: 1.12 ≈ 3,5 mm/s; 1,8 mm/s ok. 21–22.10; 2,8 mm/s ok. 18.11.
- **Temperatura:** mediana o ok. 1,3 °C niższa od modelu z 14:00.
  - Przyczyna: τ nagrzewania = 25 min, więc po odcięciu 30 min łożysko ma dopiero ok. 70 % przyrostu. Pierwsza godzina oceny jest chłodniejsza, a dochodzi wpływ temperatury otoczenia.
  - Z tabelą architekta (1.12 ≈ 63 °C) się zgadza.
  - **Skutek dla D2:** próg 70 °C mediana dobowa przekroczy później, niż wynika z modelu (model z 14:00 – ok. 20.12). Ostrzeżenie D6 liczone z **mediany 15 min pracy** zapali się wcześniej, po południu.
- **Pierwsze przekroczenia 1,8 mm/s:**
  - pojedyncza minuta: 15.10 17:00 (wahanie ±3 % i szum);
  - **mediana 15 min pracy: 20.10 10:02** – od tej chwili Ostrzeżenie D6 z drgań.

## 3. Próbny trend D4 (liczony na 1.12)

**Metoda:**
- mediany dobowe z ostatnich 14 dób pracy (16.11–1.12, doba pracy = co najmniej 60 minut do oceny);
- regresja liniowa `ln(mediana)` od dnia;
- przedział 80 % z bootstrapu reszt (2 000 losowań, percentyle 10 i 90);
- liczba dni kalendarzowych do `ln 4,5`.

| Na dzień | Wzrost | R² | Drgania z dopasowania | **Szacowana liczba dni do przekroczenia 4,5 mm/s** | Data |
| --- | --- | --- | --- | --- | --- |
| **1.12** | 1,85 %/dobę | 0,9994 | 3,539 mm/s | **13,1 (od 12,9 do 13,3)** | 14.12 (od 13.12 do 14.12) |
| 30.11 | 1,86 %/dobę | 0,9994 | 3,476 mm/s | 14,0 (od 13,9 do 14,2) | 14.12 |

- **Zgodność z modelem:** model daje pierwsze przekroczenie w pracy w sobotę 12.12 albo w poniedziałek 14.12. Trend wskazuje 13–14.12, czyli zgodnie.
- Liczba dni jest kalendarzowa, ale przekroczenie może nastąpić tylko w czasie pracy. Weekend przesuwa je na poniedziałek.
- **Przedział jest bardzo wąski** (±0,2 doby), bo dane symulatora to prawie czysta krzywa wykładnicza, a mediana dobowa tłumi szum. Bootstrap reszt pokazuje tylko rozrzut dopasowania, nie niepewność modelu zużycia. Na prawdziwej maszynie przedział będzie szerszy.
  - **Do decyzji (plan k0):** czy dodać minimalną szerokość przedziału, np. ±10 % liczby dni, żeby demo nie sugerowało dokładności co do godziny.

**Przebieg wsteczny – informacyjnie, przed właściwym testem kryterium w planie:**

| Zdarzenie (D6) | Pierwsza doba | Prognoza z tej doby |
| --- | --- | --- |
| Ostrzeżenie z trendu (górna granica ≤ 30 dni) | **18.11** | 28,5 dnia (28,1–28,8) → 16.12 |
| **Alarm z trendu (dolna granica ≤ 14 dni)** | **30.11** | 14,0 dnia (13,9–14,2) → **14.12** |
| Przekroczenie 4,5 mm/s | jeszcze nie (maks. 1.12 ok. 3,6 mm/s) | model: 12–14.12 |

**Wstępny wniosek dla kryterium etapu:** Alarm z trendu wyprzedza przekroczenie czerwonego progu o ok. **13–14 dni**. Po wdrożeniu (ok. 5.12) Alarm będzie już aktywny. To pokazuje kryterium „na żywo”, punkt 2 sekcji „Kryterium”.

## 4. Isolation Forest i pamięć (D5, D9)

**Konfiguracja i wynik nauki:**
- 5 cech na minutę oceny: drgania, temperatura łożyska, prąd, przepływ, obroty;
- `IsolationForest(n_estimators=100, random_state=0)`, nauka na 20 850 minutach z 5.09–4.10;
- próg = kwantyl 0,5 % `score_samples` okresu nauki, czyli 99,5 % minut nauki jest „normalnych”;
- **nauka 0,35 s**, ocena 62 994 minut 0,45 s.

| Okres | Minut | Poza progiem | Mediana wyniku (niżej = dalej od stanu zdrowego) |
| --- | --- | --- | --- |
| nauka 5.09–4.10 | 20 850 | 0,50 % (z definicji) | −0,446 |
| 5.10–31.10 | 20 400 | 2,79 % | −0,549 |
| 1.11–28.11 12:41 (historia, 1 próbka/min) | 20 381 | 10,0 % | −0,595 |
| 28.11 12:41–1.12 (na żywo, 60 próbek/min) | 1 363 | 6,6 % | −0,613 |

- **Odchylenie od stanu zdrowego rośnie z zużyciem** – zgodnie z intencją D5.
- **Zmiana próbkowania wpływa na cechy:**
  - rozrzut drgań w obrębie doby: historia 2,8 %, na żywo 1,2–1,4 %;
  - prąd: odchylenie standardowe 0,18 A, na żywo 0,15 A.
- Model uczony na minutach z jedną próbką widzi minuty na żywo jako „gładsze”. W ostatnich dniach odsetek minut poza progiem spadł z 10 % do 6,6 %, choć mediana wyniku dalej spada.
- Dla demo to nie przeszkadza: trend drgań jest silniejszy niż efekt szumu. Ponowna nauka po wymianie łożyska (D5, + 30 dób) będzie już na danych na żywo.
- **Do decyzji w planie k0:** (a) akceptujemy i opisujemy; albo (b) cechy z mediany kroczącej 15 min, mniej wrażliwe na liczbę próbek w minucie. Rekomenduję (b), bo jest tańsza niż ponowna nauka i zgodna z D6 (mediana 15 min).

**Pamięć** – każdy etap w świeżym kontenerze, PyYAML i psycopg zaimportowane jak w usłudze:

| Etap | cgroup `memory.peak` | `ru_maxrss` procesu |
| --- | --- | --- |
| Python + PyYAML + psycopg | 22,8 MiB | 34,9 MiB |
| + numpy | 30,9 MiB | 47,9 MiB |
| + import `sklearn.ensemble.IsolationForest` | 75,5 MiB | 128,4 MiB |
| + wczytanie minut (CSV → listy → numpy) i nauka | 131,2 MiB | 184,9 MiB |
| + ocena wszystkich 62 994 minut | **135,0 / 135,6 MiB** (dwa przebiegi) | **189,0 / 190,1 MiB** |

- **Dwie miary:**
  - `ru_maxrss` liczy też strony bibliotek współdzielone z pamięcią podręczną plików, więc to górne oszacowanie;
  - limit kontenera dotyczy cgroup.
- Wczytanie przez listy Pythona jest celowo „ciężkie” (ok. 50 MiB). Usługa będzie czytać z bazy tylko okno nauki prosto do numpy, czyli mniej.
- **Szacunek dla `aip-analytics` z IF:** dzisiejsza analityka ma szczyt 36 MiB (k4) i 25 MiB teraz. Z IF szczyt cgroup wyniesie **ok. 130–150 MiB**, a w najgorszym wypadku do ok. 190 MiB.
- **Wniosek dla D9:**
  - **128 MiB nie wystarczy**, bo sam import, nauka i ocena to 135 MiB w cgroup;
  - **256 MiB** daje szczyt 53–74 % limitu, poniżej progu 80 % (K7B-D3);
  - suma limitów 2 688 → **2 816 MiB** (+128 MiB);
  - host: używane 1,6 GB z 15,7 GB (k4), smartWARE ok. 0,4–1 GB.
  - **Limitu nie zmieniałem – decyzja Grzegorza.**
- **CPU:** IPC ma 8 wątków. Nauka 0,35 s i ocena co 5 min (D8) – pomijalne. Obraz `analytics` urośnie o ok. 140 MB (numpy, scipy, scikit-learn).

## 5. Co z tego wynika dla planu k0

1. D3 działa na pełnej siatce bez luk. Mimo to testy syntetyczne potrzebują braków danych i błędów komunikacji (kryterium, punkt 3), bo prawdziwe dane pompy ich nie mają.
2. D4 daje wynik zgodny z modelem. Do decyzji: minimalna szerokość przedziału (punkt 3).
3. D5: w modelu wpływ zmiany próbkowania (1/min → 1/s) na IF. Proponuję cechy z mediany kroczącej 15 min (punkt 4).
4. D9: 256 MiB po decyzji Grzegorza (liczby wyżej).
5. Temperatura: próg 70 °C z mediany 15 min, nie dobowej (punkt 2).

Plan k0: `e5-k0-plan.md`.
