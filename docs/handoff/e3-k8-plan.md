# E3-k8 – plan (krótki): zamknięcie etapu 3

Data: 2026-11-29. Podstawa: `e3-k7-report-review.md` (K7R-D1…D3, sekcja „k8 – zakres”), `e3-k7-visual-review.md` (W1, W2).
Bez `sudo` po mojej stronie, `.env` nieczytany, smartWARE nietknięty, do PLC nic nie piszemy. Pętle czekania z limitem (workflow.md).

## Kroki

| # | Krok | Pliki | Kontrola (sprawdzalne) |
| --- | --- | --- | --- |
| 1 | **K7R-D1: migracja 014 na produkcji** – `git pull --ff-only`, `docker compose up -d --build --no-deps migrate` (tylko `migrate`; collector, ingest, broker, baza bez restartu). `--build` jest konieczne: migracje są wbudowane w obraz `aip-migrate:local` (komentarz w `docker-compose.yml`), samo `up -d migrate` uruchomiłoby stary obraz z 001–013 | – | `schema_migrations` = 14, `data_windows` = 19, kontenery `aip-*` z tym samym `StartedAt` co przed, 20 wierszy real/s |
| 2 | **W1: wysokość „Liczniki floty”** – nagłówek + jeden wiersz na licznik; liczba liczników z `config/devices.yaml` (dziś 5), nie stała w kodzie | `grafana/generate.py`, `grafana/dashboards/flota.json` (wygenerowany), `tests/grafana/test_grafana_generator.py` | test: `h` panelu rośnie z liczbą liczników w configu; zrzut bez paska przewijania |
| 3 | **W2: skala pompy przy postoju** – `softMax` osi z modelu pompy w configu: obroty, prąd, przepływ, drgania (wartości z review: 3 000 obr/min, 25 A, 45 m³/h, 8 mm/s, liczone z `speed_rpm` 2 950, `current_a` 21, `flow_m3_h` 40, `vibration_end_mm_s` 7,0 – zaokrąglenie w górę do „ładnej” wartości); „Drgania – minuty pracy” bez minut pracy → tekst „Brak minut pracy w zakresie” (`noValue`) zamiast pustej siatki | jak wyżej + `pompa.json` | testy generatora (softMax = f(config), `noValue`); test panelu z `slow` na `aip-test` przy samym postoju |
| 4 | **Testy Grafany z `slow`** (`AIP_SLOW_PANELS=1`) na `aip-test`, potem **wdrożenie Grafany**: `git pull --ff-only`, restart tylko `aip-grafana` (provisioning) | – | panele bez błędów; restart Grafany nie dotyka danych (20 wierszy/s) |
| 5 | **Zrzuty od Grzegorza:** lista `$device` z „(SYMULACJA)”, widok wąski (telefon), „Liczniki floty” po W1, pompa przy postoju po W2 | `docs/images/etap3/2x-prod-*.png` | przegląd wizualny architekta |
| 6 | **Pełny zestaw testów** raz na końcu (log na IPC, podsumowanie w raporcie), agent **reviewer** | – | 0 failed |
| 7 | **`docs/stages/etap-3.md`** – checklista akceptacji jak `etap-2.md`: cel, „gotowe, gdy”, wyniki k1–k8, decyzje, otwarte kwestie: **E2-PLC1** (RS485 Finder, 96–463 s/dobę, diagnoza między etapem 3 a 4 – K7R-D2), **E3-O1** (walidacja sekcji głównej configu), monitor sieci (zostaje, cron), aktualizacje automatyczne | `docs/stages/etap-3.md` | Grzegorz wykonuje polecenia z checklisty i akceptuje |
| 8 | Raport `e3-k8-report.md`, stop. Dokumentacja Word v3 – architekt, po akceptacji `etap-3.md` | `docs/handoff/e3-k8-report.md` | review architekta |

## Do decyzji (przed krokiem 2)

- **Skąd generator Grafany bierze dane urządzeń.** Dziś `grafana/generate.py` nie czyta configu (pompa wybierana zmienną
  `$pump` z bazy). W1 i W2 potrzebują liczby liczników i parametrów modelu pompy w czasie generowania (wysokość panelu
  i `softMax` to stałe w JSON-ie dashboardu, Grafana nie wyliczy ich z SQL). Propozycja: generator czyta
  `config/devices.yaml` (zasada 3 – dane urządzeń tylko w configu); po zmianie configu trzeba przegenerować dashboardy
  – test pilnuje, że JSON w repo zgadza się z configiem. Przy kilku pompach `softMax` = największa wartość w configu.
- **E3-O1** (walidacja sekcji głównej configu, K1-D3): w k8 czy na początku etapu 4? Proponuję etap 4 – k8 zostaje
  przy Grafanie i dokumentacji; w `etap-3.md` jako otwarta kwestia.

## Ryzyka

| Ryzyko | Postępowanie |
| --- | --- |
| `up -d migrate` odtwarza zależne kontenery | `--no-deps` (baza i tak działa, healthy); sprawdzam `StartedAt` wszystkich `aip-*` przed/po |
| Restart Grafany w czasie oglądania | krótki (ok. 10 s), poza danymi; zgłaszam godzinę |
