# E6 k7 – notatka (kod bez bazy, praca równoległa wg Z7)

Data: 2026-12-07. Gałąź: `worktree-agent-a6ab978111cbd25b9`, bez scalenia do `main` (scalenie po review architekta).
Zakres: dostawca Gemini (O1), audyt w `chat_log` (zasada 5), „zero ruchu przy wyłączonej chmurze” (D9). Bez bazy, bez sieci,
bez prawdziwego wywołania Gemini. `config/`, `docker-compose.yml`, migracje – bez zmian. `.env.example` już miał `GEMINI_API_KEY=`.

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
   ale treść jest ta sama). Funkcja nie ma parametru na wynik. Historia przechodzi przez `catalog.validate` i dopuszcza tylko pola `tool`/`args`,
   więc wynik nie ma którędy wejść.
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

## Pytania

1. **`cloud.model`** w `config/chat.yaml` jest nadal `null`. Którego modelu Gemini użyć? Wybierz z listy w AI Studio przy zakładaniu klucza.
   W testach jest `gemini-test`.
2. **`responseJsonSchema`** (zwykły JSON Schema) zamiast starszego `responseSchema`. Nazwę pola i to, czy jest dostępna dla wybranego modelu,
   trzeba sprawdzić przy jedynym ręcznym wywołaniu. Jeśli wróci HTTP 400, przechodzimy na `responseSchema` z `strict_schema: true`,
   bo `responseSchema` nie przyjmuje obiektu `args` bez `properties`.
3. Czy `LLMReply` (decyzja 1) zostaje jako kontrakt dla k4 (`OllamaProvider`, `FakeProvider`)?
4. k5: przy poprawce SQL do chmury może pójść tylko komunikat walidatora, nigdy tekst błędu bazy. Zapisane w `base.py`. Potwierdzasz?
