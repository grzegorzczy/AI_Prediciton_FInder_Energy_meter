# E6 k2 – migracja 021: role czatu, widoki `chat_*`, `chat_log` (raport, 6.12.2026)

Plan: rozdz. 3 `e6-k0-plan.md` (k2), tryb wg `e6-plan-do-wyjazdu.md` (Z4, Z5). Wszystko tylko na `aip-test`; produkcja bez zmian.

## Co zrobione

- **`db/migrations/021_chat.sql`**:
  - `chat_log` (D11) jako hypertable z retencją 1 roku, z CHECK zasady 5: `sent_to_cloud` ⇔ niepusty obiekt `cloud_payload`;
  - 8 widoków `chat_*` z planu, z czasem lokalnym `*_local`, kWh i `COMMENT` po polsku na każdej kolumnie (także w `chat_log`);
  - uprawnienia wg D6 i `REVOKE ALL ON chat_log FROM app_reader`.
- **`db/migrate.py`**:
  - role `app_chat`, `app_chat_sql`, `app_chat_log`: LOGIN tylko z hasłem w env (inaczej NOLOGIN, jak `app_analytics`), 5 s na zapytanie, `CONNECTION LIMIT` 3/3/2, dwie pierwsze domyślnie tylko do odczytu;
  - **`final_grants` cofa SELECT `app_reader` na `chat_log`** w tej samej transakcji, co ogólny GRANT. Bez tego każdy start `migrate` oddawałby Grafanie dziennik, mimo REVOKE w 021.
- **`.env.example`**: `APP_CHAT_PASSWORD`, `APP_CHAT_SQL_PASSWORD`, `APP_CHAT_LOG_PASSWORD`, `CHAT_BASIC_USER` / `CHAT_BASIC_PASSWORD`, `GEMINI_API_KEY`. Usunięte stare `OLLAMA_MODEL`, `CHAT_SQL_TIMEOUT_MS`, `CLOUD_LLM_*` – te ustawienia są w `config/chat.yaml`.
- Dokumentacja:
  - `docs/data-model.md`: role, `chat_log`, widoki;
  - `docs/decisions.md`: plan do wyjazdu (Z1–Z7);
  - `e6-k0-plan.md`: uwagi do k5 i k8.

## Testy

- `tests/db/test_migration_021.py` – 23 testy:
  - macierz rola × każda relacja `public` × 7 uprawnień;
  - `app_chat_sql` bez dostępu do tabel bazowych, funkcji i chunków;
  - zapis rolami czytającymi odrzucany także po wyłączeniu read-only;
  - `app_chat_log` czyta tylko `id`, `time`;
  - timeout 5 s;
  - doba 25 h (00:30 i 01:30 UTC 25.10 → 02:30);
  - komentarze kolumn i brak słowa „awaria”;
  - idempotencja z ACL chunków;
  - NOLOGIN bez hasła;
  - **chunki `chat_log` zamknięte dla `app_reader` po ponownym `migrate`**.
- 3 przebiegi na świeżej `aip-test`: **wszystkie zielone, bez awarii bazy**
  - pełny zestaw repo **1398 passed, 29 skipped** (38:53, log `aip-test-db-20261206-143213.log`);
  - `tests/db` **197 passed, 3 skipped** ×2 (11:16 i 11:18, logi `aip-test-db-20261206-151124.log` i `-152256.log`);
  - w logach bazy 0 wpisów o zakończonym procesie lub trybie odzyskiwania;
  - w dzienniku jądra od 14:30 brak segfaultu (ostatnie znane z 2.12).
  - **Warunek K7aR-U1 dla 021 spełniony.** Każdy przebieg tworzy od zera kilkadziesiąt baz z pełnym zestawem migracji 001–021.
  - Przy okazji naprawione 2 porażki `test_data_windows` z k1 (commit `c87e080`).
- `tests/chat` lokalnie: 160 passed.

## `reviewer` (obowiązkowo – uprawnienia)

Brak błędów (B). Ważne uwagi:

| Uwaga | Co zrobiłem |
| --- | --- |
| W1 – nikt nie sprawdzał ACL chunków `chat_log` | test (przechodzi); REVOKE wprost zamiast bloku `DO`, w jednej transakcji z GRANT |
| W2 – komentarz `chat_tariffs.zone` „all = cała doba” był fałszywy (opłata mocowa) | poprawiony; komentarz widoku odsyła do ceny minuty |
| W3 – CHECK blokował `path = 'sql'` przy błędzie | `path` wymagane przy `ok`, dozwolone przy błędzie (audyt prób obejścia D5) |
| W4 – `app_chat_sql` może wołać `set_config`, `pg_advisory_lock`, `repeat` (PUBLIC) | wymaganie k5: lista funkcji walidatora, `SET LOCAL` + `DISCARD ALL` / nowe połączenie, test |

Drobne poprawione:
- C1: jedna transakcja;
- C2: pusty `cloud_payload` odrzucany;
- C3: `app_chat_log` – SELECT tylko `(id, time)`, bez indeksu sesji;
- C5: odwrotna asercja schematu wewnętrznego;
- C6: TRUNCATE / REFERENCES / TRIGGER, sekwencja, TEMP;
- C7: słownictwo zasady 8 w `chat_events.kind`;
- C9: `jumo-ipc-setup.md`.

Do k8: C4 (`APP_CHAT_*` w serwisie `migrate` z `:?`) i C10 (suma limitów połączeń). C8 (jednostki pompy w komentarzach) zostawiam: dziś jedna pompa, jednostki zgodne z `devices.yaml`.

## Odstępstwa od k0

- Hasła testowe ról czatu generuje `tests/conftest.py` (jak `app_analytics`), a nie `run-tests.sh`. `docker-compose.test.yml` dostanie je w k6, razem z usługą `chat`.
- `app_chat_log` czyta tylko `id`, `time` (D6: „SELECT własnych wierszy”). Treści dziennika czat nie czyta – historia rozmowy jest w karcie przeglądarki (D10).
- `app_reader` widzi widoki `chat_*` (domyślne uprawnienia `migrate.py`). To nieszkodliwe, bo widoki pokazują te same dane co tabele.

## Pytania

Brak. Sygnału o Alarmie krytycznym nie dostałem (Z1); produkcji nie sprawdzałem.
