# E5-k6 – przegląd wizualny 2 (po k6b i k6c, architekt)

Data: 2026-12-02 ok. 21:30. Zrzuty Grzegorza zapisane przez architekta (1600 px) w `docs/images/etap5/`: 01, 02, 03, 04, 06, 07, 21.

**Werdykt: k6 / k6b / k6c – OK. Kryterium etapu, pkt 2 – SPEŁNIONE** (zrzut 03): „Stan oceny” = Alarm, kafelek „12,9 dni (od 11,6 do 14,1) – ok. 14.12 (13.12–15.12); przedział poszerzony do minimum; stan na 01.12.2026”, drgania 3,65 mm/s – poniżej 4,5 mm/s.

## Potwierdzone na zrzutach
- 04: oś 16.11–16.12, 14 median dobowych, dopasowanie i prognoza do 4,5 mm/s, pas 80 %, czerwony odcinek dat na linii progu (V1 – OK).
- 01: kafelki > 0 w kolorach poziomów, zera zielone (V2 – OK); kolumna „Źródło” = „przebieg wsteczny” bez obcięcia (V3 – OK).
- 02: historia przejść i zamknięte `plc_offline` (fioletowe „Ostrzeżenie (dane)”).
- 07: „Epizody błędu licznika dziś” 92 – pomarańczowy; „Wiek” 408 ms i „Pokrycie” 99,5 % – zielone (k6c – OK).
- 06: temperatura łożyska z liniami 70 / 85 °C, drgania z 1,8 / 4,5 mm/s.

## Do poprawy w k7 (drobne, nie blokują)
- **S1 „Stan oceny” – data poziomu.** Tekst „Alarm: Trend drgań do progu (od doby 19.11.2026)” podaje dobę otwarcia zdarzenia (wtedy Ostrzeżenie), a Alarm jest od doby 29.11. Proponowany tekst: „Alarm od doby 29.11 (zdarzenie od 19.11)” – data z ostatniego przejścia w `details.transitions`.
- **S2 Tytuł „Trend drgań z minut pracy (ostatnie 90 dni)”** – panel pokazuje zakres pulpitu (na zrzucie 7 dni). Albo nadpisanie czasu panelu na 90 d, albo tytuł bez „90 dni”.
- **S3 „Wiersze na minutę w bazie” („Stan i diagnostyka”) – „Brak danych” przy 7 dniach** (zrzut 21). Sprawdzić, czy to zamierzone ograniczenie zakresu (wtedy opis panelu), czy błąd zapytania. Do `prod_panels.py`: panele, które powinny mieć dane, a zwracają 0 wierszy = ostrzeżenie (ta sama luka co wcześniej z `$pump`).
- **S4 „Szacowana liczba dni – historia”** – po k6b panel idzie za zakresem pulpitu (w k6 miał 90 d). Do dokumentacji lepiej 90 d (widać przecięcie 30 dni 19.11 i 14 dni 29.11): nadpisanie czasu panelu na 90 d jak w k6.

## Brakujące zrzuty
- **05-pompa-90d-odchylenie.png** – „Pompa”, 90 dni, panel odchylenia (sprawdzenie V4: linia przerwana przy postoju).
- **08-jakosc-poza-pasmem-po-poprawce.png** – „Jakość energii”, Finder, **„Pasmo napięcia [± %]” = 1** (na przesłanym zrzucie było 10 → 0, zielony); oczekiwane: „Poza pasmem U [min]” > 0, pomarańczowy. Pulpitu nie zapisywać.
