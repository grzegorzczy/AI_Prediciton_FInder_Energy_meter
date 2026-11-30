# e4-k1 report review
Werdykt: **OK**

Data: 2026-11-30. Raport `e4-k1-report.md` (`18a8992`). Zakres zgodny z planem i review k0; taryfa potwierdzona w tekście TD 2026
(str. 12, 43, 44) i komunikacie o jakościowej od 1.02.2026 – bez zgadywania. B1 reviewera poprawiona, pełny przebieg 605 / 0 failed.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| K1R-U1 | Błąd `test_ingest_e2e` (wyścig ręcznego `refresh` w migracjach 002/007/009 z zadaniem polityki na świeżej bazie) – niestabilny test zostanie z nami przy każdym pełnym przebiegu | Starych migracji nie ruszamy (sumy kontrolne). W k2: migracja 015 bez ręcznego `refresh` po polityce **oraz** w harnessie testów jedno ponowienie `migrate` przy błędzie „concurrent refresh” (tylko `aip-test`), żeby pełny przebieg był powtarzalny |
| K1R-U2 | Pierwszy start symulatora po k4 przelicza sumy dobowe od kotwicy | W planie k4: zmierzyć czas startu i lukę sim na żywo, okno `deploy` obejmuje restart symulatora, `--fill-gaps` dla luki, potwierdzić 29 wierszy/s sim |
| K1R-U3 | Grafana (3000) widoczna w całym tailnecie | Akceptowane (tylko urządzenia Grzegorza). Do utwardzenia w etapie 7 razem z logowaniem hasłem przez SSH – jedna pozycja w `docs/decisions.md` (k6) |

## Potwierdzone liczby (do dokumentacji)

IPC bez przerwy od 28.11 (`uptime` 1 d 10:47); przerwa 29.11 wieczorem = droga dostępu laptopa, dane real 121/121 minut – bez okna
`data_windows`. `tailscaled` 20 MiB. E2-PLC1: 29.11 – 360 s = 0,417 % doby (< 1 %).

## Decyzja

k2 (migracja 015) – można zaczynać po „ok” Grzegorza, z K1R-U1.
