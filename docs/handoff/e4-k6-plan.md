# E4-k6 – plan (krótki): zamknięcie etapu 4

Data: 2026-12-01. Podstawa: `e4-k0-plan.md` (wiersz k6), `e4-k5-report-review.md` (decyzja `≤`, lista „Na k6”), K6-U4, K0-D3.

## 1. Pomiary na początku k6 (pierwsza pozycja raportu)

- **Postoje pakowaczki 1.12:** pełna doba (zamknięta o północy). Liczba postojów, minuty, kWh i zł z `energy_state_1m` i `energy_daily` wobec modelu (6 postojów, 103,8 min).
- **E2-PLC1:** udział `meter_error_s` Findera za 1.12 (i kolejne pełne doby).
- **Wydajność paneli 31 d** na produkcji przy dłuższej historii.
- **Szczyt pamięci Grafany** po zrzutach Grzegorza.

## 2. Reguła ostrzeżenia `≤` (D16, decyzja Grzegorza)

- Zmiana w dwóch miejscach:
  - `services/analytics/src/analytics/tariff.py` (`coverage_warnings`): `koniec ≤ dziś + 30` dla stawek i listy dni wolnych;
  - panel `grafana/generate.py`: status cennika i kalendarz dni wolnych.
- Testy granicy w obu miejscach (usługa i panel, przez API Grafany):
  - koniec − 30 dni → świeci;
  - koniec − 31 dni → nie świeci.
- Wdrożenie: restart `aip-analytics` i `aip-grafana`, `recompute` niepotrzebny (zmienia się tylko ostrzeżenie, nie ceny).
- Po wdrożeniu panel od razu żółty, a w logu analityki pojawi się WARNING o stawkach 2027 – sprawdzę jedno i drugie. Wtedy zrzut 5 Grzegorza.

## 3. Usunięcie wolnych widoków (K6-U4) – migracja 018

- **Usuwane widoki:** `energy_1m_calc` i `reactive_1h_calc`. Zastępują je funkcje `energy_1m_calc_range` i `reactive_1h_calc_range` z 015.
- **Sprawdzenie przed usunięciem:**
  - nic produkcyjnego ich nie używa (dashboardy, usługi, `ops/`) – na produkcji przez `pg_depend` (zależne widoki) i grep w repo;
  - w `pg_stat_statements` (jeśli włączone) – czy ktoś je odpytywał.
- **Migracja:** `DROP VIEW` **bez `CASCADE`**, żeby migracja przerwała się, gdyby coś od nich zależało. `energy_1h_calc`, `energy_daily_check` i `pump_1m_calc` zostają (są używane przez panele).
- **Testy używające widoków** (`tests/db/test_energy_views.py`, `test_energy_ext.py`, `test_energy_1h_filter.py`, `test_energy_policies.py`, `test_energy_perf.py`, `test_analytics_schema.py`) przechodzą na funkcje zakresowe.
- **Porównanie „funkcja = widok”** (dowód z k2) zostaje w historii k2. Zamiast niego test na wartościach oczekiwanych z danych syntetycznych.
- **Dokumentacja:** `docs/data-model.md`, `docs/grafana.md`, wzmianka w opisie panelu energii biernej.
- **Reviewer** (zmiana migracji – obowiązkowy).

## 4. Pełne testy

Pełny zestaw z `slow` raz na `aip-test` (jeden przebieg, blokada flock) po wszystkich zmianach k6.

## 5. Dokumenty

- **`docs/decisions.md`** – pierwsza wersja:
  - taryfa C22a i składniki (D8, D9);
  - stawki tymczasowe i reguła `≤ 30 dni` (D16);
  - coroczna aktualizacja stawek i listy dni wolnych (grudzień: commit `site.yaml`, restart, `recompute` okresu tymczasowego);
  - kalendarz (D6, D12);
  - progi stanów i strata D7 (cały ciąg idle > 5 min);
  - K7R-D2 → E2-PLC1 tylko obserwacja (K0-D3, próg 1 %);
  - Grafana widoczna w tailnecie;
  - usunięcie wolnych widoków (K6-U4).
- **`docs/stages/etap-4.md`:**
  - opis etapu;
  - kryterium: 25.11 = 504,3412 zł, dwa niezależne przeliczenia, arkusz Grzegorza;
  - liczby: RAM, czasy, baza;
  - zrzuty 01–02 (k4) i 03-… (k5) z linkami;
  - checklista akceptacji z poleceniami do samodzielnego wykonania.
- **Aktualizacje:** `docs/plan.md` (etap 4 „do akceptacji”), `CLAUDE.md` bez zmian (już zaktualizowany w k3). Word v4 przygotowuje architekt.

## Kolejność i wdrożenie

1 → 2 (kod i testy) → 3 (migracja, testy, reviewer) → 4 → wdrożenie:

| Krok | Szczegóły |
| --- | --- |
| przygotowanie | `git pull`, `docker compose config -q` |
| migracja | `migrate` (018); bez okna w `data_windows`, bo restart usług zbierających nie jest potrzebny |
| restart | `aip-analytics` i `aip-grafana` |
| sprawdzenie | kontenery healthy, panele bez błędów (`prod_panels.py` dla „Koszty i stany” i „Energia i profil”) |

→ 5 → raport `e4-k6-report.md` → stop.

**Ryzyka:**
- usunięcie widoku, którego coś jeszcze używa – zabezpieczone przez `DROP` bez `CASCADE` i sprawdzenie zależności przed migracją;
- restart analityki – pętla nadrabia od ostatniej minuty (sprawdzone w k4).

**Otwarte po stronie Grzegorza:**
- zrzuty `03-…` (1–4 od razu, 5 po zmianie reguły);
- kontrola 25.11 w arkuszu.

Czekam na review i „ok”.
