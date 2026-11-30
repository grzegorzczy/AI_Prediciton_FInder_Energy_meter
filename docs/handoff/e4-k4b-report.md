# E4-k4b – raport (krótki): pakowaczka czeka na produkt (K4R-U1)

Data: 2026-12-01 (wdrożenie ok. 00:28 czasu lokalnego). Plan `e4-k4b-plan.md` („ok” Grzegorza). Produkcja: `432a602` → **`e9e4f93`**.
Restart tylko symulatora; dane real bez przerwy. Czasy UTC, chyba że „lokalnie”.

## Co powstało (`32acf85`)

- **Model `continuous` – postoje w oczekiwaniu na produkt** (opcjonalne parametry, wszystkie albo żaden): moc `p_idle_kw`
  (0,9 kW) w czasie pracy; zmiana dzielona na równe odcinki, w każdym jeden postój o długości 10–25 min w powtarzalnym miejscu
  (ziarno, urządzenie, początek zmiany); przerwa ma pierwszeństwo; dni wolne – bez postojów.
- **Odstępstwo od planu:** parametr **`waits_per_8h: 3`** zamiast `waits_per_shift`. Kalendarz symulatora ma jeden blok 06–22
  (nie dwie zmiany I/II jak `site.yaml`), więc „3 na zmianę” dawało 3 na dobę. Teraz liczba postojów = 3 na każde 8 h zmiany:
  **6 w dzień roboczy, 3 w sobotę** – tak jak w intencji planu (wykrył to test).
- **`waits_from: "2026-12-01"`** – postoje tylko w zmianach od tej doby; cała historia w bazie bez zmian (test: przed tą datą
  moc modelu identyczna jak bez parametrów). Warunek wdrożenia (review): restart przed pierwszą zmianą z postojami
  (1.12 06:00 lokalnie) – spełniony (00:28). Między północą a 06:00 nie ma zmiany, więc licznik energii jest spójny.
- **Walidacja:** komplet parametrów, `schedule: shifts`, `waits_per_8h` całkowite 1–10, `wait_min ≤ wait_max`, postój najwyżej
  połowa odcinka zmiany, data dokładnie `YYYY-MM-DD`.
- Progi analityki pakowaczki bez zmian (0,9 kW między 500 a 1 800 W).

## Testy

`tests/simulator/test_sim_waits_e4.py`: historia bez zmian (14.11, 25.11, 30.11), 2.12 – postoje w dwóch blokach 8 h, sobota 5.12 –
jeden, niedziela – brak; długości ≤ 25 min; powtarzalność; 10 błędów configu; **analityka na modelu**: minuty 2.12 → `idle_waste`
≈ suma postojów (wszystkie w pracy, idle, koszt > 0). Pełny zestaw z `slow`: **970 passed, 6 skipped, 0 failed** (41 min 53 s);
po poprawkach review: 62 passed (waits, config symulatora); `tests/db` okien z 017: 21 passed.

Reviewer: bez blokujących. Ważna: data `waits_from` wpisana na stałe – restart musi być przed pierwszą zmianą z postojami
(spełnione, opisane wyżej). Drobne poprawione: walidacja długości wobec odcinka, ścisły format daty, docstring, przypadki testów.
Uwaga reviewera do testu rozmieszczenia (przy innym ziarnie postój może w całości wpaść w przerwę albo dwa sąsiednie skleić się
w > 25 min) – test deterministyczny przechodzi na danych z configu; przy zmianie ziarna do przeglądu.

## Wdrożenie

| Krok | Wynik |
| --- | --- |
| `git pull`, `docker compose config -q` | OK |
| restart symulatora 23:27:45 | healthy; **start 56,3 s** (przeliczenie pamięci sum – nowe parametry), **luka sim 58 s** (23:27:47–23:28:45); real 20,0/s bez przerwy |
| `--fill-gaps` | liczniki 16 → **0** (5 760 wiadomości), pompa 1 → **0**; potem real 20,0 / sim 29,0 wierszy/s |
| migracja 017 | okno `sim_backfill` (praca narzędzia 23:29:09–23:29:23, adnotacja); 17 migracji, 22 okna |
| analityka | liczy dalej (605 minut / 0,7 s); wszystkie 7 kontenerów healthy |

**Do sprawdzenia po 1.12 06:00 lokalnie** (pierwsza zmiana z postojami – dziś w nocy niemożliwe): `idle_waste` pakowaczki
w `energy_state_1m` i `energy_daily.idle_waste_*` > 0. Sprawdzę na początku k5 (pierwszy wynik w raporcie k5).

## E2-PLC1

30.11 (ostatnia pełna doba) – podam w raporcie k5 razem z kontrolą postojów.

## Dalej

k5 – Grafana „Koszty i stany” (plan k5 krótko przed kodem). Czekam na review i „ok”.
