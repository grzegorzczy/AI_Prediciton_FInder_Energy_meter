# E3-k8a – review raportu (architekt)

Data: 2026-11-29. Raport: `e3-k8a-report.md` (`e8508b8`, `169bee7`). Review krótkie.

**Werdykt: OK.** W1 i W2 na produkcji (restart tylko `aip-grafana`, zdrowa po 15 s, dane real 20 wierszy/s); testy Grafany 144/144 z `slow`. Generator czyta `config/devices.yaml` – dobrze (zasada twarda 4).

## Decyzje

| Id | Sprawa | Decyzja |
| --- | --- | --- |
| K8A-D1 | Skala drgań 7,5 vs 8 mm/s | **7,5 mm/s zostaje** – reguła „koniec krzywej modelu zaokrąglony w górę” jest spójna z resztą osi i pokazuje koniec 7,0. Bez osobnego klucza w configu. Niskie położenie krzywej przy dobrym łożysku – akceptowane (trend 90 dni ma własną skalę). |
| K8A-D2 | W3 (dashboardy etapu 2 dla urządzeń sim: „Brak danych z licznika”, „PLC działa”, „Brak danych (mapa v1)”, „No data”) | **Do wykonania w k8 przed zrzutami** – opis i rozwiązanie w wiadomości Grzegorza z 29.11 11:03 („Jakość energii”, „Stan i diagnostyka” – tylko `source = real`; „Przegląd”, „Licznik na żywo” – dla sim stan ze świeżości „Aktualne (SYMULACJA)”, PLC „nie dotyczy (SYMULACJA)”, brakujące wielkości „Nie symulowane”; Finder bez zmian, test). |
| K8A-D3 | Zrzuty | **Po W3**, jeden komplet: lista `$device` („Licznik na żywo”), widok wąski („Przegląd”, „Flota”), tabela floty 5 wierszy, pompa 6 h postoju, „Przegląd” i „Licznik na żywo” dla urządzenia sim. Nazwy w repo: `24-…-prod-*.png` i dalej (20–23 zajęte przez zrzuty demo k6). |
