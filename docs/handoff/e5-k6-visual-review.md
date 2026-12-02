# E5-k6 – przegląd wizualny zrzutów (architekt)

Data: 2026-12-02 ok. 15:20. Zrzuty Grzegorza: „Alarmy” 90 d (góra i dół), „Pompa” 7 d (trend, historia dni, IF; drgania, temperatura, prąd, przepływ), „Pompa” 90 d.

**Werdykt: DO POPRAWY (k6b), przed zamknięciem k6.** Jeden błąd blokujący, reszta drobna.

## Co jest dobrze
- „Alarmy”: 3 otwarte zdarzenia maszyny z kolorami poziomów i źródłem „przy wdrożeniu (przebieg wsteczny)”; tabela danych pusta; historia przejść 20.10 → 20.11 → 23.11 → 24.11 (PLC – „Ostrzeżenie (dane)”, fioletowe) → 30.11; zamknięte `plc_offline` z powodem „dane wróciły”. K6-U3 spełnione.
- „Pompa”: linie progów 1,8 / 4,5 mm/s i 70 / 85 °C; drgania ok. 3,6–3,7 mm/s pod linią 4,5; „Szacowana liczba dni – historia” z pasem i liniami 14 / 30 – czytelne, widać przecięcie linii 30 i 14.

## Do poprawy
- **V1 (blokujące) „Trend drgań do progu” – zła oś czasu.** Oś X pokazuje etykiety 01.01 … 13.09 (zakres wielu miesięcy / lat), cały wykres ściśnięty w pionową kreskę przy prawej krawędzi. Prawdopodobnie jeden punkt serii ma znacznik daleko w przeszłości (np. epoka 0 / NULL zamieniony na 0) albo panel nie ma własnego zakresu „14 dób wstecz → dzień górnej granicy”. Oczekiwane: 14 dób median, dopasowanie, prognoza do 4,5 mm/s, pas, czerwony odcinek 13.12–15.12. Test zapytania nie łapie tego – dodać test: min / max czasu wszystkich serii panelu w zakresie [ostatnia doba − 15 dni, górna granica + 1 dzień].
- **V2 Kafelki „Alarmy”** – wszystkie zielone, także „Alarm 1”, „Ostrzeżenie 1”, „Informacja 1”. Przy wartości > 0 kolor poziomu (pomarańczowy, żółty, niebieski; krytyczny czerwony); 0 – neutralny / zielony. Diagnostyka danych > 0 – fioletowy, nie czerwony.
- **V3 Obcięte kolumny** w tabelach „Alarmy” („dolna granica ≤ …”, „przy wdrożeniu (przebieg wstecz…”, „Odchylenie od stanu zdrowe…”): szersze kolumny Próg / Źródło / Rodzaj albo krótsze teksty („przebieg wsteczny”).
- **V4 IF – linie przez postoje.** Linia odchylenia łączy koniec jednej zmiany z początkiem następnej (ukośne odcinki przez noc i niedzielę) – brak minut to przerwa w linii (`spanNulls` wyłączone / wstawienie null przy luce > 1 min), jak w innych panelach pompy.

## Brakujące zrzuty
- **03-pompa-7d-kryterium.png** (góra „Pompy”: „Stan oceny”, kafelek „Szacowana liczba dni”, drgania z liniami) – nie było go w zestawie; to kryterium pkt 2.
- 04 – po poprawce V1.
Pozostałe zapisać do `docs/images/etap5/` pod nazwami z raportu k6 (01, 02, 05, 06).
