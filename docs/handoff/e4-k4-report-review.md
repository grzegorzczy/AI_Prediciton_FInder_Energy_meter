# e4-k4 report review
Werdykt: **OK** (kryterium etapu po stronie aplikacji spełnione; czeka na arkusz Grzegorza i zrzut)

Data: 2026-11-30. Raport `e4-k4-report.md` (`db6e6f9`), produkcja `432a602`. Bez kryterium zatrzymania, bez powrotu.

## Kryterium „gotowe, gdy” – sprawdzenie architekta

Niezależne przeliczenie CSV `e4-k4-kontrola-2026-11-25.csv` (120 wierszy) × ceny godzin z `e4-decyzje.md`:

| Urządzenie | kWh | zł |
| --- | --- | --- |
| finder_7m24_1 | 0,1686 | 0,1774 |
| sim_chlodnia | 142,1450 | 152,9896 |
| sim_mieszalnik | 65,1693 | 74,4862 |
| sim_pakowaczka | 49,8677 | 56,8322 |
| sim_pasteryzator | 192,3183 | 219,8557 |
| **flota** | **449,6689** | **504,3412** |

= wartości aplikacji z raportu. Brakuje jeszcze części ręcznej (Grzegorz, arkusz) – po niej kryterium zamknięte.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| K4R-U1 | Strata biegu jałowego w całej historii = 0 min (modele sim mają idle tylko w przerwach i pauzach < 5 min). Panel „bieg jałowy” w k5 pokaże same zera – kluczowa liczba demo (wzór Vexeren) bez treści | **Do decyzji Grzegorza:** mała zmiana modelu symulatora – np. pakowaczka czeka na produkt 10–25 min kilka razy na zmianę (idle 0,9 kW), z datą `valid_from` = dzień wdrożenia (historia w bazie bez zmian, determinizm od tej daty). Osobny krok k4b przed k5 albo w k5. Alternatywa: zostawić 0 i opisać w panelu |
| K4R-U2 | Grafana: szczyt 390 / 512 MiB (76 %), k5 dokłada panele | W k5: pomiar szczytu Grafany przy pierwszym otwarciu nowego dashboardu; > 80 % (K7B-D3) = propozycja limitu 640 MiB z nową sumą budżetu do decyzji |
| K4R-U3 | Zrzut „Przegląd” z adnotacją `deploy` | Zakres w czasie lokalnym: **30.11 18:10–18:20** (raport podaje UTC 17:10–17:20). Do `docs/images/etap4/` |

## Liczby do dokumentacji

Luka real 3,2 s (collector), ingest bez luki, start symulatora 54,2 s (luka sim 56 s, `--fill-gaps` → 0). Pierwszy przebieg
analityki: 106 362 minuty / 76 dób w 71,8 s; `memory.peak` 36 MiB (28 %); health maks. 56 s. Pamięć anonimowa `aip-*` ok. 250 MiB,
host 1,6 / 15,7 GB. Baza 1 535 → 1 661 MB. Histereza (D4) niepotrzebna. E2-PLC1: 29.11 – 0,417 %, 25.11 – 0,39 %.
