# E4-k4b – plan (krótki): pakowaczka czeka na produkt (bieg jałowy w czasie pracy) – K4R-U1

Data: 2026-11-30. Podstawa: `e4-k4-report-review.md` K4R-U1 (decyzja Grzegorza: tak, krok k4b przed k5). Cel: w danych demo
pojawia się strata biegu jałowego (D7), żeby panel „bieg jałowy” w k5 miał treść. Historia w bazie bez zmian.

## Co i jak

Model `continuous` (pakowaczka) dostaje **opcjonalne postoje w oczekiwaniu na produkt**: w czasie pracy (`work`, nie w przerwie)
moc spada do `p_idle_kw` (0,9 kW – maszyna włączona, taśma stoi), potem wraca do pracy.

| Parametr (blok `model` pakowaczki) | Wartość | Znaczenie |
| --- | --- | --- |
| `waits_per_shift` | 3 | liczba postojów na zmianę (pn–pt zmiany I i II, sobota I) |
| `wait_min_minutes`, `wait_max_minutes` | 10, 25 | długość postoju – losowa, powtarzalna (ziarno, urządzenie, początek zmiany) |
| `waits_from` | data wdrożenia + 1 doba (np. `"2026-12-01"`), lokalnie | **postoje tylko w zmianach od tej daty** – wcześniejsze doby (cała historia w bazie i pamięć sum dobowych) bez zmian |

Rozmieszczenie: zmiana dzielona na `waits_per_shift` równych odcinków, w każdym jeden postój w losowym miejscu (bez nakładania);
postój przecinający przerwę – przerwa ma pierwszeństwo (jak dziś). Determinizm jak w całym modelu: f(czas, ziarno, config).
Bez parametrów (pozostałe liczniki, stare configi) – zachowanie bez zmian. Parametry symulacji, nie dane maszyny (komentarz w
`devices.yaml` jak dotąd). Progi analityki pakowaczki bez zmian (idle 0,9 kW leży między 500 a 1 800 W).

Oczekiwany efekt: ok. 3 × 17,5 min ≈ 50 min idle w pracy na zmianę → `idle_waste` (ciągi > 5 min, w całości – D7), w zł ok.
0,9 kW × 0,8 h × ok. 1,1 zł/kWh ≈ 0,8 zł na zmianę; pakowaczka wykona mniej pracy (moc pracy w tym czasie nie jest pobierana).

## Kroki

| # | Co | Pliki | Kontrola |
| --- | --- | --- | --- |
| 1 | Model i walidacja: opcjonalne parametry (wszystkie trzy liczby razem albo żaden; `wait_min ≤ wait_max`, postoje mieszczą się w odcinku zmiany; `waits_from` data); klucz pamięci sum dobowych obejmuje nowe parametry (zmiana = przeliczenie przy starcie, jak w k4) | `services/simulator/src/simulator/{meters,config}.py`, `config/devices.yaml` | testy: bez parametrów – próbki identyczne jak dziś; przed `waits_from` – identyczne; od `waits_from` – 3 postoje na zmianę, długości 10–25 min, moc `p_idle_kw`, nie w przerwach, powtarzalne; błędy configu |
| 2 | Analityka na modelu: minuty dnia z postojami → `idle_waste` ≈ suma postojów (ciągi > 5 min), koszt straty > 0 | `tests/analytics/…` | test |
| 3 | Testy symulatora i analityki na `aip-test`, **pełny zestaw raz**; reviewer (zmiana symulatora i migracja okna) | – | 0 failed |
| 4 | Wdrożenie: `git pull`, restart **tylko symulatora** (start z przeliczeniem pamięci sum ok. 55 s, luka sim) → `--fill-gaps` (cel 0), migracja **017** `data_windows` (`sim_backfill` – adnotacja; dane real bez przerwy), kontrola: real 20 / sim 29 wierszy/s, analityka liczy dalej | `db/migrations/017_…sql` | od `waits_from`: w `energy_state_1m` pakowaczki pojawia się `idle_waste`, `energy_daily.idle_waste_*` > 0 |
| 5 | Raport `e4-k4b-report.md`, stop | – | – |

`waits_from` ustawiam w commicie wdrożenia na następną dobę lokalną po dniu wdrożenia – historia i doba bieżąca bez zmian.
Ryzyko: brak (tor danych real nietknięty; restart tylko symulatora z tą samą luką co w k4 i `--fill-gaps`).
Zrzut z k4 (K4R-U3, „Przegląd” 30.11 18:10–18:20 lokalnie) – osobno od Grzegorza, do `docs/images/etap4/`.
