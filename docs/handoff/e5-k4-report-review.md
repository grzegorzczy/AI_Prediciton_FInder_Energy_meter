# E5-k4 – review raportu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k4-report.md` (`6985a8d`).

**Werdykt: OK.** Usługa zgodna z planem, D8, D9, D10 i uwagami K0-U4/U5, K1R-U3, K2R-U1, K2R-U3, K3R-U1…U4. Pełny zestaw **1157 passed, 6 skipped (perf), 0 failed** po poprawkach reviewera – K3R-U2 zamknięte. Najmocniejszy test: przebiegi co 97 min = jeden przebieg (identyczny zapis). B1 (przerwany replay) i W1–W4 poprawione z testami. Po „ok” Grzegorza – k5, **najpierw plan**.

## Decyzje
- **`condition_state` poza listą tabel w CLAUDE.md – tak** (techniczna, jak `data_windows`); opis w `docs/data-model.md` wystarczy.
- **D10 reviewera – brak `--to`, replay zawsze do teraz:** przyjęte (odstępstwo od planu k0 uzasadnione – scalanie stanu końca zakresu z pętlą to ryzyko bez zysku dla kryterium).
- **D3 reviewera – health „pętla żyje” mimo trwałego błędu oceny:** przyjęte na etap 5; do listy etapu 6/7 (alarm techniczny).
- **Znane ograniczenie `plc_offline` przy spóźnionych danych:** przyjęte, opis w `docs/ops` wystarczy.
- **Sekcja 7 (IF nie ekstrapoluje jednej cechy):** trafna obserwacja, zgodna z K3R-U3. Do dokumentacji etapu (k7) i do etapu 7 jako argument przy wyborze metody dla prawdziwych czujników.

## k5 – warunki (dotyka produkcji)
- **K4R-U1 Najpierw `e5-k5-plan.md`, stop na review i „ok” Grzegorza** – jak k4 etapu 4. Plan zawiera:
  - okno czasowe poza pracą pompy i polecenia w kolejności (pull, migracja 019, build, restart `analytics` + `simulator`, `--fill-gaps`, `data_windows`);
  - **kryteria zatrzymania** (np. migracja z błędem, `ConfigError` po starcie, `memory.peak` > 80 % limitu, restart w pętli) i **powrót**: obraz `aip-analytics:local` z `d9b7971` zachowany pod tagiem kopii przed buildem, `git checkout d9b7971` + stary obraz; 019 tylko dodaje obiekty – przy powrocie zostaje (stary kod jej nie używa);
  - kolejność sprawdzeń po starcie: energia liczy dalej (`energy_state_1m` przyrasta), symulator publikuje, nadrabianie historii kończy się, potem pętla.
- **K4R-U2 Raport k5:** tabela kryterium (pkt 1) z produkcji vs k3 (20.10 / 19.11 / 29.11 / prognoza), `memory.peak` osobno nadrabianie i pętla, czas nadrabiania, zdarzenia otwarte „dziś”, wersja configu energii niezmieniona (`3953965bf19a6a1b`), luka symulatora i wynik `--fill-gaps`.
- Zrzuty GUI (Grafana) w k6 – w k5 wystarczą wyniki konsolowe.
