# E5-k0 – review planu (architekt)

Data: 2026-12-01. Dotyczy: `e5-k0-plan.md`, `e5-pomiary-wstepne.md` (commit `13cf7bd`).

**Werdykt: plan zatwierdzony z uwagami K0-U1…U5.** Po „ok” Grzegorza i decyzjach P5 / D9 startuje k1.

## Pomiary – przyjęte
Dane zgodne z modelem (drgania co do 0,01 mm/s), D3 działa, trend wskazuje 13–14.12, Alarm z trendu od 30.11 – kryterium wstępnie spełnione. Wyjaśnienie temperatury (τ 25 min) przyjęte.

## Odpowiedzi na pytania z planu
1. **`trend_daily`** – tak. Dopisz do listy tabel w CLAUDE.md (jak `energy_state_1m`) i do `docs/data-model.md`.
2. **`anomaly_scores` co minutę** – tak, popraw `data-model.md`.
3. **IF bez pliku, nauka przy starcie** – tak. Warunek: patrz K0-U4.
4. **Cechy z mediany kroczącej 15 min** – tak. Ta sama transformacja przy nauce i ocenie (nauka też na medianie 15 min); okno liczone tylko z minut do oceny, nie przechodzi przez postój ani przez 30 min rozgrzewania.
5. **Minimalna szerokość przedziału** – rekomendacja: tak, **± max(10 % liczby dni, 1 doba)**, gdy bootstrap daje węższy. W `details` pole `interval_floor_applied: true`, w Grafanie dopisek „przedział poszerzony do minimum”. Uczciwiej niż ±0,2 doby. **Decyzja Grzegorza.**
6. **Temperatura z mediany 15 min pracy** – tak (zgodnie z D6).
7. **Zdarzenia z datą z przebiegu wstecznego** – tak, ale z `details.source = 'replay'` dla zdarzeń otwartych przez przebieg wsteczny, żeby na pulpicie „Alarmy” było jasne, że nie powstały na żywo.

## Uwagi
- **K0-U1 Eskalacja w jednym zdarzeniu.** Indeks unikalny „urządzenie × rodzaj” oznacza, że drgania 1,8 → 4,5 to jedno zdarzenie `vibration`. Ustal w k3 i przetestuj: poziom może tylko rosnąć w trakcie zdarzenia (`severity` = najwyższy osiągnięty), przejścia zapisywane w `details.transitions` (czas, poziom, wartość); zamknięcie z histerezą względem **progu ostrzeżenia** (< 90 % × 1,8 przez 60 min pracy). Test: eskalacja warning → critical bez nowego wiersza.
- **K0-U2 Zamykanie zdarzenia z trendu.** Histereza „< 90 % progu” nie pasuje do liczby dni. Propozycja: Alarm z trendu zamyka się, gdy dolna granica > 14 / 0,9 ≈ **15,5 dnia przez 2 kolejne obliczenia dobowe**, albo przy „brak trendu” przez 2 doby; ostrzeżenie z trendu analogicznie (górna granica > 33 dni). Gdy otworzy się Alarm krytyczny z drgań, zdarzenie z trendu zamyka się z `details.close_reason = 'threshold_exceeded'` (prognoza do 4,5 mm/s straciła sens); faktyczną datę przekroczenia vs prognozę zapisz w raporcie k7. Progi zamknięcia w configu.
- **K0-U3 Dni kalendarzowe.** Liczba dni do progu jest kalendarzowa (przekroczenie możliwe tylko w pracy). W `message` i na pulpicie: „szacowana liczba dni (kalendarzowych) do przekroczenia progu”. Bez korekty o weekendy w tym etapie.
- **K0-U4 Dostępność okna nauki.** `pump_1m` ma retencję 1 rok – po 5.09.2027 okno nauki zniknie, a model bez pliku nie da się odtworzyć. W k4: gdy okno nauki niepełne (< 90 % oczekiwanych minut) → IF wyłączony, zdarzenie `data` / log „brak danych do nauki modelu”, usługa działa dalej (progi i trend bez zmian). Test syntetyczny. Docelowo i tak ponowna nauka po wymianie łożyska (D12).
- **K0-U5 Przebieg wsteczny a pamięć.** `condition-replay` od 5.09 czyta dużo minut – porcjami (np. po dobie), żeby szczyt nie przekroczył pomiaru 135 MiB. W raporcie k5 podaj `memory.peak` osobno dla pętli i dla przebiegu wstecznego.

## Zasoby (D9) – decyzja Grzegorza
Rekomendacja: **`aip-analytics` 128 → 256 MiB** (szczyt 135–190 MiB, czyli 53–74 % limitu; suma 2 816 MiB, host ma duży zapas). Zmiana w k4, restart tylko `aip-analytics`.

## Do Grzegorza
- „ok” dla planu,
- P5: minimalny przedział ± max(10 %, 1 doba) – tak / nie,
- D9: 256 MiB – tak / nie.
