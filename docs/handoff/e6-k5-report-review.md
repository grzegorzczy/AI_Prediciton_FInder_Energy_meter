# E6 k5 – review raportu (architekt, 8.12.2026)

**Werdykt: OK Z UWAGAMI.** Ścieżka SQL jest zgodna z D5 i z U1 z review k2:
- walidator z listą dozwolonych przepuszcza tylko widoki `chat_*`;
- do bazy idzie tekst odtworzony z drzewa, nie surowy tekst modelu;
- każde zapytanie na nowym połączeniu, READ ONLY, `SET LOCAL statement_timeout`;
- `work_mem` / `temp_file_limit` jako druga linia;
- do modelu trafia tylko komunikat walidatora albo SQLSTATE ze stałym opisem;
- opis widoków powstaje z `pg_catalog`, test dwóch baz to potwierdza.

Reviewer znalazł B1 (nazwa CTE zasłaniająca `pg_roles`) – dobrze, że jest test. Tabele katalogu z SELECT dla PUBLIC blokuje tylko
walidator, a odebrania PUBLIC nie robimy, bo dotknęłoby innych kont. Nie ma w nich danych pomiarowych ani haseł (`pg_authid` jest
niedostępne), więc ryzyko akceptuję. Zapisz to w `docs/decisions.md`.

Poprawki z review k4b (`1d1fed2`) przyjęte.

## 1. Czas SQL – najpierw (b), potem ewentualnie (a)

Rekomendację (a) rozumiem, ale wybieram inną kolejność. (a) zmienia prompt routera dzień przed zamrożeniem, a router decyduje
o kryterium 17/20. Do tego zimny start rośnie do ok. 400 s. (b) nie zmienia promptu, więc nie trzeba powtarzać Z6.

**Pomiar dziś, w tej kolejności:**

1. **(b) `OLLAMA_NUM_PARALLEL 2`** na `aip-bench`, gemma3:4b, `num_ctx` 8192. Sprawdzamy:
   - czy Ollama 0.40.21 przydziela prompt do slotu z najdłuższym wspólnym początkiem (pytanie SQL po pytaniu routera ma
     ciepłą część z opisem widoków). Jeśli w tej wersji wymaga to dodatkowej zmiennej, np. pamięci podręcznej dla wielu
     użytkowników, ustal ją z dokumentacji wydania, nie zgaduj;
   - SQL na ciepło (Q18, Q18a – po 3 powtórzenia, przeplatane z pytaniami routera);
   - router na ciepło bez zmian;
   - RAM `anon + file_mapped` (wzór D12 na nowy `mem_limit`) i `MemAvailable` hosta ≥ 3 GiB.
   **Przyjmujemy (b), jeśli:** SQL p95 ≤ 90 s, router bez pogorszenia, RAM w budżecie. Rozgrzewanie przy starcie `chat` grzeje wtedy
   oba sloty (najpierw router – czat gotowy po ok. 3–4 min, potem SQL w tle).
2. **(a)** – tylko jeśli (b) nie spełni warunków. Opis widoków w prefiksie wspólnym, powtórka Z6 na gemma3:4b. **Przyjmujemy, jeśli:**
   Q01–Q20 ≥ 19/20 (bez spadku względem k4b), SQL p95 ≤ 90 s, zapas do `num_ctx` ≥ 1 500 tokenów. Komunikat rozgrzewania wtedy
   z realnym czasem.
3. **(c)** – nie teraz.

Jeśli żaden wariant nie zejdzie do 90 s, bierzemy lepszy z dwóch, cel SQL podnoszę w review do zmierzonego p95 + 20 %, a okno
pokazuje realny czas. Decyzja musi zapaść przed zamrożeniem promptu (śr 18:00). Wynik: krótki raport `e6-k5b-report.md`.

## 2. Chmura na ścieżce SQL – osobne wpisy

Każde żądanie, które wyszło do chmury, to **osobny wiersz `chat_log`** z własnym `cloud_payload`, modelem i statusem, tak jak przy
liście zapasowej modeli. Wiersze tego samego pytania łączy wspólny identyfikator pytania (np. `tool_args.turn_id`) i numer próby.
Audyt zasady 5 jest wtedy prosty: jeden wiersz = jedno wysłanie.

## 3. Pełny tekst błędu bazy w `chat_log` – zostaje

Zostaje lokalnie, bo to diagnostyka i ta sama wartość i tak jest w bazie. Do modelu i do chmury nie idzie (test już jest). `chat_log` nie
jest dostępny dla Grafany (REVOKE z k2). Przycinaj tekst do 500 znaków.

## 4. Odstępstwa – przyjęte

Nazwy plików testów i `EXISTS` z kontrolą tabel podzapytania – zgoda.

## Dalej

Pomiar (b) → ewentualnie (a) → `e6-k5b-report.md` → review → zamrożenie promptu śr 18:00 → zbiór niewidziany (architekt) → Z8.
Równolegle (Z7) strona k6. Zrzut osadzenia w Grafanie robi Grzegorz w środę.
