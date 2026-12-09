# E6 k8 – wdrożenie czatu na produkcję (śr 9.12.2026)

**Wdrożone (D14, gemma3:4b):** commit A `dfc12f3` (+ poprawki `933d8cc`, `56ee476`) – migracja 021, `ollama`, `chat`; commit B
`7c99a17` + `0e9c93e` – Grafana z pulpitem „Czat AI”. Produkcja na `7326f8b` (uruchamiacz harnessu, bez zmian usług).
Kroki 4.1–4.6 bez odstępstw: schemat sprzed 021 w `~/aip-backup/schema-before-021-20261209-1008.sql` (U1); po każdym kroku
`RestartCount` / `StartedAt` reszty bez zmian (U3), baza bez restartu, real 19,4–19,7 wiersza/s, smartWARE nietknięty.
Czat `ready` po 199 s, port tylko `100.102.169.119:8080`, 401 bez logowania. Logi i stany: `~/k8/` na IPC.

## 4.7–4.8: 20 pytań na produkcji (start 13:58:49, `tests/run-harness-prod.sh`, przebieg 558 s)

**Kryterium 17/20** (próg 17/20); (a) narzędzie i (b) parametry **20/20**. Chybienia to oczekiwania zapisane pod dane testowe:
Q05 – w listopadzie na produkcji 0 min biegu jałowego (brak „zł”, kolejność remisu dowolna); Q12 – pompa ma otwarty alarm
z trendu, oczekiwano „ostrzeżenie”; Q13 – przedział produkcji zamknięty (4,1–6,1 dnia), oczekiwano „otwarty z góry”.
Liczby (c) Q12 i Q13 zgodne z referencją. 4 frazy z datą (Q01, Q07, Q09) pominięte jawnie – pisane pod zegar testowy 2.12.

| U2 (`cpus 3` wobec `cpus 4` w Z8) | Produkcja | Z8 | Różnica |
| --- | --- | --- | --- |
| Q01–Q20 bez SQL: mediana / p95 | 16,4 / 22,5 s | 16,3 / 22,5 s | ≈ 0 % |
| Q18, ścieżka SQL | **255,1 s** | 186,9 s | **+36 %** |

Czasy narzędzi pytanie po pytaniu takie same jak w Z8 – Ollama używała średnio 2,8 rdzenia, limit 3 nie hamuje. **Q18 > 20 %
i > cel p95 150 s:** pierwsze pytanie SQL od startu usługi (rozgrzewanie obejmuje tylko prompt routera); w Z8 SQL szło po
wcześniejszych pytaniach SQL. `cpus` nie zmieniam. Propozycja na listę „po powrocie”: rozgrzewać też prompt SQL.

**RAM / CPU (39 próbek co 15 s):** Ollama `anon + file_mapped` maks. 5 020 MiB (70 % z 7 168), `oom_kill` 0, `pgmajfault` +1,
min. `MemAvailable` 7 608 MiB; czat 58 MiB (szczyt 98), Grafana 305 MiB. Połączenia w limitach ról (`app_chat` 2/3, `app_chat_log` 2/2).

**Test sieci (chmura wyłączona):** Ollama bez trasy domyślnej, połączenie z 1.1.1.1:443 → „Network is unreachable”. Czat przy
pytaniu (gniazda co 0,2 s): tylko baza `172.31.50.3:5432` i Ollama `172.31.51.2:11434`; `172.31.50.1` to ruch przychodzący na 8080.

## Test Gemini (14:19–17:01, `cloud.enabled: true` tylko lokalnie na IPC, klucz bez zmian od 7.12)

3 wywołania, wszystkie Gemini 3.8 Flash (licznik 3/20): `chat_log` 28 – HTTP 503 (Google przeciążony) po 1 s; 29 – pompa,
14 s (wynik widział Grzegorz; konto zapisu nie czyta treści); 33 – „Czy dziś były przerwy w danych?” – brak odpowiedzi w 30 s
(limit klienta). Łączność IPC z `generativelanguage.googleapis.com` sprawdzona bez klucza: TLS 0,17 s – to nie sieć ani klucz.
Podgląd przed wysłaniem działał (zrzut). **Chmura wyłączona 17:01:** `git checkout` configu, czat odtworzony, `ready`,
`/api/status` → `cloud.enabled: false`, `git status` czysty (poza `.env.bak-*`, `.env.save`), hash configu = sprzed testu.

## chat_log (U4): przed k8 0, po 33

1–3 Grzegorz (13:48–13:51) · 4–6 przerwany pierwszy przebieg (błąd mojego uruchamiacza, poprawka `7326f8b`) · **7–26 oficjalne
20 pytań** · 27 test sieci · 28, 29, 33 chmura · 30–32 Grzegorz, model lokalny (16:55–16:56).

## Błędy po drodze

`copy-ollama-model.sh` bez `-i` kopiował nic i kończył rc 0 – poprawka `933d8cc` (`-i` + kontrola manifestu), skopiowane 7 blobów,
ID `01e634c54b8d` po obu stronach. Odpowiedź „w skali roku” (wpis 32) dostała bieżący miesiąc bez słowa – czat nie ma okresu „rok”.

## Zrzuty (U5) – Grzegorz

Są: `e6-k8-01-czat-w-grafanie.png`, `e6-k8-02-czat-osobne-okno.png`, `e6-k8-03-odpowiedzi-i-watek.png`.
Do zrobienia / zapisania: `e6-k8-04-podglad-chmury.png` (jest w czacie z 14:25), `e6-k8-05-blad-chmury.png` (503 albo brak
połączenia), `e6-k8-06-limity-chmury.png` (3/20), dopytanie przyciskami, ścieżka SQL z komunikatem, odmowa. Odpowiedź Gemini –
tylko jeśli wpis 29 dał odpowiedź; inaczej przy kolejnej okazji (limit testu 3 wywołania zużyty).

Lista „po powrocie” z k8 – `docs/decisions.md` („E6 k8 – po powrocie”). `config/chat.yaml`: poprawione dwa nieaktualne komentarze
(„tymczasowo”, `dashboards-chat`), bez zmian wartości.
