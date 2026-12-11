# E6 – review pracy nocnej 11.12 i planu po powrocie (architekt)

Data: pt 11.12.2026, rano. Dotyczy: `e6-noc-11-12-report.md`, `e6-po-powrocie-plan.md`, commitów na `main` (`02df7e6`,
`ea867bb`, `0fa0c6b`, `655820d`) i gałęzi `e6-po-powrocie` (`ddd9ea9`).

**Werdykt:**
- Praca nocna jest OK: granice dotrzymane, 6/6 zadań, produkcja bez zmian.
- Dokumenty na `main` są OK, z dwiema drobnymi poprawkami niżej.
- Gałąź można wdrożyć wg kroku 3 planu.
- Plan po powrocie jest OK z uwagami niżej. Claude Code zapisuje go jako `e6-po-powrocie-plan-v2.md`.

## 1. Dokumenty na `main`

- `README.md`: OK. Ma 6 852 B; wcześniejszy odczyt 2 994 B (01:24) to był stan w trakcie zapisu.
- `docs/instrukcja-czatu.md`: OK. Uczciwie opisuje wersję k8, w tym brak okresu „rok” i ramkę z JSON-em.
- `docs/stages/etap-6.md` – dwie poprawki:
  - pkt 14, kolumna „Stan”: „albo czw 10.12” jest nieaktualne. Zamiast tego: „po powrocie – krok 6 planu, za zgodą Grzegorza”.
  - Zrzut 10: około 14.12 drgania pompy przekroczą 4,5 mm/s (prognoza etapu 5), więc przed wymianą łożyska czat pokaże raczej
    przekroczony próg niż liczbę dni. Nowy opis: „Stan pompy w czacie przed wymianą łożyska: szacowana liczba dni do
    przekroczenia progu albo informacja, że próg jest przekroczony – zależnie od dnia”. Nowy zrzut 11:
    `e6-k8-11-pompa-po-wymianie.png` – ta sama rozmowa po symulowanej wymianie łożyska (okres uczenia modelu).

## 2. Odpowiedzi na pytania planu

1. **Powtórka 20 pytań.**
   - Robimy ją w kroku 4, harnessem na produkcji, zaraz po wdrożeniu. To warunek pozostawienia gałęzi:
     - co najmniej 17/20;
     - żadne pytanie poprawne w k8 nie może być błędne w (a) ani (b).
   - Jeśli warunek nie jest spełniony, wracamy do `aip-chat:k8`.
   - Nowy zbiór niewidziany (krok 5) jest warunkiem zamknięcia etapu 6, a nie wdrożenia.
2. **Rok bieżący z danych dobowych do ostatniej pełnej doby: zgoda.**
   - Uwaga na karcie ma mówić wprost „bez dzisiejszej doby”.
   - Potrzebny test 1 stycznia (nie ma jeszcze pełnej doby). Oczekiwany jasny komunikat z propozycją „dziś”, a nie wynik 0
     ani pusta tabela.
3. **Okresy „ostatni rok”, „cały rok”, „w skali roku” – rekomendacja (czeka na „ok” Grzegorza):**
   - „W ostatnim roku”, „przez ostatni rok”, „ostatnie 12 miesięcy” = ostatnie 365 pełnych dób z danych dobowych (jak C7
     dla miesiąca). Na karcie uwaga o pokryciu danymi, bo dane są od września 2026.
   - „Cały rok” → dopytanie przyciskami: „w tym roku (od 1 stycznia)” / „w zeszłym roku” / „ostatnie 365 dni”.
   - „W skali roku” → dopytanie przyciskami: „w tym roku (od 1 stycznia)” / „ostatnie 365 dni”. Czat nie przelicza wyniku
     na rok, bo to byłaby ekstrapolacja spoza T11.
   - „Od 2025 roku” i „w I połowie 2026” – bez zmian.
   - Robimy to na gałęzi przed nowym zbiorem niewidzianym: jedna zmiana promptu, jedna ocena.
4. **Ranking dni dla wszystkich maszyn: nie rozszerzać teraz.**
   - Regułę w kodzie dodajemy tylko tam, gdzie zmierzyliśmy niestabilność (Q18).
   - W nowym zbiorze niewidzianym architekt da dwa pytania o ranking dni dla całego zakładu. Jeśli model się pomyli,
     rozszerzymy regułę.
5. **Start czatu k8 przed końcem k7c: tak**, w ramach k7c, przed symulowaną wymianą łożyska.
   - Warunek: liczby K7-U5 są już policzone z historii.
   - Alarm krytyczny (ok. 14.12) zapisze się, kiedy czat jeszcze stoi, więc cel Z3 jest spełniony: bez obciążenia modelem
     w czasie zdarzenia na żywo.
   - Start zapisuje czat etapu 5 w planie k7c.
   - Bez restartu `analytics` / `simulator`. Czat tylko czyta.
6. **Pliki `.env.bak-20261207` i `.env.save`:**
   - Grzegorz robi `ls -l ~/ai-predykcja/.env*` (bez wyświetlania treści) i usuwa oba pliki: to stare kopie sekretów, być
     może ze starym kluczem Gemini.
   - `.env` na IPC i kopia na laptopie zostają.
   - Claude Code dopisuje do `.gitignore` wzorzec `.env.*` z wyjątkiem `!.env.example`.
   - Usunięcie może poczekać do kroku 3.

## 3. Uwagi do planu (wersja v2)

- **Nowy krok 1a – przed startem czatu, bez modelu, tylko `aip-test`.** Sprawdzić T7 w stanach, które pompa będzie miała
  po powrocie, dla wersji k8 (produkcja) i dla gałęzi:
  - (a) Alarm krytyczny otwarty, drgania powyżej 4,5 mm/s. Odpowiedź mówi, że próg jest przekroczony (od kiedy, wartość).
    Bez liczby dni ≤ 0 i bez „przewidywania awarii” (zasada 8).
  - (b) Po wymianie łożyska: okres uczenia modelu, brak oceny IF i brak trendu. Odpowiedź daje jasny komunikat
    („uczenie modelu po wymianie łożyska do …”), a nie błąd ani stare liczby sprzed wymiany.

  Jeśli k8 odpowiada źle, a gałąź dobrze, decyzja Grzegorza: albo wdrożyć gałąź przed wymianą łożyska (krok 3 dotyka tylko
  `aip-chat`), albo zrobić zrzut 10 bez czatu (pulpit „Pompa”). Jeśli źle odpowiadają obie wersje, poprawka idzie na gałąź.
- **Krok 3 – budowanie obrazu bez pobierania pakietów.** Gałąź nie zmienia zależności, więc warstwa z pakietami ma przyjść
  z pamięci podręcznej Dockera. Dodatkowe kryterium zatrzymania: zmiana `requirements` albo pobieranie w czasie `build` → stop
  i pytanie do Grzegorza.
- **Krok 4:** dołożyć 20 pytań (odpowiedź 1) i jedno pytanie T7 (stan pompy).
- **Krok 6:** model wybrany ręcznie, więc bez przełączania. Przy trybie „Automatycznie” przełączenie po 503 liczy się do
  limitu 2 wywołań. Jeśli wpis 29 z 9.12 był odpowiedzią Gemini, krok 6 sprowadza się do zrzutów 04 i 06.
- **Krok 9:** Word v6.1 (k7c + zrzuty 04–11) robi architekt; commit robi Claude Code.
- Uwaga reviewera o `year` z pełną datą: zostaje bez zmian, sprawdzi to nowy zbiór niewidziany.

## 4. Teraz (pt 11.12, przed wyjazdem) – Claude Code

1. Commit `AI_Predykcja_dokumentacja_v6.docx` na `main` (plik od architekta, 24 088 029 B; bez otwierania i zmian) i push.
2. `.gitignore` (pkt 2.6) i poprawki w `etap-6.md` (pkt 1) – na `main`.
3. `e6-po-powrocie-plan-v2.md` wg tego review.
4. Krok 1a (T7 w stanach a i b) – testy na `aip-test`, bez modelu.
5. Jeśli Grzegorz potwierdził pkt 2.3: okresy roku na gałęzi, z testami.

Produkcja bez zmian. Bez modelu, chmury, `.env` i `sudo`. Koniec z raportem `e6-pt-11-12-report.md`, potem stop do powrotu.
