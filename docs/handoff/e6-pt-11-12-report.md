# E6 – raport pt 11.12.2026 (zadania 1–5 z review nocy 11.12)

Autor: Claude Code. Wszystkie 5 zadań zrobione przed 14:00. Produkcja bez zmian: IPC na `be9aaf2`, `aip-chat` i `aip-ollama`
zatrzymane (Z3), bez restartów; bez modelu, chmury, `.env`, sudo i nowych pakietów. Na produkcji jeden odczyt `app_reader`
(trend i zdarzenia pompy – kształt danych do testów 1a). `aip-test`: jeden przebieg naraz. **Niczego nie wdrażam.**

| # | Zadanie | Wynik |
| --- | --- | --- |
| 1 | `AI_Predykcja_dokumentacja_v6.docx` na `main` | `fff8c90`, blob 24 088 029 B, pliku nie otwierałem |
| 2 | `.gitignore` `.env.*` + `!.env.example`; `etap-6.md` (pkt 14, zrzut 10, nowy zrzut 11, „zrzuty 04–11”); review nocy | `edff2c7` (wzorzec sprawdzony plikiem próbnym) |
| 3 | `e6-po-powrocie-plan-v2.md` | `2c6c7fd` – krok 1a, warunek pozostawienia gałęzi (≥ 17/20, bez regresji w (a)/(b)), build bez pobierania, Gemini ręcznie, Word v6.1 |
| 4 | Krok 1a – T7 w stanach (a) i (b) | poniżej; poprawki na gałęzi `bdb10b6`, `6c74f2c` |
| 5 | Okresy roku i 1 stycznia | gałąź `ace2a9a`, `6c74f2c` |

## Krok 1a – co odpowiada k8 (`be9aaf2`), dokładny tekst (aip-test, kod k8 + plik testu `tests/chat/test_t7_states_db.py`)

(a) Alarm krytyczny otwarty, ostatni wiersz trendu z końca poprzedniej doby jeszcze `ok`:
> Pompa P-101: poziom oceny – alarm krytyczny. Drgania (ostatnia godzina pracy) 2,10 mm/s, temperatura łożyska 61,0 °C.
> Szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s: 0,4 (od 0,0 do 1,4), czyli ok. 1.12 (stan na 1.12.2026).

Następnego dnia (trend `target_reached`) k8 jest poprawne: „Próg 4,5 mm/s został już przekroczony (mediana doby 1.12.2026) –
szacowanej liczby dni nie podaję; zob. pulpit „Alarmy”.” – bez daty przejścia w alarm.

(b) Okno nauki po wymianie łożyska:
> Pompa P-101: poziom oceny – bez otwartych zdarzeń. … Próg 4,5 mm/s został już przekroczony (mediana doby 1.12.2026) –
> szacowanej liczby dni nie podaję; zob. pulpit „Alarmy”. Odchylenie od stanu zdrowego (wykrywanie anomalii): 60 z 60 ostatnich
> ocenionych minut poza progiem.

**Ocena: k8 źle w (a) w dniu przekroczenia (0,4 dnia przy przekroczonym progu) i źle w (b)** (stary trend i stare oceny IF, ani
słowa o uczeniu modelu). Gałąź – teraz:
> (a) … Próg 4,5 mm/s został przekroczony 2.12.2026 06:40 – alarm krytyczny drgań jest nadal otwarty; najwyższa mediana 15 min
> pracy 4,62 mm/s; szacowanej liczby dni do przekroczenia progu nie podaję.
> (b) … Trwa uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – do 15.12.2026; ocena odchylenia od 16.12.2026.
> Trend drgań jest liczony od nowa od 2.12.2026 (za mało dób pracy nowego łożyska …) – szacowanej liczby dni … jeszcze nie podaję.

Stan łączony (alarm krytyczny jeszcze otwarty po wymianie) – oba zdania. **Decyzja Grzegorza (plan v2, krok 1a):** wdrożyć gałąź
przed wymianą łożyska albo zrzuty 10–11 z pulpitu „Pompa”. Uwaga: w k8 błąd (a) widać tylko w dniu przekroczenia (do obliczenia
dobowego o północy), błąd (b) – przez całe okno nauki (14 dób).

## Zadanie 5 – okresy roku (gałąź)

„W ostatnim roku / przez ostatni rok / ostatnie 12 miesięcy (miesięcy, miesiącach)” = 365 pełnych dób z `energy_daily` do ostatniej
północy, uwagi „bez dzisiejszej doby” i „Dane w bazie obejmują X z 365 dób tego okresu (od …)”. „Cały rok” → przyciski „w tym roku
(od 1 stycznia)” / „w zeszłym roku” / „ostatnie 365 dni”; „w skali (całego) roku” → „w tym roku (od 1 stycznia)” / „ostatnie 365
dni” i zdanie, że czat nie przelicza na rok. Przyciski tylko w narzędziach liczących rok (T1, T6, T9, CSV dobowy); brak urządzenia
→ najpierw urządzenie, potem rok. 1 stycznia: „w tym roku” = od północy do teraz (dane minutowe, jak „dziś”) + uwaga „Rok zaczął
się dziś…” – nie 0 i nie pusta tabela (test z bazą: wynik = „dziś”, „brak danych”, nie zero). „Od 2025 roku”, „w I połowie 2026”,
„w ostatnim roku kalendarzowym / obrotowym” – bez rozstrzygnięcia.

## Testy i review

Gałąź `e6-po-powrocie` = `6c74f2c` (14 commitów nad `main`, wypchnięta, niescalona). Bez bazy: **1033 passed, 2 skipped**; z bazą
(aip-test: harness, app, sql, tools, T7 stany): **168 passed, 3 skipped**. Agent reviewer: 2 błędy (T7: otwarte zdarzenie trendu
z „0,4 dnia” w uwagach w dniu przekroczenia; stare zdarzenie IF w oknie nauki) i uwagi – poprawione w `6c74f2c` z testami.
Zostają jako uwagi: granica „poprzednie łożysko” = `train_from` (zakłada `train_from` = pierwsza pełna doba po montażu – do
sprawdzenia przy configu k7c); CSV dobowy za 365 dni bez uwagi o pokryciu; podpowiedź dat ścieżki SQL dla „ostatniego roku” jest
krocząca (z dzisiejszą dobą); zimą 23:00–24:00 okno 365 dni może mieć 364 doby; „Czy pompa pracuje cały rok?” dostaje przyciski.
Nic z gałęzi nie było na prawdziwym modelu.

Na IPC zostały tylko logi `~/e6-*.log` (bez danych wrażliwych). Stop do powrotu Grzegorza.
