# e4-k6 review (plan)
Werdykt: **OK Z UWAGAMI** – jedna ważna uwaga z zrzutów (K6-U1)

Data: 2026-12-01. Plan `e4-k6-plan.md` (`807ebc2`). Reguła `≤` (D16), migracja 018 bez `CASCADE` ze sprawdzeniem zależności,
reviewer, pełny zestaw raz, dokumenty – zgodne z review k5.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| **K6-U1 (ważna – błąd wyświetlania)** | Panel „Stany maszyn” **nie rysuje trwającego / długiego przedziału stanu**. Zrzuty Grzegorza 1.12 ok. 09:00: Pasteryzator po 06:05 pusty (od 06:00 pracuje – jeden ciągły przedział „praca” do teraz), Finder pusty w zakresie 24 h, w 7 dniach tylko „pra” na początku (jeden przedział „praca” od 24.11 – stały pobór 7 W). Rysowany jest tylko wąski pasek na początku przedziału, dalej puste pole (nie szary „brak danych”). Urządzenia z częstymi zmianami (mieszalnik, chłodnia) wyglądają dobrze. Prawdopodobnie skutek poprawki W3 z k5 (koniec / luka wyników = `null` zaraz po punkcie startu) albo przedziału zaczynającego się przed zakresem | Naprawa w generatorze: dla każdego przedziału punkt na początku (przycięty do początku zakresu, gdy zaczyna się wcześniej) i punkt końca; `null` („brak danych”) tylko przy rzeczywistym braku wyników analityki, nie za każdym punktem. Test na `aip-test`: przedział zaczynający się przed zakresem i trwający do teraz → stan widoczny na całej szerokości; przypadek W3 (koniec wyników) nadal szary. Zrzuty błędu: `docs/images/etap4/20-blad-os-stanow-dzis-trwajacy-stan.png`, `21-blad-os-stanow-7d-finder.png` (do sekcji „typowe problemy” w `etap-4.md`) |
| K6-U2 | „Moc bazowa floty” 3 kW (24 h) / 6 kW (7 dni) – mediana sumy mocy w `off_hours` zależy od tego, w jakiej fazie cyklu jest chłodnia (0,4 / 9,5 kW); liczba skacze z zakresem | Bez zmiany definicji (K0-U6); w opisie panelu jedno zdanie: „zawiera chłodnię (cykl sprężarki), dlatego zależy od zakresu”. Ewentualnie zmiana na średnią – decyzja w etapie 5 |
| K6-U3 | Wąskie kolumny w „Strata biegu jałowego na dobę” i „Postoje” (ucięte kWh / zł) | Szerokości kolumn albo krótsze nazwy urządzeń w tych tabelach |

## Zrzuty (zapisane przez architekta, `docs/images/etap4/`)

03 koszty dziś, 04 rozbicie dziś, 05 jakość danych i cennik dziś (panel błędów Findera z linią 1 % – zrzut 4 z listy zrobiony),
06 koszty 7 dni, 07 jakość danych 7 dni; błędy: 20, 21 (K6-U1). Do zrobienia przez Grzegorza: oś stanów tylko pakowaczki (po
naprawie K6-U1, wieczorem 1.12 – wszystkie 6 postojów) i status cennika (po zmianie reguły `≤`). Szczyt pamięci Grafany zmierzyć po
tych zrzutach (otwarte 1.12 ok. 08:55–09:10).
