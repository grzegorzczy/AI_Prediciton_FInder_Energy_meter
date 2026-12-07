# E6 – review raportów k3 i k7 (architekt, 7.12.2026)

## k3 – narzędzia T1–T11 (`e6-k3-report.md`): **OK**

- Narzędzia T1–T11, 22 zapytania referencyjne i test T7 bez liczby dni przy `slope` / `weak_fit` / `target_reached` (zasada 8) są zgodne
  z rozdz. 3 k0. Pomiar na roku danych: każde wywołanie < 5 s, najwolniejsze ok. 1,5 s.
- T9 – diagnoza rzetelna: winny JIT (10,3 s kompilacji 413 funkcji, `statement_timeout` jej nie przerywa). Poprawka `jit = off` tylko dla
  ról czatu, z testem regresji, jest minimalna i trafna. Moja hipoteza o planie ogólnym się nie potwierdziła, więc
  `plan_cache_mode` zostaje domyślne – zgoda.
- U2 (pominięte testy) wyjaśnione: 30 = 23 panele Grafany + testy `perf` + 1 e2e symulatora. Nic z czatu poza osobno uruchamianym perf.
- Odstępstwa 1–3 przyjmuję. W `docs/chat.md` (k6) po jednym zdaniu, jak T11 liczy szacunek z uzupełnieniem dla całego okresu
  i dlaczego przedział jest domknięty do średniej, żeby dało się to wyjaśnić na pokazie. W odpowiedzi T11 zawsze „szacunek”.

| # | Do kiedy | Uwaga |
| --- | --- | --- |
| U1 | k4 | T4: drugie wywołanie 1,5 s przy pierwszym 58 ms. W czacie jedno połączenie obsługuje wiele pytań, więc sprawdź w k4 `EXPLAIN` po > 5 wykonaniach na jednym połączeniu. Jeśli plan ogólny nie wyklucza chunków: `plan_cache_mode = force_custom_plan` dla `app_chat` w `CHAT_PLANNER_SETTINGS` + test. Jeśli nie – zostawiamy (mieści się w 5 s). |
| U2 | k4 | Odstępstwo 4 (L8 „wiersze na minutę” niezrobione): pytanie o to dostaje odpowiedź z szablonu z linkiem do panelu w Grafanie („Stan i diagnostyka”), tak jak L7 (histogram). Wpis w katalogu odpowiedzi i jedno pytanie w teście. |

## k7 – Gemini, wybór modelu, licznik (`e6-k7-report.md`, gałąź agenta): **OK – scalenie do `main`**

- Sprawdzone w `llm/cloud.py`:
  - `cloud_payload` składa wyłącznie schemat (`systemInstruction`), historię w postaci pytanie / wywołanie, „teraz” i pytanie –
    bez wyników (zasada 5);
  - ten sam słownik idzie do Google i do `chat_log`, także przy błędach;
  - klucz w nagłówku `x-goog-api-key`, nie w adresie;
  - adres tylko `generativelanguage.googleapis.com:443`, przekierowania wyłączone.
- Decyzje z 7.12 wdrożone: lista modeli z limitami, „Automatycznie” / tryb ręczny, licznik z rezerwacją atomową, bez parametrów
  próbkowania, `thinkingLevel` małymi literami, najwyżej 3 wywołania w czwartek. Wpisy są w `docs/decisions.md`.
- Testy: 1626 passed / 30 skipped na `aip-test` ze stanem gałęzi; obraz `chat` 137 MB, użytkownik `chat`, `/var/lib/chat` 750.

| # | Do kiedy | Uwaga |
| --- | --- | --- |
| U3 | po scaleniu | Po `merge` jeden przebieg `tests/chat` bez bazy na `main` (kontrola scalenia), wynik jedną linią w raporcie k4. |
| U4 | k6 / k8 | Sieć `chat`: dostęp do bazy i (przy włączonej chmurze) wyjście tylko do Google. Ollama w sieci `internal`, jak w D7. W planie k8 zapisz, czy z kontenera `chat` istnieje droga do PLC `192.168.0.246`. Zasada 1 i tak jest spełniona przez kod, więc dodaj tani test drugiej linii: obraz `chat` nie zawiera biblioteki Modbus (`pymodbus`), a kod czatu nie otwiera połączeń poza bazą, Ollamą i Google. |

## Dalej

Scal k7 do `main` (U3), potem **k4** – router, szablony, harness na atrapie, a wieczorem informacyjny przebieg Q01–Q20 na prawdziwym
modelu (Z6). Wymagania do k4 są zebrane w rozdz. 3 `e6-k0-plan.md`: N4 (a), C7, historia bez wyników, kontrakt `LLMReply`, U1 i U2 wyżej.
