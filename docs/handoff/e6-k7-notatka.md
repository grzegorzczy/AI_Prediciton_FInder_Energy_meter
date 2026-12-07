# E6 k7 – notatka (kod bez bazy, praca równoległa wg Z7)

Data: 2026-12-07. Gałąź: `worktree-agent-a6ab978111cbd25b9`, bez scalenia do `main` (scalenie po review architekta).
Zakres: dostawca Gemini (O1), audyt w `chat_log` (zasada 5), „zero ruchu przy wyłączonej chmurze” (D9). Bez bazy, bez sieci,
bez prawdziwego wywołania Gemini. Od 7.12 zmienione `config/chat.yaml` (sekcja `cloud`) i `services/chat/Dockerfile` (katalog licznika);
`docker-compose.yml`, migracje – bez zmian. `.env.example` już miał `GEMINI_API_KEY=`.

## Pliki

| Plik | Co robi |
| --- | --- |
| `services/chat/src/chat/llm/base.py` | `LLMProvider` (`choose_tool`, `write_sql`), `LLMReply`, `Exchange` (wątek D4: pytanie + wywołanie), błędy `ProviderError` / `QuotaExceeded` / `ProviderNotAvailable` / `CloudDisabled`, `tool_schema_text` (katalog + urządzenia), `now_text`, `history_calls`. Komentarz: co rozszerza k4/k5 |
| `services/chat/src/chat/llm/cloud.py` | `GeminiProvider` (REST `generateContent`, tylko `urllib`), `cloud_payload` – jedyne miejsce składające ładunek, `payload_bytes`, `check_base_url` |
| `services/chat/src/chat/llm/select.py` | `provider_for` / `choose_tool` / `write_sql` – chmura tylko na `use_cloud is True` przy `cloud.enabled: true`; reguła „błąd lokalnego modelu nie przełącza na chmurę” (i odwrotnie) w docstringu, dla routera k4 |
| `services/chat/src/chat/chatlog.py` | `ChatLogEntry`, `check`, `write` (INSERT … RETURNING id, time rolą `app_chat_log`), `connect` |
| `tests/chat/test_cloud.py`, `tests/chat/test_no_egress.py` | atrapa HTTP (`http.server` na 127.0.0.1) i przechwycenie gniazd/DNS |

## Decyzje (do review)

1. **`choose_tool` zwraca `LLMReply`, nie gołe `{tool, args}`**: wywołanie jest w `reply.value`, a obok są dane do `chat_log`
   (dostawca, model, tokeny, `cloud_payload`). Błąd niesie `cloud_payload` w wyjątku, więc próbę wysłania (np. HTTP 429) też da się zapisać.
2. **`cloud_payload` = całe ciało żądania `generateContent`** (`systemInstruction` = schemat, `contents` = historia + „teraz” + pytanie,
   `generationConfig`). Wysyłane bajty = `payload_bytes(cloud_payload)`, a do `chat_log` trafia ten sam słownik (JSONB porządkuje klucze,
   ale treść jest ta sama). Funkcja nie ma parametru na wynik, a historia przechodzi przez `catalog.validate` i dopuszcza tylko pola
   `tool`/`args`. **Zastrzeżenie (reviewer):** `schema_text` w `write_sql` i pola tekstowe w historii (np. `clarify.question`, daty okresu)
   nie są sprawdzane co do treści – za to, żeby nie trafiły tam wartości z bazy, odpowiada router (k4) i opis widoków (k5).
3. **Podgląd (D9)**: `preview_choose_tool` / `preview_write_sql` dają tę samą treść bez sieci. Router (k4/k6) musi wysłać z tym samym `now`, co podgląd.
4. **Klucz**: tylko zmienna o nazwie z `cloud.api_key_env`. Konstruktor nie ma parametru na klucz. Klucz idzie w nagłówku `x-goog-api-key`,
   nie w adresie. Przekierowania HTTP są wyłączone, żeby nagłówek nie poszedł pod inny adres.
5. **Adres**: tylko `https://generativelanguage.googleapis.com`, a dla atrapy adres IP pętli. W `chat.yaml` nie ma pola adresu.
6. **Błędy**: jedno żądanie na pytanie. 429 → `QuotaExceeded` po polsku (z `Retry-After`, jeśli przyszedł). 401/403, 5xx i brak połączenia →
   komunikaty po polsku bez klucza i bez treści odpowiedzi. Brak połączenia też liczę jako użycie chmury (ostrożnie, `cloud_payload` zapisany).
7. **`chat_log`**: `sent_to_cloud` wynika z `cloud_payload`, nie jest osobnym polem. `check` odrzuca dostawcę lokalnego (`ollama`, `fake`)
   z treścią oraz chmurowego bez treści, chyba że to błąd sprzed wysłania. Reguły są te same co CHECK w 021.

## Co uruchomione, a co nie

- `python -m py_compile` – wszystkie 7 plików OK.
- Oba pliki testów uruchomione na laptopie bez pytest (atrapa `pytest` i mini-runner w katalogu tymczasowym, poza repo):
  **73 przypadki OK, 0 błędów**. 2 pominięte, bo wymagają fixtury `cfg` (PyYAML): `test_schema_text_from_repo_config`, `test_repo_config_cloud_disabled_full_run`.
- **Nie uruchomione:** pytest na `aip-test` (pełny zestaw, z tymi 2 testami); zapis do prawdziwej `chat_log` rolą `app_chat_log`
  (proponuję w k7 na `aip-test` test bazy: INSERT z RETURNING, CHECK `chat_log_cloud`, brak SELECT treści);
  **kontener `chat` w sieci bez wyjścia na `aip-test`** (śr 9.12, druga część testu „zero ruchu”); `reviewer` (obowiązkowy w k7);
  prawdziwe wywołanie Gemini (jedno, ręcznie, za zgodą Grzegorza, czw 10.12).

## Pytania z pierwszej wersji – stan po review 7.12 (`e6-pomiary-wstepne-report-review.md`)

1. Model – zastąpione decyzją Grzegorza 7.12: lista `cloud.models` (niżej). 2. Pole schematu – w configu (`response_schema_field`),
oba warianty na atrapie; zmiana po 400 tylko za zgodą Grzegorza. 3. `LLMReply` – kontrakt dla k4 (test kontraktu trzech dostawców w k4).
4. Poprawka SQL – tylko komunikat walidatora albo SQLSTATE ze stałym opisem, ta sama droga dla modelu lokalnego i chmury (k5).

## Uzupełnienie 7.12 – wybór modelu w chmurze i licznik limitów (decyzja Grzegorza 7.12)

| Plik | Co robi |
| --- | --- |
| `config/chat.yaml` | `cloud.models` – kolejność = kolejność trybu „Automatycznie”: `gemini-3.8-flash` (5/min, 20/doba), `gemini-3.5-flash-lite` (15/500), `gemini-3.1-flash-lite` (15/500), komentarz „przepisane z AI Studio 7.12”; `response_schema_field`, `quota_file` (wolumen `chat`, k8). `cloud.model` usunięte. Chmura dalej `enabled: false` |
| `services/chat/src/chat/config.py` | walidacja: id modelu (do adresu), bez „preview”/„exp”, bez powtórzeń, `rpm`/`rpd` dodatnie, `rpd` ≥ `rpm`, ścieżka pliku bezwzględna `.json` |
| `services/chat/src/chat/llm/quota.py` | `QuotaBook`: licznik zapytań tej aplikacji na model (dobowo i w oknie 60 s), blokady po 429, doba Google od północy `America/Los_Angeles`, plik JSON zapisywany atomowo; `snapshot()` dla panelu |
| `services/chat/src/chat/llm/cloud_choice.py` | `CloudChoice` (dostawca chmurowy z wyborem): „Automatycznie” – pierwszy dostępny, po 429 to samo pytanie do następnego; konkretny model – bez przełączania, komunikat z propozycją innego modelu; `choices()` i `panel_rows()` dla k6 |
| `services/chat/src/chat/llm/cloud.py` | `GeminiProvider(model=…)` – jeden model z listy; 429 → `QuotaExceeded(kind=day/minute/None, retry_after_s)` z treści błędu Google |
| `services/chat/src/chat/llm/select.py`, `base.py`, `chatlog.py` | `cloud_choice` w `provider_for`/`choose_tool`/`write_sql`; `FailedAttempt` i `earlier_attempts` w `LLMReply`/`ProviderError`; `chatlog.attempt_entries` – osobny wpis `chat_log` dla każdej próby, która wyszła (zasada 5) |
| `tests/chat/test_cloud_quota.py` | atrapa HTTP + zamrożony zegar (lista w rozdz. „Testy” niżej) |

**Ustalenia w kodzie** – punkty 1–4 i 7 przyjęte przez Grzegorza 7.12; komunikat trybu ręcznego mówi, skąd ograniczenie: „limit wg licznika aplikacji” albo „limit wg Google (HTTP 429)” (`ModelStatus.source_text`, test):

1. **Licznik liczy każde wysłane żądanie**, także zakończone 429 albo błędem sieci. Wolimy zatrzymać się za wcześnie niż za późno.
   Żądanie odrzucone przed wysłaniem (brak klucza, nasz licznik) się nie liczy.
2. **Nasz licznik blokuje przed wysłaniem w obu trybach.** Gdy licznik doszedł do RPD albo RPM, żądanie nie wychodzi; w trybie ręcznym
   od razu komunikat. Okno minuty jest przesuwne (60 s od każdego żądania). Nie wiem, czy Google liczy minutę tak samo – to ostrożniejszy wariant.
3. **Rodzaj 429** czytam z treści błędu Google (`QuotaFailure.violations[].quotaId` z „PerDay” / „PerMinute”, `RetryInfo.retryDelay`).
   Strona limitów Gemini (sprawdzona 7.12) tej treści nie opisuje, więc to nie jest pewne. Gdy rodzaju nie da się odczytać → blokada 60 s
   (albo dłużej, jeśli Google podał czas ponowienia, ale nie dalej niż do odnowienia dobowego). Stan „wyczerpany wg Google” = 429 dobowy
   przy naszym liczniku poniżej RPD.
4. **Tryb „Automatycznie”, inne błędy niż 429** (sieć, 5xx, zła odpowiedź) kończą pytanie bez próby następnego modelu – tylko limit
   uzasadnia przejście. Nigdy nie przechodzimy na model lokalny.
5. **Odnowienie w strefie Los Angeles**, wyświetlane w strefie zakładu: zwykle 9:00, w tygodniach różnej zmiany czasu (14–28.3.2027,
   31.10–7.11.2027) 8:00 – test.
6. **Id modeli** wziąłem z kolumny „endpoint” na stronie modeli Gemini (7.12): `gemini-3.8-flash`, `gemini-3.5-flash-lite`,
   `gemini-3.1-flash-lite` – wszystkie oznaczone jako stabilne. Nazwy w AI Studio u Grzegorza do porównania przy kluczu.
7. **Plik licznika**: `/var/lib/chat/cloud_quota.json`; wolumen dla usługi `chat` dopisuję w k8 (`docker-compose.yml`). Uszkodzony plik →
   licznik od zera z ostrzeżeniem w logu.
8. Panel (k6) dostaje gotowe teksty z `panel_rows()`: „3 / 20”, „1 / 5”, „9:00”, stan po polsku i dopisek
   „Liczone z zapytań tej aplikacji; dokładne dane w AI Studio”. **Kolejność ratunkowa** (decisions.md): w razie braku czasu w śr 9.12
   panel po powrocie, tryb „Automatycznie” zostaje.

## Reviewer k7 (7.12) i poprawki

| Pkt | Waga | Ustalenie | Poprawka |
| --- | --- | --- | --- |
| 1 | błąd | wyjątki po wysłaniu spoza `OSError` (np. `IncompleteRead`) i 429 z nietypową treścią szły bez `cloud_payload` i bez `earlier_attempts` (zasada 5) | `_post`: każdy wyjątek po wysłaniu → `ProviderError` z treścią; `quota_kind` odporne na zły typ; `CloudChoice` dopina `earlier_attempts` do każdego wyjątku |
| 2 | ryzyko | wyścig: sprawdzenie stanu i liczenie osobno – 5 pytań naraz przy RPD 1 dawało 5 żądań | `QuotaBook.reserve()` – sprawdzenie i liczenie pod jedną blokadą, wołane przez dostawcę tuż przed otwarciem połączenia (`before_send`) |
| 3 | ryzyko | `Infinity`/`NaN`/odległa blokada w pliku wyłączały chmurę; znaczniki z przyszłości trzymały limit | wczytuję tylko liczby skończone; blokada > 2 doby i znaczniki z przyszłości odpadają |
| 4 | ryzyko | zasada 5 dla `schema_text` i pól tekstowych historii zależy od routera | zastrzeżenie w decyzji 2 (wyżej); test dla k4/k5 w ich krokach |
| 5 | proces | notatka nieaktualna, nowe testy nieuruchomione | rozdział niżej |
| 6 | uwaga | błąd fabryki po 429 gubił wcześniejsze próby | fabryka w `try`, próby dopięte |
| 7 | uwaga | licznik liczył żądanie odrzucone przed wysłaniem (`now` bez strefy) | rezerwacja po złożeniu ładunku – nie liczy |
| 8 | uwaga | wpis próby po 429 dziedziczył narzędzie, okres i czas odpowiedzi końcowej | `attempt_entries` je zeruje |
| 9 | uwaga | „druga linia” w `_post` była stałą | `_post` sprawdza `cloud.enabled` z konfiguracji przy każdym wysłaniu |
| 10 | uwaga | alias `…-latest` przechodził jako „stabilny” | odrzucany w walidacji |
| 11 | uwaga (k8) | brak `/var/lib/chat` w obrazie – plik licznika zapisany przez root/nie zapisany | `Dockerfile`: katalog właściciela `chat`; w k6/k8 usługa `chat` jako **jeden proces** (licznik w pamięci jednego procesu) |

Każda poprawka ma test (`test_cloud_quota.py`, rozdz. „poprawki po reviewer k7”, `test_no_egress.py`, `test_chat_config.py`).

## Odpowiedzi Grzegorza do uwag reviewera (7.12) – wymagania dla następnych kroków

Zapisane też w rozdz. 3 `e6-k0-plan.md` (k4, k5, k6):

- **k6 – jeden proces:** `--workers 1` w `Dockerfile`, odmowa startu przy > 1 workerze, test polecenia startowego obrazu.
- **k4 – historia bez wyników:** element historii = typ {pytanie, wywołanie narzędzia} bez pola na wynik (`Exchange`); test: po odpowiedzi
  z liczbami następne pytanie w trybie chmury nie zawiera tych liczb w `cloud_payload`.
- **k5 – opis widoków tylko z metadanych:** nazwy kolumn i `COMMENT`, nigdy zapytania o dane; test: dwie bazy z różnymi danymi →
  identyczny tekst opisu.
- **Scalenie k7 do `main`:** po pytest z bazą na `aip-test`, budowie obrazu `chat` i krótkim raporcie k7 → review.

## Parametry żądania Gemini (ustalenia architekta 7.12, pkt B) – commit 5297c06

Źródło: dokumentacja Gemini czytana 7.12 – strona modelu `gemini-3.8-flash`, „What's new in Gemini 3.8” (odsyła do 3.6), strona
„Thinking” i opis API `generateContent` (adresy ai.google.dev przekierowują dziś na aistudio.google.com/docs i /api-reference).

| Co | Dokumentacja | Co zrobione |
|---|---|---|
| `temperature`, `topP`, `topK` | wycofane; opis API: od Gemini 3.6 Flash „silently ignored”; w kolejnych generacjach HTTP 400 | nie wysyłamy (było `temperature: 0`) |
| `candidateCount` | nieobsługiwane od Gemini 3 | nie wysyłaliśmy i nie wysyłamy |
| Poziom myślenia | `generationConfig.thinkingConfig.thinkingLevel`, enum `MINIMAL` / `LOW` / `MEDIUM` / `HIGH`; 3.8 Flash: domyślnie `medium`, `minimal` zwraca błąd → najniższy `low`; 3.5 i 3.1 Flash-Lite: `minimal` | pole `thinking` przy każdym modelu w `cloud.models` (wymagane, walidowane): 3.8 Flash `low`, oba Flash-Lite `minimal`; wysyłane małymi literami (decyzja 7.12, niżej) |
| Tokeny myślenia | `usageMetadata.thoughtsTokenCount`, liczone jako wyjście | `output_tokens` w `chat_log` = odpowiedź + myślenie |

Testy na atrapie HTTP (`test_cloud.py`): w `generationConfig` nie ma żadnego parametru próbkowania, jest `thinkingLevel` modelu – dla
wyboru narzędzia i dla SQL, w bajtach wysłanych; każdy model wysyła swój poziom; model bez `thinking` odrzucony przed wysłaniem;
tokeny myślenia doliczone. `test_chat_config.py`: brak / zła wartość `thinking` i `temperature` przy modelu → błąd konfiguracji.

Niesprawdzone do prawdziwego wywołania (czw 10.12): czy Google przyjmuje `thinkingLevel` małymi literami i zachowanie
`thinkingLevel` na 3.1 Flash-Lite.

## Decyzje 7.12 (architekt + Grzegorz) – wielkość liter i czwartkowy test chmury

1. **`thinkingLevel` małymi literami** (`low` / `minimal`) – jak w przykładach kodu Google dla Gemini 3.8 Flash. Wielkie litery
   (enum z opisu API) tylko jako wartość zapasowa: `cloud.thinking_level_case: upper` w `config/chat.yaml`, zmiana ręczna.
   Kod nigdy sam nie przełącza wielkości liter ani pola schematu – po HTTP 400 jedno żądanie i błąd (test
   `test_thinking_level_case_is_never_switched_automatically`).
2. **Czwartkowy test chmury (zgoda Grzegorza): najwyżej 3 prawdziwe wywołania.**
   - Pierwsze z configiem jak w repo (`thinking_level_case: lower`, `response_schema_field: responseJsonSchema`).
   - Drugie i trzecie **tylko po HTTP 400 dotyczącym formatu** – wielkości liter `thinkingLevel` albo pola schematu
     (`responseJsonSchema` / `responseSchema`) – i po zmianie **jednej** wartości w configu przed każdym z nich.
   - Za każdym razem to samo pytanie testowe i ten sam schemat; każde wywołanie w `chat_log` (`sent_to_cloud`, `cloud_payload`).
   - Inny błąd niż 400 formatu (401/403, 429, 5xx, brak połączenia, 400 o czymś innym) → stop i raport, bez kolejnych wywołań.

**Sekrety (pkt C):** w produkcyjnym `.env` na IPC są już hasła ról czatu, Basic Auth i `GEMINI_API_KEY` (wpisał Grzegorz; `.env` nie
czytam). Klucz Gemini będzie wymieniony przed czwartkiem – kod czyta go ze zmiennej środowiska, a Compose wczytuje `.env` przy tworzeniu kontenera – po wymianie `docker compose up -d chat` (sam `restart` nie wystarczy).

## Co uruchomione (stan 7.12, po poprawkach)

- `tests/chat` bez bazy w kontenerze `aip-pytest:local` z `--network none` na IPC (poza projektem `aip-test`): po zmianie parametrów
  Gemini i wielkości liter **328 passed** (bez `test_tools_db.py` – wymaga bazy).
- **Nie uruchomione:** pełny pytest na `aip-test` (z bazą, w tym `test_tools_db.py` i testy 021), budowa obrazu `chat` z nowym
  `Dockerfile`, zapis do prawdziwej `chat_log` rolą `app_chat_log`, kontener `chat` w sieci bez wyjścia (śr 9.12), prawdziwe wywołanie
  Gemini (jedno, ręcznie, za zgodą Grzegorza, czw 10.12).
