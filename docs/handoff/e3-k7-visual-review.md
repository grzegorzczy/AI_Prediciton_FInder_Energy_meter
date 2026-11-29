# E3-k7 – przegląd wizualny produkcji (architekt)

Data: 2026-11-29 (zrzuty Grzegorza ok. 03:00, niedziela – dzień postoju w kalendarzu S2). Pliki: `docs/images/etap3/10-…19-prod-*.png`.

**Werdykt: OK.** Poprawki k6b działają na produkcji:
- V1 – trend drgań pokazuje 90 dni przy pulpicie 24 h i 6 h (etykieta „Ostatnie 90 dni”);
- V2 – świeżość Findera bez czerwieni przed pierwszymi danymi (14 dni);
- **V3 – „Agregat chłodniczy” bez uciętej litery** w „Udział w energii” i „Świeżość danych”;
- V4 – baner w jednej linii; V5 – „obr/min”; V6 – kWh (Finder 0,022 kWh).

Treść zgodna z modelem: Flota 14 dni – pełna historia z rytmem tygodniowym; trend pompy 1,1 → 3,3 mm/s od 05.09 (montaż = T0 − 84 dni), ok. 900 minut pracy w dni robocze i ok. 480 w soboty; sobota 28.11 – praca 06:00–14:00 z nagrzewaniem łożyska do ok. 65 °C i stygnięciem; niedziela – 0 minut pracy, łożysko 17 °C (noc, otoczenie 20 ± 3 °C).

## Drobne poprawki (k8, tylko generator)

| Id | Gdzie | Problem | Poprawka |
| --- | --- | --- | --- |
| W1 | Flota: „Liczniki floty” | tabela za niska – pierwszy i ostatni wiersz ucięte, pasek przewijania | wysokość panelu na nagłówek + 5 wierszy (urządzenia z `devices`, liczba wierszy z konfiguracji) |
| W2 | Pompa: „Drgania – minuty pracy”, „Obroty”, „Prąd”, „Przepływ” przy postoju | pusty wykres; oś 0–100 obr/min, 0–100 A, 0–100 m³/h zamiast skali roboczej | `softMax` z konfiguracji pompy (obroty 3 000, prąd 25 A, przepływ 45 m³/h, drgania 8 mm/s); przy braku minut pracy tekst „Brak minut pracy w zakresie” zamiast pustej siatki |

## Brakujące zrzuty

Lista `$device` w „Licznik na żywo” i widok wąski (telefon) – Grzegorz dośle w k8 (po W1/W2). Podpowiedź z „(SYMULACJA)” – widoczna na zrzucie 12 (podpowiedź „Energia na godzinę”).

## Pomiar Grafany (K7B-D3)

Flota 14 d i Pompa 90 d otwarte przez Grzegorza ok. 03:00 – szczyt `memory.peak` Grafany do raportu k7; > 80 % limitu → decyzja w k8.
