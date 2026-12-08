# E6 k5 – ścieżka SQL (raport, 8.12.2026)

Commit na `main`: `f8f08ff` (kod i testy). Produkcja bez zmian. Poprawki 1–3 z review k4b: `1d1fed2`
(„maszyny” tylko z czasownikiem w l. mnogiej / wszystkie–które–jakie–te–obie, nazwane urządzenie ma pierwszeństwo, kanonizacja
zdarzeń otwartych w katalogu, komunikat „Model się uruchamia (ok. 3–4 min)”).

## Co zrobione

- **Walidator** `chat/sqlpath.py` (sqlglot 30.38.0 przypięty):
  - jedno polecenie bez komentarzy (jeden średnik na końcu zdejmowany – gemma3:4b go dopisuje);
  - SELECT / UNION / CTE, bez RECURSIVE; w całym drzewie bez DML, DDL, COPY, INTO, FOR UPDATE, VALUES, LATERAL, `OPERATOR()`, parametrów;
  - relacje: tylko widoki `chat_*` z opisu, rozstrzygane według zasięgu CTE jak w PostgreSQL;
  - funkcje i rzutowania z listy dozwolonych (U1 a); `numeric(p, s)` jako jedyny typ z parametrem;
  - LIMIT ≤ 500 dopisany albo zmniejszony; wykonywany jest tekst wygenerowany ze sprawdzonego drzewa.
- **Wykonanie** (U1 b): nowe połączenie `app_chat_sql` na każde zapytanie, `READ ONLY`, `SET LOCAL statement_timeout`, ROLLBACK.
  `migrate.py` (U1 c): `work_mem 16MB`, `temp_file_limit 256MB` dla `app_chat_sql`.
- **Router**:
  - przebieg: model pisze SELECT → walidator → baza;
  - błąd → jedna poprawka: model lokalny dostaje swoje zapytanie i komunikat, chmura sam komunikat; do modelu idzie tylko
    komunikat walidatora albo SQLSTATE ze stałym opisem;
  - błąd połączenia kończy się od razu „nie umiem odpowiedzieć”;
  - wynik: szablon z tabelą ≤ 20 wierszy, „Pewność: średnia”, zapytanie pod odpowiedzią;
  - chat_log: `path = sql`, `confidence = medium`, `tool_args.attempts`;
  - pkt 4 review k4: ranking z jednym urządzeniem → ścieżka SQL (`routed_from: ranking`);
  - komunikat `SQL_WAIT` przez `progress` (dla strony k6).
- **Daty okresu w pytaniu SQL** (po pomiarze): gemma3:4b pisała rok 2023 mimo „Now:”. Kod dopisuje za pytaniem daty okresu
  ze słownika D2. Dla samej nazwy miesiąca („3 dni listopada”) działa osobna funkcja `month_named` – router bez zmian.
- **Opis widoków** tylko z `pg_catalog` (nazwy, typy, COMMENT). Test: baza z danymi i pusta → identyczny tekst.
- **N4 a**: komunikat systemowy promptu SQL = prefiks routera bajt w bajt, reguły i widoki za nim, „Now:” i pytanie na końcu.
- **Zasada 8**: kontrola po normalizacji (`prognoza_awarii`, cudzysłowy, bez polskich znaków), także w aliasach kolumn.
- **Harness**: tryb `mode: sql` porównuje wartości, a nie nazwy kolumn, i dopuszcza remisy. Q18, Q18a, Q18b mają `fake_sql`
  i zapytania wzorcowe.

## Testy (IPC)

- Bez bazy: **703 passed, 2 skipped**. Walidator: 59 prób obejścia, wszystkie odrzucone, plus 19 dozwolonych zapytań.
- Z bazą (`aip-test`): **178 passed, 2 skipped**.
  - Druga linia: 20 obejść bez walidatora → odmawia baza (42501 / 25006 / 42883 / 57014). Wyjątek: tabele katalogu z SELECT
    dla PUBLIC (`pg_roles`, `pg_proc`) – baza ich nie zatrzyma, osobny test to pokazuje; blokuje je tylko walidator.
  - Blokada doradcza nie przeżywa zapytania; duże sortowanie kończy się 53400 po 3,5 s, a baza działa dalej.
  - Profil tygodniowy L4 (28 dni): 0,15 s.
  - Atrapa Q01–Q20: **20/20**.
- Reviewer znalazł 3 blokujące i 4 ważne. Wszystkie poprawione, z testami:
  - B1: obejście przez nazwę CTE (`WITH pg_roles AS (SELECT * FROM pg_roles)`);
  - B2: błąd połączenia kończył się wyjątkiem bez wpisu w chat_log;
  - B3: RecursionError z parsera;
  - W1–W3: aliasy z `_`, `char(10485760)`, `OPERATOR()`.

## Tokeny (Ollama 0.40.21, `aip-bench`, zimna pamięć, `prompt_eval_count`)

| model | prefiks | router | router + 6 wymian | SQL | SQL + poprawka |
|---|---|---|---|---|---|
| gemma3:4b | 2 683 | 2 751 | 3 174 | 5 562 | 5 637 |
| qwen2.5:3b | 2 527 | 2 599 | 3 024 | 5 534 | 5 603 |
| llama3.2:3b | 2 539 | 2 605 | 3 028 | 5 488 | 5 554 |

**Zapas do num_ctx 8192:**
- router z 6 wymianami: ok. 5 000 tokenów;
- SQL z poprawką (najgorszy przypadek, gemma) i 300 na odpowiedź: ok. **2 250**.

## Ścieżka SQL na modelu (informacyjnie, zegar zamrożony)

- **gemma3:4b:**
  - Q18 poprawnie, liczby zgodne z referencją;
  - Q18a: poprawny SQL, ale liczy doby zamiast dni tygodnia;
  - Q18b: router wybrał `energy_summary`.
- **qwen2.5:3b:** Q18, Q18a, Q18b – router za każdym razem wybrał `energy_summary`.
- **llama3.2:3b:** Q18 – router błędny.
- **Czas ścieżki SQL: ok. 190 s na ciepło** (Q18a), 446 s ze startem modelu. **Cel p95 ≤ 90 s nie jest spełniony.**
  - Wspólny prefiks działa: SQL po routerze 206 s, na zimno 395 s; różnica ≈ czas prefiksu.
  - Reguły i opis widoków (ok. 2 900 tokenów, ok. 170 s) są liczone przy każdym pytaniu SQL od nowa, bo Ollama
    (`NUM_PARALLEL 1`) trzyma w pamięci tylko ostatni prompt, czyli prompt routera.

## Pytania do decyzji (przed zamrożeniem promptu, śr 18:00)

1. **Czas SQL.** Warianty:
   - (a) opis widoków w prefiksie wspólnym dla wszystkich wywołań. Prompt każdego pytania ok. 5,6 tys. tokenów; router na ciepło
     bez zmian; SQL na ciepło ≈ sama końcówka i generowanie; zimny start ok. 400 s raz, przy rozgrzewaniu. Zmienia prompt routera,
     więc Z6 do powtórki.
   - (b) `OLLAMA_NUM_PARALLEL 2`, drugi slot pamięci na prompt SQL. Dodatkowy RAM na kontekst do zmierzenia; pierwsze pytanie
     SQL po starcie dalej wolne.
   - (c) krótszy opis widoków – nowe COMMENT w migracji albo lista kolumn w configu.

   Rekomendacja: (a). Pomiar zrobię przed środą 18:00, jeśli „ok”.
2. Chmura na ścieżce SQL: jeden wpis chat_log z `cloud_payload = {"router": …, "sql": [...]}` i modelem każdej próby
   w `attempts`. Czy taki układ, czy osobne wpisy?
3. Pełny tekst błędu bazy zostaje lokalnie w `chat_log.error` / `attempts` (do modelu i chmury nie idzie). Może zawierać
   wartość z danych przy błędzie rzutowania. Zostawić?
4. Odstępstwa:
   - nazwy plików testów: `test_sql_validator.py` i `test_sql_db.py` zamiast `test_sql_bypass.py` i `test_sql_exec.py` z k0;
   - `EXISTS` dopuszczone (tabele podzapytania są sprawdzane).
