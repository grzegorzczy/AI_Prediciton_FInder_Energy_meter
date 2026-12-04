# E5-k7b – przegląd zrzutu 14 (architekt)

Data: 2026-12-03. Zrzut Grzegorza z 3.12, ok. 17:30. Dotyczy: `e5-k7b-report-review.md` (warunek zamknięcia).

**Werdykt: OK – k7b zamknięte.**

- **`14-diagnostyka-kod-bledu-nieznany.png` – OK (K7aV-U1 c).** Zakres 25.11.2026 15:40–15:50. Legenda panelu „Kod błędu komunikacji PLC–licznik”:
  - „Brak błędu” – zielony;
  - 161 – pomarańczowy;
  - 162 – czerwony;
  - **„166 kod nieznany” – czerwony.**
  
  Epizody błędu pokrywają się w czasie z „Licznik: błąd komunikacji” na „Stanie licznika” i ze skokami „Licznika błędów”. Wiersze na minutę w bazie: ok. 1200, czyli 20/s.
- **C4 (`null` w kolorze pola) – nierozstrzygnięte.** W tym zakresie nie ma luki w danych, więc zrzut tego nie pokazuje. Przenoszę do k7c:
  - w planie k7c Claude Code wskazuje zakres z prawdziwą luką odczytów licznika, np. wokół `plc_offline` 24.11 – zapytanie tylko do odczytu;
  - Grzegorz robi zrzut `14b-diagnostyka-luka-bez-czerwonego.png`;
  - jeśli luka jest czerwona – mapowanie `null` → „Brak danych” w 7 panelach + test.
- **Kosmetyczne, poza zakresem k7b (etap 7 lub przy okazji):** „Sekundy bez pomiaru mocy na godzinę” przy zakresie poniżej 1 h pokazuje „Brak danych” (panel godzinowy). Można dodać napis jak w S3: „Panel godzinowy – wybierz zakres od 1 h”.
