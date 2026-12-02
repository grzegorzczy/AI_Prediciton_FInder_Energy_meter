# E5-k6 – review raportu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k6-report.md` (`63dcf07`), produkcja `7c61e7e`.

**Werdykt: OK – warunkowo, do zrzutów Grzegorza.** Wdrożenie bez restartu kontenerów; `tests/grafana` 206 passed / 0 failed po poprawkach reviewera (7 ważnych usterek poprawionych); `prod_panels.py` 480 zapytań / 0 błędów (poprawione podstawianie `$pump`); najwolniejsze zapytanie 90 d – 127 ms. K6-U1…U4 – do potwierdzenia na zrzutach.

## Decyzje
- **Daty w kafelku od środka doby** (1.12 + 12,9 dnia → 14.12) – przyjęte; zgodne z k3 / k5.
- **Pamięć Grafany (75,7 % przed zrzutami).** Jeśli po zrzutach `memory.peak` > 80 %: rekomendacja architekta – **limit 512 → 640 MiB** (suma limitów 2 816 → 2 944 MiB, budżet 16 GB z dużym zapasem), a nie restart przed zrzutami (ukrywa problem, wróci przy pierwszym dłuższym użyciu). Decyzja Grzegorza; zmiana = restart tylko Grafany.
- **Restart bazy testowej (2. raz, 2.12)** – obserwacja; log bazy w `~/aip-test-db-last.log`. Przy trzecim razie: analiza logu przed kolejnym przebiegiem testów (produkcja bez restartu).

## Zrzuty – na co patrzę
- **03 (kryterium, pkt 2):** „Stan oceny” = Alarm, kafelek „12,9 dni … ok. 14.12”, drgania ok. 3,6 mm/s pod linią 4,5 – na jednym zrzucie.
- **04:** czytelne daty osi X, wypełniony pas, czerwony odcinek 13.12–15.12 na linii progu; ewentualne poprawki – k7.
- 01, 02, 05: kolory (`data` fioletowe, nie czerwone), źródło „przebieg wsteczny”, linia 0 odchylenia.
