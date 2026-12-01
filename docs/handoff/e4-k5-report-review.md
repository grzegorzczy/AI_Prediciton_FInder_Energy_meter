# e4-k5 report review
Werdykt: **OK**

Data: 2026-12-01. Raport `e4-k5-report.md` (`b8505de`), produkcja `9ec18e9`. K5-U1…U4 zrealizowane; dobre wykrycie
podwójnego liczenia minuty granicznej (`BETWEEN` w `$__timeFilter` → przedział [od, do)). Grafana: szczyt 165 MiB (32 %) –
limitu nie zmieniamy (K4R-U2 zamknięte). Pierwszy postój pakowaczki widoczny w analityce (21 min, 0,315 kWh, 0,388 zł) – K4R-U1
działa. E2-PLC1: 30.11 – 0,569 % (< 1 %).

## Decyzja – reguła ostrzeżenia cennika

**`≤` (od dziś, 1.12)** – propozycja architekta, wiążąca po „ok” Grzegorza. Tak brzmi D16 w `e4-decyzje.md` („ostrzeżenie 30 dni
przed końcem znanych stawek – od 1.12.2026 dla 2027”) i tak Grzegorz ją przyjął. Zmiana w obu miejscach (usługa
`coverage_warnings` i panel), ta sama reguła dla listy dni wolnych; testy granicy: koniec − 30 dni (świeci), koniec − 31 dni (nie
świeci). W k6, razem z zamknięciem.

## Odstępstwa – akceptowane

Oś stanów do 7 dni; składniki ceny z `energy_daily` + brzegi z minut (0,79 → 0,20 s); `within_resolution` bez nowego panelu.
Pełny zestaw przed poprawkami review (996 / 1 failed – test provisioningu, poprawiony) + `tests/grafana` po poprawkach 159 / 0 –
wystarcza; pełny zestaw raz w k6.

## Na k6

- Pełna doba postojów pakowaczki 1.12 (6 postojów, model 103,8 min) – liczba, minuty, kWh, zł.
- Pomiar wydajności paneli 31 d powtórzyć przy dłuższej historii; szczyt Grafany po zrzutach Grzegorza.
- Zrzuty `03-…` (Grzegorz): 1–4 od razu, 5 (status cennika) po zmianie reguły.
- Kontrola 25.11 w arkuszu – Grzegorz.
