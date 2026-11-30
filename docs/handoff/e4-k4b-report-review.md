# e4-k4b report review
Werdykt: **OK**

Data: 2026-12-01. Raport `e4-k4b-report.md` (`3c495c1`), produkcja `e9e4f93`. Postoje pakowaczki (K4R-U1) od `waits_from`
2026-12-01, historia w bazie bez zmian (test), restart przed pierwszą zmianą z postojami (00:28 < 06:00). Pełny zestaw 970 passed,
0 failed.

- Odstępstwo `waits_per_8h: 3` zamiast „na zmianę” – **akceptowane**: daje 6 postojów w dzień roboczy i 3 w sobotę, zgodnie
  z intencją; dobrze, że wyłapał to test.
- Do k5 (pierwsza pozycja raportu): `idle_waste` pakowaczki 1.12 > 0 w `energy_state_1m` i `energy_daily` (liczba postojów,
  minuty, kWh, zł) oraz E2-PLC1 za 30.11.
- Od teraz wiadomości do Grzegorza, plany i raporty po polsku – dopisane w `CLAUDE.md` (sekcja „Sposób pracy”, decyzja Grzegorza
  1.12.2026). Do commitu razem z k5.
