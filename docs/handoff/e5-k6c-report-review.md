# E5-k6c – review raportu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k6c-report.md` (`3423593`), produkcja `24657c1`.

**Werdykt: OK – warunkowo, do zrzutów 07 i 08.** Poprawka w jednym miejscu generatora, zapytania i progi bez zmian (dowód: test cofa w kopii tylko kolor i porównuje z odciskami sprzed k6c – dobre rozwiązanie zamiast podmiany odcisków). `tests/grafana` 216 / 0. Napis „brak odczytu od ponad 1 h” na czerwono – przyjęty: to wskaźnik toru danych, nie stanu maszyny, więc czerwień jest tu właściwa (oś stanów maszyn nadal: brak danych = szary).

## Decyzja: miara pamięci kontenerów
- **Przyjęte: kryterium = pamięć anonimowa procesu (`memory.stat` → `anon`) ≤ 80 % limitu oraz `memory.events` → `oom_kill` = 0.** `memory.peak` zostaje w raportach informacyjnie. Uzasadnienie: `memory.peak` w cgroup v2 liczy też pamięć podręczną plików, którą jądro zwalnia przy limicie; o zabiciu procesu decyduje pamięć anonimowa. Dotyczy wszystkich kontenerów od teraz (zasada twarda 3 – „zmierzone zużycie”).
- Grafana: anon 174 MiB (34 %), `oom_kill` 0 – limit 512 MiB bez zmian.
- **K6c-U1** Nie czytać dużych plików przez kontener Grafany (`docker exec … cat`) – czytać z hosta (`./grafana/…` jest montowane z repo). To zanieczyszcza miarę i zabiera pamięć podręczną pulpitom.

## Obserwacja (bez zmian teraz)
- **K6c-U2** „Epizody błędu licznika dziś” dla Findera = 92 → stale pomarańczowy przy chronicznym E2-PLC1. Wskaźnik, który świeci zawsze, przestaje ostrzegać. Do rozważenia w etapie 7 (diagnoza RS485): próg kafelka zgodny z decyzją E2-PLC1 (udział doby, 1 %) zamiast liczby epizodów > 0.

## Zrzuty
- 07 – „Przegląd”, Finder: „Epizody błędu” pomarańczowy, „Wiek” i „Pokrycie” zielone. 08 – „Jakość energii”, pasmo ± 1 % (albo 0,5 %) tylko w przeglądarce: „Poza pasmem U [min]” pomarańczowy przy wartości > 0.
- Przypadku „stary odczyt” nie fotografujemy – wystarcza test (bez zatrzymywania collectora).
- Nadal potrzebne zrzuty k6b: 03 i 04 (do 23:55 2.12), 01, 02, 05.
