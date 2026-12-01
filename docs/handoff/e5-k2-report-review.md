# E5-k2 – review raportu (architekt)

Data: 2026-12-01. Dotyczy: `e5-k2-report.md`, `019_condition.sql` (`5e8f1ae`).

**Werdykt: OK Z UWAGAMI.** Schemat zgodny z planem, odpowiedziami 1–7, K0-U1, K0-U4 i K1R-U4. Mocne strony: kategoria `data` związana z `kind` przez CHECK (błąd komunikacji nie może być `machine`), FK wyniku do modelu, nazwane CHECK-i testowane po nazwie, test readera po zdjęciu bariery read-only. K1R-U1 i K1R-U5 zamknięte. Po „ok” Grzegorza – k3.

## Decyzje
- **`anomaly_models` w CLAUDE.md – tak** (była w planie k0 i wynika z odpowiedzi 3; potwierdza Grzegorz).
- **W1 – wariant (a): przyjęty z warunkami (K2R-U1).**
- Pełny zestaw po migracji w k4 – przyjęte wyjątkowo: 019 tylko dodaje obiekty, a pełny zestaw sprzed migracji przeszedł (1060/0). W k4 pełny zestaw obowiązkowo.

## Uwagi
- **K2R-U1 Przebieg wsteczny nie może kasować historii na żywo (k4).** Wariant (a) usuwa wiersze zakresu obu pochodzeń. W k5 przed startem pętli to bezpieczne, ale replay uruchomimy jeszcze (k7, D12, po zmianie progów) – wtedy skasowałby zdarzenia `live`, a od etapu 6/7 także potwierdzenia.
  - `condition-replay` domyślnie odmawia, gdy w zakresie są wiersze `source = 'live'`; nadpisanie tylko jawną flagą (np. `--overwrite-live`), z liczbą usuwanych wierszy w logu;
  - zawsze odmawia, gdy w zakresie jest zdarzenie z `acknowledged_at`;
  - przejęcie przez pętlę: zdarzenie otwarte przez replay „do dziś” pętla aktualizuje i zamyka, bez drugiego wiersza (`source` zostaje `replay` = pochodzenie otwarcia);
  - testy na oba przypadki.
- **K2R-U2 Dolna granica ≥ 0 (k3).** Przy szacunku < 1 doby przedział minimalny (± 1 doba) daje ujemną dolną granicę. Przytnij do 0 w k3 (test); CHECK `days_lower >= 0` dopisz do 019, póki nie jest na produkcji (`aip-test` odtworzyć w k4), albo w migracji 020 – Twój wybór, opisz w raporcie.
- **K2R-U3 Odświeżanie `pump_1m` w kodzie usługi (k4).** Wyścig z zadaniami TimescaleDB trafił w test. Jeśli `analytics` lub `condition-replay` sam odświeża agregat pompy, potrzebuje tego samego ponawiania; jeśli nie odświeża – jedno zdanie w raporcie k4.
- **K2R-U4 Domknięcie przedziału do wyniku (W2, k3)** – przyjęte; w `details` / `trend_daily` zaznacz, że domknięto (jak `interval_floor_applied`), żeby wykres nie udawał bootstrapu.
