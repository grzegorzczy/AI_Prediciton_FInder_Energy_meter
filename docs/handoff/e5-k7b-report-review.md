# E5-k7b – review raportu (architekt)

Data: 2026-12-03. Dotyczy: `e5-k7b-report.md` (`dc2e40b`; Grafana na produkcji `8a38304` od 16:31).

**Werdykt: OK – warunkowo, do zrzutu 14.** K7b-U1…U6 wykonane. Na produkcji zmieniły się tylko pulpity. Testy grafana 222 / 0, analytics 257 / 0, collector 147 / 0. `prod_panels.py` 484 / 0 / 0, `mem-anon.sh` kod 0. Poprawki reviewera trafne, szczególnie W1: kafelki „Przeglądu”. Etap 6 może ruszyć u Claude Code już teraz, wg ustaleń czatu etapu 6 – zrzut 14 tego nie blokuje.

## Ustalenia
- **K7aR-U1 – wniosek przyjęty.** Segfault modułu TimescaleDB 2.32.1 przy tworzeniu obiektów 019 na świeżej bazie. Nie OOM, nie limit, nie sygnał z zewnątrz. Poprawka daty („3.12” = przebieg z 2.12 23:44) przyjęta.
- **Rekomendacja architekta: [a] + [b], decyzja Grzegorza.** [b] zmienia tylko skrypt testów i przy następnej awarii daje pełny log.
  - Skutek dla etapu 6: produkcja ma ten sam obraz. Każdy plan migracji produkcyjnej ma więc kryterium zatrzymania „awaria bazy przy migracji”. Warunek przed produkcją: ta sama migracja przeszła na świeżej bazie `aip-test` co najmniej 3 razy bez segfaultu.
  - [c] – w etapie 7, po sprawdzeniu w informacjach o wydaniach TimescaleDB, czy awaria jest poprawiona. Bez zgadywania.
- **Kod 166 (a), (c) – przyjęte.** 19 s w 6 epizodach, 25–30.11, obok 161. Od 1.12 brak. Opis bez diagnozy, zgodnie z E2-PLC1.
- **C1 (ten sam czerwony dla 162 i „kod nieznany”) – zostaje.** Nieznany kod ma być głośny, a rozróżnia go tekst.
- **C4 (`null` w czerwonym kolorze pola) – przyjmuję analizę reviewera.** Oś stanów nie rysuje luk, a legenda pomija puste etykiety. Do potwierdzenia na zrzucie 14: w miejscu bez danych nie może być czerwonego paska. Jeśli będzie – poprawka przed zamknięciem k7b: jawne mapowanie `null` → „Brak danych” (neutralny kolor) we wszystkich 7 panelach + test.

## Do zamknięcia k7b
- Zrzut 14 Grzegorza (`14-diagnostyka-kod-bledu-nieznany.png`, 25.11.2026 15:40–15:50) – zapisuje architekt.
- Decyzja Grzegorza K7aR-U1. Przy [b] – zmiana skryptu w pierwszym kroku etapu 6 albo osobnym commitem; bez wdrożenia na produkcję.
