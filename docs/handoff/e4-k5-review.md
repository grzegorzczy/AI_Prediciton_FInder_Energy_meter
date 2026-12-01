# e4-k5 review (plan)
Werdykt: **OK Z UWAGAMI**

Data: 2026-12-01. Plan `e4-k5-plan.md` (`3fe16c5`). Zakres zgodny z D15, D16, K0-U5…U7, K0-D3, K4R-U2; Grafana tylko czyta
(`app_reader`), bez zmian w bazie i usługach. Kolejność „najpierw postoje pakowaczki i E2-PLC1” – dobrze.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| K5-U1 | Rozbicie „wg stref” i „wg zmian” dla 7 dni / miesiąca – `energy_daily` ma składniki ceny, ale nie strefy ani zmiany, więc te panele i tak muszą czytać `energy_state_1m` (miesiąc: ok. 31 × 1 440 × 5 wierszy) | Zapytanie z filtrem czasu na `bucket` (wykluczanie chunków), pomiar < 1 s także dla „ten miesiąc” w teście; jeśli nie zmieści się – panel stref / zmian z zakresem najwyżej 7 dni i opis w panelu |
| K5-U2 | „Dziś”, „wczoraj”, „ten miesiąc” muszą być dobami lokalnymi (`Europe/Warsaw`), nie UTC – inaczej kafelki nie zgodzą się z `energy_daily` (doba lokalna) | Granice doby w SQL w strefie `Europe/Warsaw` (jak `energy_daily`); test zgodności „wczoraj” = `energy_daily` obejmuje sprawdzenie granic; dodatkowo przypadek doby 25 h (dane syntetyczne) |
| K5-U3 | Suma floty łączy licznik real i liczniki sim | W tytule lub opisie kafelka floty: „flota (real + symulacja)”; kafelki na urządzenie bez zmian |
| K5-U4 | Status cennika: od 1.12 działa ostrzeżenie D16 (stawki dystrybucji i jakościowej do 31.12.2026) | Panel ma je pokazać już teraz (żółty, „stawki 2027 niepotwierdzone – uzupełnić po decyzji URE”); zrzut tego panelu do dokumentacji |

## Zrzuty (Grzegorz, po wdrożeniu)

`docs/images/etap4/03-…`: koszty dziś, 7 dni, oś stanów pakowaczki z postojami (1.12), panel błędów Findera z linią 1 %, status
cennika z ostrzeżeniem D16.

## Otwarte

Kontrola 25.11 w arkuszu – Grzegorz policzy sam (decyzja 1.12); do tego czasu kryterium etapu potwierdzone dwoma niezależnymi
przeliczeniami (Claude Code: aplikacja vs CSV; architekt: CSV × ceny) – 504,3412 zł.
