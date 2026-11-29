# E3-k8a – raport (krótki): migracja 014, W1, W2, wdrożenie Grafany

Data: 2026-11-29. Plan: `e3-k8-plan.md` (`4f282c9`, „ok” Grzegorza: generator czyta `config/devices.yaml`, E3-O1 → etap 4).
Kroki 1–4 planu. Czasy w UTC. Bez `sudo`, `.env` nieczytany, smartWARE nietknięty, do PLC nic nie pisane.

## 1. Migracja 014 na produkcji (K7R-D1) – 09:54

`git pull --ff-only` → `4f282c9`, `docker compose up -d --build --no-deps migrate` (migracje są w obrazie `aip-migrate:local`,
samo `up -d migrate` uruchomiłoby stary obraz). Log: `applied 014_data_windows_k7.sql`, `1 applied, 13 already applied`.
`schema_migrations` = 14, `data_windows` = 19, `StartedAt` 6 kontenerów `aip-*` bez zmian, real 20 wierszy/s.

## 2–3. W1, W2 – `e8508b8`

- **Generator czyta `config/devices.yaml`** (`load_devices`: sekcje `devices` i `simulator.devices`; zasada 3). PyYAML –
  generator uruchamiany w obrazie `aip-pytest:local` (laptop bez PyYAML; notatka w `docs/grafana.md`).
- **W1:** wysokość „Liczniki floty” = `table_height(liczba liczników)` (nagłówek + wiersz po 36 px + 56 px tytułu, ta sama
  formuła co tabela „Wartości w oknie”): 5 liczników → `h` 7 → **8**; kolejne panele Floty niżej o 1.
- **W2:** `axisSoftMax` z modelu pompy, „ładna” wartość powyżej parametru (krok = pół rzędu wielkości): obroty **3 000**,
  prąd **25 A**, przepływ **45 m³/h**, drgania **7,5 mm/s** – **odstępstwo od 8 z przeglądu**: reguła daje 7,5 (nad
  `vibration_end_mm_s` 7,0, więc koniec krzywej widoczny). Jeśli ma być 8 – zmiana reguły albo osobny klucz skali w configu.
  `softMax` działa też w pracy: przy dobrym łożysku (ok. 1,1 mm/s) krzywa leży nisko na osi – skutek samego W2.
  Pompa bez modelu (prawdziwa, przyszłość) lub parametr ≤ 0 – bez skali, oś z danych.
- **W2, „Drgania – minuty pracy”:** `EXISTS` (jakakolwiek minuta pracy w zakresie) → przy samym postoju 0 wierszy i tekst
  **„Brak minut pracy w zakresie”** (`noValue`) zamiast pustej siatki; z minutami pracy wynik bez zmian.

## 4. Testy i wdrożenie Grafany

- `tests/grafana` z `AIP_SLOW_PANELS=1` na `aip-test`: **144 passed, 0 skipped** (13 min 27 s), w tym nowy test postoju
  (zakres samego postoju → 0 wierszy). Po uwagach reviewera `test_grafana_generator.py`: **37 passed**.
- Reviewer: 1 ważna – wolny test „każdy panel ma dane w 24 h” byłby czerwony od niedzieli 14:00 do poniedziałku 06:00
  (historia kończy się przy ładowaniu, ostatnie 24 h = postój) → panel dodany do `MAY_BE_EMPTY` z komentarzem; drobne:
  7,5 vs 8 (opisane wyżej), `nice_ceil` dla ≤ 0 (pomijane), notatka PyYAML, liczby całkowite w JSON (`3000`, nie `3000.0`) –
  poprawione. Bez uwag: zasada 3, liczenie liczników (= `devices.enabled` w bazie), formuła wysokości, koszt `EXISTS`.
- **Wdrożenie:** `git pull --ff-only` → `e8508b8`, `docker restart aip-grafana` 10:28:47, `healthy` 10:29:02 (15 s);
  pozostałe kontenery bez restartu, real 20 wierszy/s. Uwaga: restart zeruje `memory.peak` Grafany (szczyt k7: 367 MiB).

## 5. Zrzuty – do Grzegorza

1. „Licznik na żywo” – rozwinięta lista `$device` (dopisek „(SYMULACJA)” przy licznikach sim).
2. Widok wąski (telefon albo okno przeglądarki ok. 400 px) – „Przegląd” i „Flota”.
3. „Flota” – tabela „Liczniki floty”: 5 wierszy bez paska przewijania (W1).
4. „Pompa” przy postoju – zakres 6 h z samym postojem (np. dziś, niedziela): osie obrotów, prądu, przepływu w skali
   roboczej, „Drgania – minuty pracy” z tekstem „Brak minut pracy w zakresie” (W2).

Pliki: `docs/images/etap3/20-…-prod-*.png`. Dalej (po przeglądzie zrzutów): pełny zestaw testów, reviewer, `etap-3.md`, raport k8.
