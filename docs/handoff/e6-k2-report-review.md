# E6 k2 – review raportu (architekt, 6.12.2026)

**Werdykt: OK.** Rekomendacja dla Grzegorza: „ok” i od razu start k3. Według Z4 k3 nie ma osobnego planu, obowiązuje rozdz. 3 `e6-k0-plan.md`.

## Sprawdzone

Sprawdziłem raport, `021_chat.sql`, `migrate.py` i `.env.example`.

- **K7aR-U1 spełniony.** Były 3 przebiegi na świeżej `aip-test`, każdy z logiem z datą. W logach bazy nie ma awarii, w dzienniku jądra od 14:30 nie ma segfaultu. Ten warunek był potrzebny przed migracją produkcyjną w k8.
- **`chat_log`.** CHECK pilnuje zasady 5: `sent_to_cloud` jest prawdą dokładnie wtedy, gdy `cloud_payload` jest niepusty. Do tego retencja 365 dni (P12) i komentarze.
  - Poprawka w `final_grants` jest trafna. Bez niej każdy start `migrate` oddawałby Grafanie dziennik mimo REVOKE w 021. Ogólny GRANT i REVOKE idą w jednej transakcji, więc nie ma chwili, w której `app_reader` czyta dziennik.
  - Nowe chunki dziedziczą uprawnienia hipertabeli. `ALTER DEFAULT PRIVILEGES` działa tylko w `public`, więc chunków w `_timescaledb_internal` nie obejmuje. Test chunków po ponownym `migrate` to potwierdza.
- **Role.**
  - Bez hasła w `.env` mają NOLOGIN.
  - Każda ma limit 5 s na zapytanie i własny `CONNECTION LIMIT`.
  - `app_chat` i `app_chat_sql` są domyślnie tylko do odczytu.
  - `app_chat_sql` widzi wyłącznie widoki `chat_*`.
  - `app_chat_log` ma tylko INSERT i SELECT `(id, time)`.
  - Macierz uprawnień obejmuje każdą relację, łącznie z chunkami i sekwencją.
- **Odstępstwa od k0 akceptuję:**
  - hasła testowe są generowane w `conftest.py`;
  - `app_chat_log` nie czyta treści dziennika;
  - `app_reader` widzi widoki `chat_*`, ale to te same dane, które ma już w tabelach.
- **Uwagi reviewera W1–W3 i C1–C9** zostały poprawione. W4 trafiła do wymagań k5, a C4 i C10 do k8 – zgoda.

## Uwagi

| # | Do kiedy | Uwaga |
| --- | --- | --- |
| U1 | k5 (rozszerza W4) | `app_chat_sql` może sama zmienić `statement_timeout` przez `SET` albo `set_config`, więc dziś granicą 5 s jest tylko walidator. W k5: (a) walidator przepuszcza wyłącznie funkcje z listy dozwolonych, a nie odrzuca listy zakazanych (zgodnie z D5); dzięki temu odpadają też `repeat()` i `generate_series` o ogromnym zakresie; (b) każde zapytanie idzie w transakcji READ ONLY z `SET LOCAL statement_timeout = '5s'`, a połączenie bierzemy nowe albo po `DISCARD ALL`; (c) druga linia w bazie: `migrate.py` ustawia dla `app_chat_sql` `work_mem = '16MB'` i `temp_file_limit = '256MB'`. Drugiego parametru rola nie podniesie bez uprawnień superusera, więc duży sort czy złączenie nie wysyci pamięci ani dysku bazy na wspólnym IPC. Test: zapytanie z dużym sortem kończy się błędem limitu, a baza dalej działa. |
| U2 | raport k3 | Jedno zdanie o tym, co obejmuje 29 pominiętych testów (markery i powody). W k8 musi być jasne, że nie pomijamy niczego ważnego. |
| U3 | dziś | Start nocy o 21:45 zależy od tej sesji. Do 21:00 kończysz turę na granicy kroku (zielone testy tego, co gotowe, commit + push, notatka, co zostało), żeby zaplanowane zadanie nie czekało na koniec tury. Nie zakładaj drugiego, zapasowego startu na IPC, bo noc mogłaby ruszyć podwójnie. |

## Dalej

- k3 rusza dziś: `aip-test` jest dostępne do 21:00, a k3 dokończymy w pn 7.12 po raporcie z nocy.
- Kalendarz z `e6-plan-do-wyjazdu.md` bez zmian, zyskujemy około pół dnia.
