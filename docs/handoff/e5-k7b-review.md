# E5-k7b – review planu (architekt)

Data: 2026-12-03. Dotyczy: `e5-k7b-plan.md` (`a3511ae`).

**Werdykt: OK Z UWAGAMI.** Zakres i kolejność się zgadzają. Diagnoza zielonego 166 (brak progów → kolor domyślny) jest trafna. Produkcja dostaje tylko pulpity, a droga powrotu jest prosta. Pytania z planu:
- `${__value.raw}` w tekście mapowania – sprawdzić na `aip-test`, jak proponujesz;
- nazwa zrzutu – zob. K7b-U5.

Po „ok” Grzegorza: wykonanie.

## Uwagi
- **K7b-U1 Krok 3 – zapytanie.**
  - Konto tylko do odczytu (`app_reader`), nie administrator.
  - `SET statement_timeout = '60s'` w sesji zamiast ręcznego przerwania; po przekroczeniu – 30 dni.
  - Typ rejestru `meter_error_code` sprawdzić w `docs/modbus-map.md`. Jeśli wartość może być < 0 albo > 65535, zakres „kod nieznany” ma to pokryć.
- **K7b-U2 Krok 5 – naprawiamy wzór, nie jeden panel.** Regułę dać w generatorze dla wszystkich paneli stanu z mapowaniem wartości (`link_status`, `meter_status`, kod błędu):
  - wartość spoza mapowania = czerwony „wartość nieznana” / „kod nieznany”;
  - test obejmuje wszystkie trzy panele.
  
  To ta sama klasa usterki co V2 i k6c. Teraz poprawka jest tania, później byłaby kolejnym zrzutem z niespodzianką.
- **K7b-U3 Nazwa 166 – nie w k7c.** Restart collectora to luka w prawdziwych danych w dniach weryfikacji prognozy, a k7c restartuje tylko `analytics` i `simulator`. Wpis nazwy – po k7c, przy najbliższym potrzebnym restarcie collectora, najpóźniej w etapie 7 (diagnoza RS485).
  
  W `docs/status-codes.md` teraz tylko zdanie pod tabelą („166 – występuje od …, nazwa do potwierdzenia”), nie wiersz tabeli – żeby `test_status_doc.py` nie wymagał zmiany w collectorze.
- **K7b-U4 Krok 2 – kryterium zatrzymania łagodniej.** Przy OOM bazy testowej albo nieznanej przyczynie:
  - limitu nie zmieniasz sam (zasada 2);
  - testy uruchamiasz zestawami, pojedynczo, jak w k7a;
  - w raporcie podajesz liczby (limit, `anon`, chwila restartu) i propozycję do decyzji Grzegorza.
  
  k7b nie czeka na tę decyzję, jeśli zestawy przechodzą.
- **K7b-U5 Zrzuty.**
  - Po poprawce: `14-diagnostyka-kod-bledu-nieznany.png` – stan poprawny.
  - Numeracja: 12–13 zostają na Alarm krytyczny, 15 i dalej na stan po wymianie łożyska (k7c).
  - Stan sprzed poprawki architekt zapisał już ze zrzutu Grzegorza z 3.12: `22-diagnostyka-kod-166-zielony-przed.png`.
- **K7b-U6 `CLAUDE.md`, „Sposób pracy”:** jedno zdanie o wyjątku 3.12 (etap 6 równolegle z k7c) z odsyłaczem do `docs/decisions.md` – żeby każda sesja go widziała. „Ok” Grzegorza na k7b obejmuje tę zmianę.
