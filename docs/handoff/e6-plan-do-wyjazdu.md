# E6 – plan do wyjazdu (decyzja Grzegorza 6.12.2026)

Architekt, 6.12.2026. **Decyzja Grzegorza (6.12):** cały etap 6A ma być gotowy przed wyjazdem, czyli k2–k8 razem ze ścieżką SQL (k5)
i Gemini (k7). Ostatni dzień pracy to **pt 11.12**. Jeśli Grzegorz poda inny dzień, kalendarz przesuwamy według kolejności ratunkowej (rozdz. 3).

Ten plik **zmienia** rozdz. 1, 5 i 7 planu `e6-k0-plan.md` oraz granice A1, A3 i U5. Reszta planu k0 i `e6-decyzje.md` obowiązuje
bez zmian. Claude Code dopisuje tę decyzję do `docs/decisions.md` i commituje ten plik razem z k2.

## 1. Zmiany granic i trybu pracy

| # | Było | Jest |
| --- | --- | --- |
| Z1 | k7c ok. 14–16.12, wtedy etap 6 stoi | k7c **po powrocie** Grzegorza. Analityka sama zapisze Alarm krytyczny w bazie, a zrzuty zrobimy z historii. Stan krytyczny trwa do wymiany łożyska, a wymiana będzie po powrocie. Sygnał o Alarmie przed wyjazdem **nie zatrzymuje** etapu 6 (zmiana U5): Claude Code zapisuje tylko godzinę w najbliższym raporcie. Zakazy k7c bez zmian: model pompy, config oceny pompy, restart `analytics` i `simulator`. |
| Z2 | A1: produkcja dopiero w k8, po k7c | k8 w **czw 10.12**, przed k7c, i **wyłącznie dodawanie**: migracja 021, usługi `ollama` i `chat` (`up -d --no-deps`, U3) oraz Grafana z pulpitem „Czat AI” w osobnym oknie. Bez zmian w `analytics`, `simulator`, configu oceny pompy i `devices.yaml`. Kryteria zatrzymania i droga powrotu z k8 w planie k0 bez zmian (awaria bazy przy migracji → stop, bez ponawiania tego dnia). |
| Z3 | A3: od 13.12 bez prawdziwego modelu na IPC | Do pt 11.12 prawdziwy model na IPC jest dozwolony, jeden przebieg naraz. **pt 11.12 wieczorem: `docker compose stop chat ollama`.** Oba kontenery zostają zatrzymane do końca k7c i startują po powrocie na sygnał Grzegorza. |
| Z4 | Każdy krok: plan → review → „ok” → kod | k2–k7 **bez osobnego planu kroku**, bo plan każdego kroku jest w rozdz. 3 k0. Kolejność: kod → pytest → `reviewer` (**tylko w k2, k5, k7**) → raport → review architekta → „ok” → następny krok. k8 bez zmian: plan z kryteriami zatrzymania i drogą powrotu → review → „ok”. |
| Z5 | Pełne raporty | Raport kroku ma najwyżej 1 stronę: co zrobione, testy (liczby), odstępstwa od k0, pytania. `/compact` po raporcie. |
| Z6 | k4 tylko na atrapie | Po zielonym harnessie na atrapie: jeden **informacyjny** przebieg Q01–Q20 na kandydacie z nocy pomiaru, z Ollamą z `aip-bench` na IPC (wt 8.12). Problemy z trafnością wyjdą 3 dni przed k8. Wynik idzie do raportu k4, kryterium 17/20 nadal liczymy w k8. |
| Z7 | Jedno naraz | Gdy krok czeka na review, wolno równolegle budować kod bez bazy (strona k6, dostawca k7) przez agenta w osobnym worktree. `aip-test` zawsze jeden przebieg naraz. Scalenie dopiero po review danego kroku. |

## 2. Kalendarz

| Dzień | Co |
| --- | --- |
| nd 6.12 | **k2**: kod, 3 przebiegi 021 na świeżej `aip-test` (każdy z logiem bazy z datą), `reviewer`, raport. `aip-test` tylko do 21:00. Od razu nowe zmienne produkcyjne w `.env.example`. **22:00 – noc pomiaru** bez zmian. |
| pn 7.12 | Raport z nocy → review → rozdz. 6 planu k0 i miejsca „po pomiarze” w `config/chat.yaml`; review k2; **k3** narzędzia T1–T11 i zapytania referencyjne. |
| wt 8.12 | Dokończenie k3; **k4**: router, szablony, harness na atrapie, potem informacyjny przebieg na prawdziwym modelu (Z6). |
| śr 9.12 | **k5**: ścieżka SQL (`reviewer`); **k6**: okno czatu, CSV, pulpit „Czat AI” na `aip-test` (zrzut osadzenia robi Grzegorz). Wieczorem plan k8. |
| czw 10.12 | Rano **k7**: Gemini na atrapie HTTP i test braku ruchu (`reviewer`). Review planu k8 → „ok” → **k8**: wdrożenie (021, `ollama`, `chat`, Grafana w oknie), pomiar RAM i CPU. W nocy porównanie modeli na Q01–Q20 + R (+ P7), automatycznie. |
| pt 11.12 | Wybór modelu (D14), oficjalne 20 pytań (kryterium 17/20), test sieci, jedno ręczne wywołanie Gemini za zgodą Grzegorza, zrzuty, checklista `docs/stages/etap-6.md`, Word v6 (architekt). Wieczorem `stop chat ollama` (Z3). |
| po powrocie | k7c (zrzuty z historii, wymiana łożyska), start `ollama` i `chat`, dopisek k7c do Worda. |

## 3. Kolejność ratunkowa (gdy coś utknie)

1. **Rdzeń (zawsze):** k2, k3, k4, k6, k8 i 20 pytań. k8 najpóźniej w czw 10.12 po południu, nawet gdy k5 lub k7 nie są gotowe.
2. **k5:** bez niego Q18 liczy się jako błąd, możliwe najwyżej 19/20.
3. **k7:** nie wpływa na kryterium; bez niego chmura zostaje wyłączona (stan domyślny).
4. **Word v6:** w razie braku czasu po powrocie, razem z k7c.

Niegotowe k5 albo k7 kończymy po powrocie na `aip-test`. Wdrażamy je osobno po k7c, restartując tylko `chat`.

## 4. Od Grzegorza

- „Ok” możliwie szybko po każdym review.
- **Do śr 9.12 wieczorem:** hasła ról `app_chat`, `app_chat_sql`, `app_chat_log` i konto HTTP Basic czatu w produkcyjnym `.env` na IPC.
  Nazwy zmiennych będą w `.env.example` po k2.
- **Do czw 10.12 wieczorem:** klucz Gemini w `.env`. Wcześniej trzeba sprawdzić, czy AI Studio działa na koncie studenckim, a jeśli nie, użyć konta prywatnego Google. Kod k7 klucza nie potrzebuje (atrapa HTTP).
- śr 9.12: zrzut czatu osadzonego w Grafanie na `aip-test`, z laptopa (k6).
- czw 10.12: okno na restart Grafany (k8).
- pt 11.12: zgoda na jedno prawdziwe wywołanie Gemini; zrzuty z GUI.

## 5. Poza zakresem do wyjazdu

k7c (z przyczyn fizycznych: Alarm krytyczny przyjdzie sam ok. 14.12), 6B (RAG na dokumentach) i etap 7. Do 6B i etapu 7 wracamy,
gdy demo stanie się produktem.
