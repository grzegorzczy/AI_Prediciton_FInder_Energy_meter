# E5-k7a – przegląd zrzutów 09–11 (architekt)

Data: 2026-12-03. Zrzuty Grzegorza z 3.12 ok. 11:30 (Ctrl+F5). Dotyczy: `e5-k7a-report.md`, sekcja 7.

**Werdykt: 09 i 11 – OK, zapisane. 10 – do powtórzenia** (zakres pulpitu nie był bezwzględny).

| Zrzut | Wynik |
| --- | --- |
| `09-pompa-stan-oceny-od-doby.png` | **OK (S1).** „Alarm: Trend drgań do progu od doby 29.11.2026 (zdarzenie od doby 19.11.2026); otwartych zdarzeń: 3”. Obok: „11,7 dni (od 10,5 do 12,8) – ok. 14.12 (13.12–15.12); stan na 02.12.2026”. Data ta sama co prognozy z 29.11 i 1.12. Kadr przycięty do górnej części pulpitu. Na wykresie trendu była kreska narysowana narzędziem do zrzutów, a nie przez Grafanę (wychodzi poza panel). |
| `10-pompa-trend-90d-zakres-bezwzgledny.png` | **Do powtórzenia.** Na zrzucie wybór czasu pokazuje „Ostatnie 7 dni”, czyli zakres względny. S2/S4 dotyczyło zakresu bezwzględnego. Przy zakresie względnym panel pokazywał 90 dni już przed k7a. Na tym zrzucie oś 90 dni (4.09–ok. 3.12) i historia są poprawne. |
| `11-diagnostyka-wiersze-7d.png` | **OK (S3).** „Panel tylko dla zakresów do 24 h – wybierz krótszy zakres” przy 7 dniach. |

Zrzut 10, ponownie: na „Pompie” zaznaczyć myszą fragment dowolnego wykresu czasu. W wyborze czasu mają pojawić się daty, a nie „Ostatnie …”. Na zrzucie muszą być widoczne: wybór czasu, „Trend drgań z minut pracy (ostatnie 90 dni)” i „Szacowana liczba dni … – historia”. K7aR-U3 (adnotacje okien na panelach trend) – do oceny na tym zrzucie.

## Uwagi
- **K7aV-U1 Kod błędu 166 na zielono i bez nazwy** (Stan i diagnostyka, „Kod błędu komunikacji PLC–licznik”, 7 dni). Legenda: „Brak błędu” zielony, 161 pomarańczowy, 162 czerwony, **166 zielony, bez nazwy**. Kod błędu wygląda więc jak brak błędu. To ta sama klasa usterki co V2 i k6c. Do k7b:
  - (a) zapytaniem z bazy: od kiedy kod 166 występuje, ile sekund i w których dobach (tylko odczyt);
  - (b) znaczenie kodu – z dokumentacji biblioteki Modbus CODESYS w repo lub od Grzegorza, bez zgadywania; nazwa w mapowaniu dopiero po potwierdzeniu;
  - (c) w panelu każdy kod ≠ 0 bez nazwy ma kolor błędu (np. czerwony) i opis „kod nieznany”; test generatora: żaden kod ≠ 0 nie dostaje koloru „Brak błędu”.
  
  Nie blokuje k7a. Zapytanie z (a) nie zmienia produkcji.
- Drobne, kosmetyczne (bez zmian, chyba że przy okazji): oś X „Trend drgań do progu – prognoza z ostatniej doby” – ostatnia etykieta obcięta do „16.1”.
