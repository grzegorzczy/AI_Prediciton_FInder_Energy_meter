# E5-k6b – raport (poprawki po przeglądzie wizualnym V1–V4)

Data: 2026-12-02. Podstawa: `e5-k6-visual-review.md` (architekt, ok. 15:20). Kod: `f0589db`, wdrożony na produkcji 2.12 o 16:08 (czas lokalny),
`git pull` bez restartu kontenerów. Recenzje architekta k6 (`e5-k6-report-review.md`, `e5-k6-visual-review.md`) – `b477eab`, bez zmian.

## 1. Przyczyny i poprawki

| Nr | Objaw na zrzucie | Przyczyna | Poprawka |
|----|------------------|-----------|----------|
| **V1** (blokujące) | „Trend drgań do progu”: oś X 01.01 … 13.09, wykres ściśnięty w kreskę przy prawej krawędzi | Nie dane, tylko konfiguracja. Panel „trend” ma oś X liczbową (pole „Data”, ms). Grafana bierze dla niej `min`/`max` i `custom.axisSoftMin/Max` **pola X** (sprawdzone w źródle Grafany i w paczce 13.0.2). `axisSoftMin: 0` w `defaults` (pomyślane dla osi mm/s) trafiało też na „Data”: miękkie minimum 0 ms = 1.01.1970. Etykiety ze zrzutu to kroki co 2·10¹¹ ms (1,6·10¹² ms = 13.09.2020). Zapytanie było poprawne – na produkcji 75 wierszy, „Data” od ok. 1,79·10¹² (bez 0 i NULL). | Granice osi Y (0 … 5 mm/s, `nice_ceil(4,5 × 1,1)`) tylko w nadpisaniach pięciu serii wartości; pole „Data” bez granic. Wszystkie serie mają tę samą jednostkę i granice, więc jedna wspólna oś Y z linią 4,5. |
| **V2** | Kafelki „Alarmy” zielone także przy „Alarm 1”, „Ostrzeżenie 1”, „Informacja 1” | `color.mode` = `palette-classic` (domyślne w generatorze): kafelek bierze pierwszy kolor palety (zielony), progi są pomijane | Nowa funkcja `count_tile`: `color.mode` = `thresholds`; 0 – zielony, ≥ 1 – kolor poziomu (krytyczny czerwony, Alarm pomarańczowy, Ostrzeżenie żółty, Informacja niebieski), diagnostyka danych – fioletowy |
| **V3** | Ucięte „dolna granica ≤ …”, „przy wdrożeniu (przebieg wstecz…”, „Odchylenie od stanu zdrowe…” | Za wąskie kolumny | Źródło skrócone do **„przebieg wsteczny”** (znaczenie w panelu „Jak czytać” i w `docs/grafana.md`). Szerokości: Rodzaj 210 → 270, Próg 110 → 190, Najgorsza wartość / Wartość 130 → 160, Źródło 230 → 150. W „Historii przejść” „Zmiana” bez stałej szerokości – zajmuje resztę wiersza (długi powód zamknięcia trendu). |
| **V4** | Linia odchylenia IF łączy koniec zmiany z początkiem następnej (ukośne odcinki przez noc i niedzielę) | `anomaly_scores` ma wiersze tylko dla minut pracy. Przy postoju nie ma NULL, a `spanNulls` (próg 150 s) działa tylko na NULL – sąsiednie punkty zawsze są łączone. W „Drganiach – minuty pracy” NULL dają minuty postoju (`FILTER (WHERE running)`), dlatego tam linia się przerywa. | `$__timeGroupAlias(bucket, $__interval, NULL)`: Grafana wypełnia puste kroki wartością NULL. Krok wykresu > 75 s (np. 7 i 90 dni): postój = co najmniej jeden NULL, luka > 150 s, więc linia jest przerwana. Krok < 1 min: NULL między minutami pracy są przeskakiwane (60 s < 150 s), więc linia zmiany jest ciągła. Słupki dobowe (prawa oś) bez zmian. |

Pliki: `grafana/generate.py`, `grafana/dashboards/alarmy.json`, `pompa.json` (wygenerowane, `generate.py --check` OK), `tests/grafana/test_grafana_alarms.py`, `docs/grafana.md`. Pozostałe pulpity bez zmian.

## 2. Testy

Nowe lub zmienione w `tests/grafana/test_grafana_alarms.py`:
- **V1, test zakresu czasu serii (zgodnie z przeglądem):** czas każdej serii panelu „Trend drgań do progu” i kolumny „Data” mieści się w [ostatnia doba − 15 dni, górna granica + 1 dzień]. Sprawdzane na danych w bazie testowej przez API Grafany, dla górnej granicy skończonej i otwartej (przy otwartej: do szacowanej liczby dni, bez krzywej górnej granicy).
- **V1, test konfiguracji – ten łapie właściwą przyczynę:** pole „Data” po złożeniu `defaults` + nadpisań nie ma `min`, `max`, `axisSoftMin/Max`, `axisCenteredZero`, `scaleDistribution`, `axisPlacement`. Każda seria wartości z SQL (także nowa, dopisana później) ma jednostkę mm/s i te same granice osi z progu w configu. Sam test danych nie złapałby V1, bo zapytanie było dobre.
- **V2:** `color.mode` = `thresholds` i kolory progów dla 5 kafelków; diagnostyka danych nie jest czerwona.
- **V3:** minimalne szerokości kolumn we wszystkich 4 tabelach, z szacunkiem ok. 7,5 px na znak: najdłuższy rodzaj, „dolna granica ≤ 14 dni”, „-0,012 (odchylenie)”. Źródło ma najwyżej 20 znaków.
- **V4:**
  - SQL z wypełnieniem NULL;
  - na danych (3 dni, krok ok. 4 min): w każdej luce dłuższej niż krok jest NULL, a luka jest dłuższa niż 150 s;
  - krótki zakres (3 h, krok ok. 11 s): 120 minut pracy połączonych w jedną linię.

**Wyniki:**
- Pełny zestaw `tests/grafana` z panelami symulatora (`AIP_SLOW_PANELS=1`): **211 passed, 0 failed** (14 min 24 s; w k6 było 206, nowych testów 5).
- Bazy testowej nie restartowano; w logu `~/aip-test-db-last.log` brak „terminated by signal / recovery mode / server closed”.

**Testy, które po drodze padały (błędy w samych testach, panel był dobry):**
- Kolumna czasu po wypełnieniu NULL nie nazywa się „time”. Test bierze teraz pierwsze pole ramki.
- „Luka > 150 s ⇒ NULL” jest nieprawdą przy kroku 259 s, gdzie sąsiednie kroki też dzieli > 150 s. Test liczy teraz luki względem kroku wykresu.

## 3. Reviewer

Wynik: brak usterek blokujących. Diagnoza V1 potwierdzona w paczce Grafany 13.0.2. Poza osią X nic w `defaults` nie wpływa na tę oś: `decimals` nie zmienia zakresu, a progi są rysowane tylko na osiach Y. Działanie V4 przy różnych krokach wykresu też potwierdzone.

**Poprawione drobne uwagi:**
- testy biorą próg z configu, a nie wpisane 4,5;
- sprawdzane są wszystkie serie z SQL;
- dodany test krótkiego zakresu dla IF;
- szerokości z zapasem (Próg 190, Wartość 160);
- „Zmiana” elastyczna, bo przy stałych szerokościach na ekranie ok. 1536 px (laptop 125 %) tabela przewijałaby się w poziomie.

**Niepoprawione (do decyzji):**
- **Ten sam błąd co V2 na pulpitach etapów 2–3** (poza zakresem k6b, nic nie zmieniałem). Chodzi o kafelki stat z progami i `palette-classic`, z `colorMode: value` – wartość jest zawsze zielona:
  1. „Wiek ostatniego odczytu” (Przegląd) – progi 10 / 60 s. **Najważniejszy:** stare dane wyglądają na świeże.
  2. „Pokrycie danych od północy” (Przegląd) – niskie pokrycie jest zielone.
  3. „Epizody błędu licznika dziś” (Przegląd) – przy symulatorze działa własne mapowanie kolorów.
  4. „Poza pasmem U [min]” (Jakość energii).

  Propozycja: w `stat()` ustawiać `color.mode = thresholds`, gdy podano progi, plus test na wszystkie pulpity. To osobny krok, bo zmienia pulpity już odebrane na zrzutach etapów 2–3. Proponuję wykonać go w k7 albo jako k6c – decyzja architekta / Grzegorza.
- **Kosmetyka V4:** w zakresie, w którym jest mało wyników IF, wypełnienie daje pustą siatkę z legendą zamiast „No data” w części bez danych. Bez wpływu na odczyt; ewentualnie tekst `noValue` jak w „Drganiach” – k7.

## 4. Produkcja po wdrożeniu

- `git pull` 16:08:51. Grafana wczytała pulpity z provisioningu (30 s). Sprawdzone przez API: w panelu trendu nie ma już `axisSoftMin` w `defaults`.
- `prod_panels.py`: **480 zapytań, 0 błędów**. Najdłuższe: 352 ms („Epizody błędu licznika dziś”, 7 dni); „Trend drgań do progu” – 75 wierszy, 197 ms; „Odchylenie” (6 h) – 1 031 wierszy po wypełnieniu NULL, 185 ms.
- Kontenery: 7 × healthy; Grafana działa od 1.12 09:49 UTC, bez restartu.
- **Pamięć Grafany po sesji zrzutów Grzegorza:**
  - `memory.peak` 387 MiB z 512 (75,7 %) – bez zmian od pomiaru sprzed zrzutów;
  - `memory.current` 277 MiB;
  - poniżej progu 80 %, więc **zmiana limitu na 640 MiB nie jest potrzebna** (decyzja z `e5-k6-report-review.md` nie zostaje uruchomiona).

## 5. Zrzuty – kiedy i co

Folder `docs/images/etap5/`. Przed każdym zrzutem Ctrl+F5, bo przeglądarka trzyma stary JSON pulpitu.

**Kiedy:**
- **Dziś (2.12) od teraz do ok. 23:55** – zalecane. Pierwszy przebieg pętli analytics po północy policzy trend doby 2.12; wtedy kafelek i wykres pokażą „stan na 02.12.2026” z innymi liczbami.
- Do północy zrzut 04 pokazuje **stan na 01.12**: 12,9 dnia (11,6–14,1), ok. 14.12, czerwony odcinek 13.12–15.12. To te same liczby co w raporcie k6 i na zrzucie 03 (kryterium pkt 2).
- Zrzut zrobiony po północy też będzie poprawny, ale z liczbami doby 2.12, innymi niż w raportach.

| Plik | Ustawienia | Na co patrzeć |
|------|-----------|---------------|
| **`04-pompa-trend-do-progu.png`** (ponownie, V1) | „Pompa”, Pompa P-101, dowolny zakres, przewinięte do paneli trendu | Oś X: daty od ok. 18.11 do ok. 15.12. Punkty median, linia dopasowania do 4,5 mm/s, pomarańczowy pas, czerwony odcinek 13.12–15.12 na linii 4,5; obok historia liczby dni z liniami 14 / 30. |
| **`03-pompa-7d-kryterium.png`** (brakował) | „Pompa”, Pompa P-101, ostatnie 7 dni, góra pulpitu | „Stan oceny” = Alarm, kafelek „12,9 dni … ok. 14.12”, drgania ok. 3,6 mm/s pod linią 4,5 |
| `01-alarmy-90d-otwarte.png` (ponownie, V2/V3) | „Alarmy”, 90 dni | Kafelki: Alarm krytyczny 0 zielony, Alarm 1 pomarańczowy, Ostrzeżenie 1 żółty, Informacja 1 niebieski (wg stanu bazy), diagnostyka danych 0 zielony. Kolumny bez ucięć, źródło „przebieg wsteczny”. |
| `02-alarmy-90d-historia.png` (ponownie, V3) | „Alarmy”, 90 dni, przewinięte w dół | „Zmiana”, „Rodzaj”, „Wartość” bez ucięć |
| `05-pompa-90d-odchylenie.png` (ponownie, V4) | „Pompa”, 90 dni (dla V4 także 7 dni) | Linia odchylenia przerwana w nocy i w niedzielę, linia 0, słupki odsetka minut |
| `06-pompa-7d-temperatura.png` | bez zmian (z poprzedniego zestawu, jeśli zapisany) | – |

Jeśli oś X na 04 nadal będzie zła, zatrzymuję się i diagnozuję w przeglądarce. Nie mam wtedy innej hipotezy niż `axisSoftMin`: test konfiguracji i źródło Grafany wskazują jednoznacznie na nią.

## 6. Status

k6b gotowe do review architekta i zrzutów. Bez zmian w usługach, bazie i configu. Nie zaczynam k7.
