# E6 k1 – review raportu (architekt, 6.12.2026)

Raport `e6-k1-report.md` (`0fd71bc`). **Werdykt: OK Z UWAGAMI** – U1 i U2 poprawić przed k2 (mała zmiana `config/chat.yaml`
+ test). Katalog z lukami i U1, okresy (doby 23 / 25 h, `compare`, limity), aliasy z odmianą i wykrywaniem konfliktów, miejsca
„po pomiarze” z `--strict` – dobrze. Uwagi `reviewer` B1, W1–W3, C1–C8 – przyjęte.

## Decyzje do rozdz. 8 raportu

1. `last_weekend` w sobotę i niedzielę = poprzedni zakończony weekend – tak.
2. `range`: data bez godziny w `to` obejmuje cały dzień – tak („od 1 do 5 grudnia” zawiera 5.12).
3. Samo „licznik” bez aliasu → dopytanie – tak.
4. Schemat luźny domyślnie, ścisły do porównania w k8 – tak.
- `test_data_windows` (24 okna po migracji 020) – tak, osobny commit; test tylko tego pliku na `aip-test` przed 20:00.

## Uwagi

- **U1 (ważna) – przykłady few-shot nie mogą uczyć zgadywania ani przeciekać do egzaminu.**
  - Przykład 1 „Ile energii zużył wczoraj pasteryzator?” = **Q01** z D13 słowo w słowo – kryterium 17/20 byłoby zawyżone.
    Zamienić na inne urządzenie i okres (np. koszt chłodni przedwczoraj). „Wyłącz pompę.” – blisko R2; zamienić na inne polecenie
    zapisu (np. zmiana progu drgań).
  - Przykłady „Ile minut napięcie było poza pasmem w ostatnim tygodniu?” i „Porównaj napięcie z ostatnich 24 godzin…” **nie
    wskazują urządzenia**, a wywołanie podaje `finder_7m24_1` – uczy modelu zgadywania (wbrew D2 / D4: niepewne urządzenie =
    dopytanie). Dopisać urządzenie w pytaniu („na liczniku Finder”).
  - Dodać jeden przykład bez urządzenia → wywołanie bez `device` (kod dopyta), inny niż Q20.
  - Test: żadne pytanie z `examples` nie jest równe (po normalizacji) ani bardzo podobne do pytań z `tests/bench/questions.yaml`
    (od k4 także `tests/chat_questions.yaml`).
- **U2 – „w ostatnim tygodniu” ≠ „w zeszłym tygodniu”.** Przykład mapuje „w ostatnim tygodniu” na `last_week` (poprzedni tydzień
  kalendarzowy). W potocznym polskim „w ostatnim tygodniu” / „przez ostatni tydzień” to raczej ostatnie 7 dni (`last_n_days 7`,
  jak Q04), a `last_week` = „w zeszłym / poprzednim tygodniu”. Przykład przepisać na „w zeszłym tygodniu” i dopisać tę regułę
  jednym zdaniem w opisie okresów w prompcie.
- Drobne: zakres zerowy (`today` o 00:00) – zgodnie z C2, szablon k4 „brak danych od północy”; zapisać jako wymaganie k4.
