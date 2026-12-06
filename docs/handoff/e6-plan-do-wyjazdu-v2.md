# E6 – plan do wyjazdu, v2 (decyzja Grzegorza 6.12.2026)

Architekt, 6.12.2026. **v2 zastępuje `e6-plan-do-wyjazdu.md` (v1).** Zmiana względem v1: Grzegorz wyjeżdża w **piątek 11.12**, więc
**ostatnim dniem pracy jest czw 10.12**. W piątek przed wyjazdem zostaje tylko zatrzymanie `chat` i `ollama`, a jeśli wyjazd będzie
później, piątek rano służy jako zapas. Nowe elementy: porównanie modeli w nocy śr→czw na `aip-test` (Z8) i kryterium 17/20 w czwartek.

Decyzja Grzegorza (6.12): cały etap 6A, czyli k2–k8 razem ze ścieżką SQL (k5) i Gemini (k7), gotowy przed wyjazdem. Ten plik **zmienia**
rozdz. 1, 5 i 7 planu `e6-k0-plan.md` oraz granice A1, A3 i U5. Reszta planu k0 i `e6-decyzje.md` obowiązuje bez zmian. Claude Code
dopisuje zmianę v1 → v2 do `docs/decisions.md` przy najbliższym commicie.

## 1. Zmiany granic i trybu pracy

| # | Było | Jest |
| --- | --- | --- |
| Z1 | k7c ok. 14–16.12, wtedy etap 6 stoi | k7c **po powrocie** Grzegorza. Analityka sama zapisze Alarm krytyczny w bazie, a zrzuty zrobimy z historii. Stan krytyczny trwa do wymiany łożyska, a wymiana będzie po powrocie. Sygnał o Alarmie przed wyjazdem **nie zatrzymuje** etapu 6 (zmiana U5): Claude Code zapisuje tylko godzinę w najbliższym raporcie. Zakazy k7c bez zmian: model pompy, config oceny pompy, restart `analytics` i `simulator`. |
| Z2 | A1: produkcja dopiero w k8, po k7c | k8 w **czw 10.12 rano**, przed k7c, i **wyłącznie dodawanie**: migracja 021, usługi `ollama` i `chat` (`up -d --no-deps`, U3) oraz Grafana z pulpitem „Czat AI” w osobnym oknie. Bez zmian w `analytics`, `simulator`, configu oceny pompy i `devices.yaml`. Kryteria zatrzymania i droga powrotu z k8 w planie k0 bez zmian (awaria bazy przy migracji → stop, bez ponawiania tego dnia). Pobieramy tylko wybrany model albo podpinamy istniejący wolumen `aip_ollama`; decyzja w planie k8. |
| Z3 | A3: od 13.12 bez prawdziwego modelu na IPC | Do pt 11.12 prawdziwy model na IPC jest dozwolony, jeden przebieg naraz. **pt 11.12 przed wyjazdem: `docker compose stop chat ollama`.** Oba kontenery zostają zatrzymane do końca k7c i startują po powrocie na sygnał Grzegorza. |
| Z4 | Każdy krok: plan → review → „ok” → kod | k2–k7 **bez osobnego planu kroku**, bo plan każdego kroku jest w rozdz. 3 k0. Kolejność: kod → pytest → `reviewer` (**tylko w k2, k5, k7**) → raport → review architekta → „ok” → następny krok. k8 bez zmian: plan z kryteriami zatrzymania i drogą powrotu → review → „ok”. |
| Z5 | Pełne raporty | Raport kroku ma najwyżej 1 stronę: co zrobione, testy (liczby), odstępstwa od k0, pytania. `/compact` po raporcie. |
| Z6 | k4 tylko na atrapie | Po zielonym harnessie na atrapie: jeden **informacyjny** przebieg Q01–Q20 na kandydacie z nocy pomiaru, z Ollamą z `aip-bench` na IPC (wt 8.12). Wynik idzie do raportu k4. |
| Z7 | Jedno naraz | Gdy krok czeka na review, wolno równolegle budować kod bez bazy (strona k6, dostawca k7) przez agenta w osobnym worktree. Proponowane: k7 w pn 7.12, strona k6 we wt 8.12. `aip-test` zawsze jeden przebieg naraz. Scalenie dopiero po review danego kroku. |
| Z8 | Porównanie modeli w k8 na produkcji (wt–sob) | **Porównanie kandydatów** (Q01–Q20 + R1–R5 + warianty P7, D14) w **nocy śr 9.12 → czw 10.12 na `aip-test`**, z Ollamą z `aip-bench`. Wybór modelu w czw rano, przed k8. Sprawdzenie (a)–(d) nie zależy od tego, czy baza jest produkcyjna, bo liczby porównujemy z zapytaniem referencyjnym na tej samej bazie. **Kryterium 17/20 liczymy na produkcji** w czw 10.12 po południu wybranym modelem; „wczoraj” wypada wtedy w środę, czyli w dzień pracy. |

## 2. Kalendarz

| Dzień | Co |
| --- | --- |
| nd 6.12 | **k2 – OK** (`0e8f42e`). **k3** start, `aip-test` tylko do 21:00, tura kończy się do 21:00. **21:45/22:00 – noc pomiaru.** |
| pn 7.12 | Raport z nocy → review → rozdz. 6 planu k0 i miejsca „po pomiarze” w `config/chat.yaml`; **k3** do końca. Równolegle (Z7): kod **k7** (Gemini, atrapa HTTP). |
| wt 8.12 | **k4**: router, szablony, harness na atrapie, potem informacyjny przebieg na prawdziwym modelu (Z6). Równolegle (Z7): strona **k6**. |
| śr 9.12 | **k5**: ścieżka SQL (`reviewer`, uwaga U1 z review k2). **k6** na `aip-test` (zrzut osadzenia robi Grzegorz). **k7**: test braku ruchu na `aip-test`, `reviewer`. Wieczorem plan k8 → review. **W nocy porównanie modeli (Z8).** |
| czw 10.12 | Rano: wynik porównania → wybór modelu → „ok” do planu k8 → **k8**: wdrożenie (021, `ollama`, `chat`, Grafana w oknie), pomiar RAM i CPU. Po południu: **20 pytań na produkcji (kryterium 17/20)**, test sieci, jedno ręczne wywołanie Gemini za zgodą Grzegorza, zrzuty, checklista `docs/stages/etap-6.md`. Wieczorem Word v6 (architekt). |
| pt 11.12 | Przed wyjazdem: `docker compose stop chat ollama` (Z3) i krótka kontrola, że reszta produkcji działa. Jeśli wyjazd będzie później: zapas na poprawki i Word v6. |
| po powrocie | k7c (zrzuty z historii, wymiana łożyska), start `ollama` i `chat`, dopisek k7c do Worda. |

## 3. Kolejność ratunkowa (gdy coś utknie)

1. **Rdzeń (zawsze):** k2, k3, k4, k6, k8 i 20 pytań. k8 najpóźniej w czw 10.12 do południa, nawet gdy k5 lub k7 nie są gotowe.
2. **k5:** bez niego Q18 liczy się jako błąd, możliwe najwyżej 19/20.
3. **k7:** nie wpływa na kryterium; bez niego chmura zostaje wyłączona (stan domyślny).
4. **Porównanie modeli (Z8):** jeśli noc śr→czw się nie uda, bierzemy najlepszego kandydata z Z6 i nocy pomiaru, a porównanie robimy po powrocie.
5. **Word v6:** w razie braku czasu po powrocie, razem z k7c.

Niegotowe k5 albo k7 kończymy po powrocie na `aip-test`. Wdrażamy je osobno po k7c, restartując tylko `chat`.

## 4. Od Grzegorza

- „Ok” możliwie szybko po każdym review.
- **Do śr 9.12 wieczorem:** hasła ról `APP_CHAT_PASSWORD`, `APP_CHAT_SQL_PASSWORD`, `APP_CHAT_LOG_PASSWORD` oraz `CHAT_BASIC_USER` / `CHAT_BASIC_PASSWORD` w produkcyjnym `.env` na IPC. Wpisanie ich nie zmienia niczego przed k8.
- **Do czw 10.12 rano:** `GEMINI_API_KEY` w `.env`. Wcześniej trzeba sprawdzić, czy AI Studio działa na koncie studenckim, a jeśli nie, użyć konta prywatnego Google. Kod k7 klucza nie potrzebuje (atrapa HTTP).
- śr 9.12: zrzut czatu osadzonego w Grafanie na `aip-test`, z laptopa (k6).
- czw 10.12: okno na restart Grafany (k8, rano), zgoda na jedno prawdziwe wywołanie Gemini, zrzuty z GUI.
- pt 11.12 przed wyjazdem: sygnał dla Claude Code „zatrzymaj czat”.

## 5. Poza zakresem do wyjazdu

k7c (z przyczyn fizycznych: Alarm krytyczny przyjdzie sam ok. 14.12), 6B (RAG na dokumentach) i etap 7. Do 6B i etapu 7 wracamy,
gdy demo stanie się produktem.
