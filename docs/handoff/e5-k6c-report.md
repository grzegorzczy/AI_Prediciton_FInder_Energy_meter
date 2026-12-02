# E5-k6c – raport (kolory z progów na kafelkach etapów 2–3)

Data: 2026-12-02. Podstawa: decyzja architekta w `e5-k6b-report-review.md` (k6c od razu po zrzutach k6; tylko progi kolorów
na 4 kafelkach, bez zmian zapytań; test „stary odczyt → kolor ostrzeżenia”).
- Kod: `24657c1`, wdrożony 2.12 o 17:17 (`git pull`, bez restartu kontenerów), po zrzutach 01–05 (potwierdzenie Grzegorza).
- Review k6b architekta: `e8aee92`, bez zmian.

## 1. Co i dlaczego

**Przyczyna – ta sama co k6b V2.** Generator dawał każdemu kafelkowi `color.mode = palette-classic`. Przy tym trybie Grafana barwi wartość pierwszym kolorem palety (zielonym), a progi pomija.

**Poprawka w `stat()` (`grafana/generate.py`).** Gdy kafelek ma więcej niż jeden próg, `color.mode = thresholds`:
- Progi i zapytania bez zmian.
- Kafelki z jednym progiem (np. „Stan licznika”, „Stan PLC”) biorą kolor z mapowań, więc zostają jak były.
- `count_tile` (kafelki „Alarmów”) korzysta teraz z tej samej reguły, bez osobnego ustawienia.

| Pulpit | Kafelek | Progi (bez zmian) | Przed k6c | Teraz (Finder, 2.12 ok. 17:20) |
|--------|---------|-------------------|-----------|--------------------------------|
| Przegląd | Wiek ostatniego odczytu | < 10 s zielony, od 10 s pomarańczowy, od 60 s czerwony | zawsze zielony – stare dane wyglądały na świeże | 1 s – zielony |
| Przegląd | Pokrycie danych od północy | < 80 % czerwony, 80–95 % pomarańczowy, ≥ 95 % zielony | zawsze zielony | 99,4 % – zielony |
| Przegląd | Epizody błędu licznika dziś | 0 zielony, ≥ 1 pomarańczowy | zawsze zielony | **92 – pomarańczowy** (przy symulatorze bez zmian: „nie dotyczy”) |
| Jakość energii | Poza pasmem U [min] | 0 zielony, ≥ 1 pomarańczowy | zawsze zielony | 0 – zielony (24 h, 7 d, 30 d przy paśmie ± 10 %) |

**Dodatkowo (W1 reviewera, zgoda Grzegorza w sesji).**
- Problem: gdy licznik nie ma pomiaru w ostatniej godzinie (okno zapytania „Wieku”), zapytanie zwraca NULL. Bez mapowania Grafana 13 barwi NULL kolorem pierwszego progu, czyli zielonym. Najgroźniejszy przypadek, np. collector stojący przez noc, wyglądałby więc spokojnie także po samej poprawce progów.
- Poprawka: mapowanie `special/null` → **„brak odczytu od ponad 1 h”, czerwony**. Mapowanie ma w Grafanie pierwszeństwo przed progami.
- Zapytanie i opis bez zmian; to jedyny nowy tekst w k6c.

**Zmiana w JSON:** 4 linie trybu koloru (`przeglad.json` 3, `jakosc.json` 1) i mapowanie na „Wieku”. Inne pulpity są bez zmian (reviewer porównał wszystkie panele 9 pulpitów).

## 2. Testy

Nowy plik `tests/grafana/test_grafana_tile_colors.py`:
- Każdy kafelek stat z ≥ 2 progami na każdym pulpicie ma `color.mode = thresholds` i widoczny kolor. Cztery kafelki z k6c są sprawdzane z nazwy, razem z kolejnością kolorów progów.
- Kafelki z jednym progiem („Stan licznika”, „Stan PLC”) zostają na mapowaniach.
- Reguła koloru jak w Grafanie 13 (`displayProcessor`: najpierw mapowanie z kolorem, potem progi; NULL bez mapowania = pierwszy próg). Reviewer sprawdził ją ze źródłami Grafany 13.0.2. Przypadki brzegowe 9/10/59/60 s i 0,8/0,95.
- **Stary odczyt → kolor ostrzeżenia, na danych.** Licznik testowy w bazie testowej, wiek z zapytania kafelka przez API Grafany:
  - odczyt sprzed 2 s → zielony;
  - sprzed 30 s (i starszy sprzed 300 s – liczy się najnowszy) → **pomarańczowy**;
  - sprzed 120 s → **czerwony**;
  - sprzed 4000 s albo żadnego → NULL → **czerwony „brak odczytu od ponad 1 h”**;
  - strażnik: bez mapowania ten sam NULL byłby zielony.

`test_grafana_generator.py` – **odciski pulpitów etapu 2 bez podmiany.** Odcisk liczę po cofnięciu w kopii tylko trybu koloru i mapowania null:
- zgodność z odciskami sprzed k6c dowodzi, że zapytania, progi i reszta paneli się nie zmieniły;
- test pilnuje też dokładnej listy zmienionych kafelków (4 + mapowanie).

**Wyniki:**
- Pełny `tests/grafana` z panelami symulatora (`AIP_SLOW_PANELS=1`): **216 passed, 0 failed** (14 min 35 s).
- Przed W1 było 215 passed.
- Baza testowa bez restartu w obu przebiegach.
- Po drodze padł raz strażnik odcisku „Jakości”, bo zmiana trybu koloru była celowa. Zamiast podmieniać odcisk, przerobiłem test jak wyżej.

## 3. Reviewer

**Usterek blokujących brak.** Potwierdził w źródłach Grafany 13.0.2 (source mapy z kontenera):
- przy `color.mode = thresholds` stat barwi wg progów, w obu trybach `colorMode` (value i background);
- mapowanie z kolorem ma pierwszeństwo – na „Epizodach” przy symulatorze nadal działa „nie dotyczy”;
- żaden inny kafelek nie zmienił się niezamierzenie;
- fixture testu sprząta pewnie i nie zakłóca innych testów.

**Ważna W1** (brak odczytu > 1 h zielony) – poprawiona w k6c, opis wyżej.

**Drobne, niepoprawione:**
- **D1:** progi „Wieku” (10 / 60 s) są stałe. Opis kafelka odwołuje się do zmiennej „Dane uznane za stare po” (domyślnie 10 s), a progi Grafany nie przyjmują zmiennych. Propozycja na k7: dopisać w opisie „pomarańczowy od 10 s, czerwony od 60 s”. To zmiana treści, więc poza zakresem k6c.
- **D2:** po teście w `energy_1m` może zostać do ok. 1 min wiersz licznika testowego, do następnego odświeżenia agregatu. Bez wpływu: urządzenie jest usuwane z `devices`, a zmienne i flota filtrują po `devices`.
- **D3:** „Pokrycie” 0,9496 pokazuje się jako „95,0 %”, ale jest pomarańczowe, bo próg porównuje surową wartość. Kosmetyka, zostawiam.

## 4. Produkcja

- `git pull` 17:17:21. Grafana wczytała pulpity z provisioningu; sprawdzone przez API: 3 kafelki „Przeglądu” mają `thresholds`, a „Wiek” ma mapowanie.
- `prod_panels.py`: **480 zapytań, 0 błędów** (kafelki k6c 160–361 ms).
- Kontenery: 7 × healthy, bez restartów.
- **Pamięć Grafany – do decyzji architekta.**
  - Odczyt: `memory.peak` 512 MiB = limit; `memory.current` 509 MiB.
  - **Pamięć procesu (`anon`) to tylko 174 MiB.** Reszta to pamięć podręczna plików (`file` 321 MiB, z czego 233 MiB nieaktywne), którą jądro odzyskuje przy limicie.
  - `memory.events`: `max` 363 (odzyskiwanie przy limicie), `oom` 0, `oom_kill` 0, restartów 0.
  - Prawdopodobna przyczyna wzrostu pamięci podręcznej: reviewerzy k6b i k6c czytali przez `docker exec` duże pliki JS i source mapy z kontenera Grafany (diagnoza V1, reguła kolorów). Ta pamięć podręczna wlicza się do cgroup Grafany. Rano, przed tymi odczytami, szczyt wynosił 387 MiB.
  - Wniosek: `memory.peak` liczy także pamięć podręczną plików, więc nie nadaje się jako miara ryzyka. Proponuję mierzyć `anon` z `memory.stat` (dziś 174 / 512 MiB = 34 %) oraz `oom_kill`. Limitu 640 MiB nie proponuję: OOM nie było, a proces ma duży zapas.

## 5. Zrzuty do zrobienia

Folder `docs/images/etap5/`. Przed zrzutem Ctrl+F5, bo przeglądarka trzyma stary JSON pulpitu.

| Plik | Ustawienia | Co ma być widać |
|------|-----------|-----------------|
| `07-przeglad-kafelki-po-poprawce.png` | „Przegląd”, licznik **Finder 7M.24** (prawdziwy), zakres domyślny | „Epizody błędu licznika dziś” **pomarańczowy** (ok. 92 – przed k6c był zielony), „Wiek ostatniego odczytu” zielony (ok. 1 s), „Pokrycie danych od północy” zielony (ok. 99 %) |
| `08-jakosc-poza-pasmem-po-poprawce.png` | „Jakość energii”, Finder, ostatnie 24 h, zmienna **„Pasmo napięcia [± %]” = 1** (tylko w przeglądarce, nie zapisuj pulpitu) | „Poza pasmem U [min]” **pomarańczowy** przy liczbie > 0. Jeśli przy 1 % wyjdzie 0, ustaw 0,5. Przy ± 10 % jest 0 i zielony – tak ma być. |

Stanu „stary odczyt” (pomarańczowy / czerwony / „brak odczytu od ponad 1 h”) nie da się dziś pokazać na produkcji: wszystkie liczniki mają odczyt sprzed 1–2 s, a zatrzymywanie collectora tylko dla zrzutu odradzam. Ten stan pokrywa test na danych (sekcja 2). Naturalna okazja na zrzut to najbliższy planowany przestój toru danych.

Zgodnie z review k6b: stare zrzuty w Wordzie etapów 2–3 zostają; w Word v5 – notka w dzienniku zmian („k6c: kolory kafelków z progów; brak odczytu > 1 h na czerwono”).

## 6. Status

k6c gotowe do review architekta i zrzutów 07–08. Bez zmian w usługach, bazie i configu. Nie zaczynam k7.
