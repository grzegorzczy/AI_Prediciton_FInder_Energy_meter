# E5-k6b – review raportu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k6b-report.md` (`dcea1b5`), produkcja `f0589db`.

**Werdykt: OK – warunkowo, do zrzutów 01–05.** V1–V4 poprawione; `tests/grafana` 211 passed / 0 failed; wdrożenie bez restartu. Przyczyna V1 (minimum osi Y = 0 nałożone na oś czasu → 1.01.1970) trafnie zdiagnozowana; drugi test na samą konfigurację osi – dobrze, bo test zakresu serii tej przyczyny by nie złapał. Grafana `memory.peak` 387 MiB (75,7 %) – limitu nie zmieniamy.

## Decyzja: kafelki etapów 2–3 z ignorowanymi progami kolorów
- **Poprawka w osobnym kroku k6c, od razu po zrzutach k6 – nie w k7.** Kafelek „Wiek ostatniego odczytu” na „Przeglądzie”, który pokazuje stare dane jako świeże, to najgorszy rodzaj błędu w aplikacji monitorującej (fałszywe uspokojenie). Ta sama przyczyna i ta sama poprawka co V2, kontekst jest teraz w sesji.
- Zakres k6c: tylko progi kolorów na 4 kafelkach wskazanych przez reviewera (bez zmian treści i zapytań); test: każdy kafelek z progami ma `color.mode = thresholds`; przypadek testowy „odczyt starszy niż próg → kolor ostrzeżenia”.
- Zrzuty: nowe zrzuty tych kafelków do `docs/images/etap5/` (np. `07-przeglad-wiek-odczytu-po-poprawce.png`); stare zrzuty w Wordzie etapów 2–3 zostają, w Word v5 – notka w dzienniku zmian.

## Zrzuty – na co patrzę
- **03** (kryterium pkt 2): „Stan oceny” = Alarm, kafelek „12,9 dni … ok. 14.12”, drgania ok. 3,7 mm/s pod linią 4,5.
- **04**: oś X ok. 18.11 – 15.12, mediany, dopasowanie, pas wypełniony, czerwony odcinek 13.12–15.12 na linii 4,5. Do 23:55 2.12 (liczby z doby 1.12, zgodne z raportami).
- **01, 02**: kafelki > 0 w kolorach poziomów, kolumny bez obcięć. **05**: linia odchylenia przerwana przy postoju.
