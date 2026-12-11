# E6 – wdrożenie gałęzi `e6-po-powrocie` i pomiar (pt 11.12.2026)

Autor: Claude Code. Krok 3 i 4 planu v2 (zgoda Grzegorza 11.12). **Produkcja: `e18b1e4`** (merge `--no-ff` gałęzi `cf3ada1`).
Prompt zamrożony: stały prefiks `docs/handoff/e6-prompt-prefix-e18b1e4.txt`, SHA-256 (bez końcowego `\n`)
`b244ea0e049246d852979f3006a0ed10fc190148b88632b67d65d710af3e13ca`, 9127 znaków – na tej wersji architekt pisze nowy zbiór niewidziany.

## A i B (tylko odczyt)

- **A – klucz Gemini:** test szedł na **nowym kluczu**. `.env` zmieniony 09:13:59 (sama data modyfikacji, treści nie czytałem);
  w fazie 1 compose wypisał `Container aip-chat Recreate / Recreated` o 09:17:45, a zmienne z `.env` wchodzą przy tworzeniu kontenera.
- **B – co zwrócił Gemini:** **nie da się ustalić** kontem z pkt 10. `app_chat_log` ma SELECT tylko na `id` i `time` (audyt U4);
  widać 3 wpisy z testu (34–36). Obie możliwości (brak urządzenia albo jedno zgadnięte, niewymienione w pytaniu) dają w k8 ten sam
  komunikat i te same przyciski; poprawka `cf3ada1` obsługuje obie (sprawdzone niżej – „WSZYSTKIE” → `device: all`).

## Krok 3 – wdrożenie

| Kontrola | Wynik |
| --- | --- |
| Stan przed (`~/dep/before-*`), tag | 16 kontenerów, `docker tag aip-chat:local aip-chat:k8` (`7415f446a623`) |
| Zależności, compose, config, db, analytics, simulator, grafana w diffie `be9aaf2..cf3ada1` | brak zmian |
| `git pull --ff-only` na IPC, `docker compose config` przed / po | `e18b1e4`; **brak różnicy**; `config/*.yaml` – skróty bez zmian |
| `docker compose build chat` | `pip install` i `COPY requirements.txt` **CACHED**, nic nie pobierane; nowy obraz `59c3def0e837` |
| `docker compose up -d --no-deps chat` | odtworzony tylko `aip-chat`; `ready` po **202 s** (nowy prefiks – rozgrzewanie) |
| Port / logowanie | `100.102.169.119:8080` tylko; bez logowania **401** |
| Pozostałe 15 kontenerów (aip-* i smartWARE) | ten sam `StartedAt` i `RestartCount` |
| Testy bez sieci (Konwencje) | **1038 passed, 2 skipped** |
| `mem-anon.sh` | wszystko „ok”; `aip-chat` 57 / 256 MiB, `aip-ollama` 4094 / 7168 MiB; `oom_kill` 0; `MemAvailable` 7,8 GB na koniec |

Uwaga: w katalogu `docs/images/etap6` leżały zrzuty 05 i 06 zapisane przez architekta (09:36, ta sama treść, większe pliki) –
zastąpiły moje kopie (`81ad6e2`), przed scaleniem.

## Krok 4 – pomiar na prawdziwym modelu (gemma3:4b, produkcja, tylko odczyt; zapis tylko `chat_log` 37–62)

| Pytanie | Czas | Wynik |
| --- | --- | --- |
| Pierwsze SQL po starcie (Q18) | **258,2 s** | ścieżka SQL, poprawne; **cel ≤ 150 s niespełniony** (k8: 255 s) |
| Q18 ×3 | 258 / 175 / 175 s | **3/3 ścieżką SQL** (`routed_from: ranking`), te same 3 dni |
| „Ile energii zużył pasteryzator w tym roku?” | 79,6 s | T1 `this_year`, 1.01–11.12 00:00 z danych dobowych; uwagi: „bez dzisiejszej doby”, „Dane w bazie obejmują 27 z 344 dób (od 14.11.2026)” |
| „Ile energii zużyły wczoraj wszystkie maszyny…” | 13,0 s | T1 `device: all`, 445,6 kWh, 499,77 zł – bez dopytania |
| „Jaki jest stan techniczny pompy P-101?” | 11,7 s | T7: alarm, 4,37 mm/s, szacowana liczba dni 2,9 (od 1,9 do 3,9), ok. 13.12 |
| **Harness 20 pytań** (`run-harness-prod.sh`) | mediana 16,0 s, p95 22,3 s, maks. 111,1 s (Q18) | **20/20** (k8 9.12: 17/20) |

**Warunek pozostawienia gałęzi spełniony:** 20/20 ≥ 17/20, żadne pytanie poprawne w k8 nie jest błędne. Q05, Q12, Q13 – błędne
w k8 – są teraz poprawne, ale głównie dzięki poprawce harnessu z 10.12 (frazy liczone z wyniku, remisy w dowolnej kolejności),
nie zmianie modelu. Stany pompy (a)/(b) sprawdzone na aip-test (raport `e6-pt-11-12-report.md`); na produkcji pojawią się w k7c.

## Zostaje

- Pierwsze pytanie SQL po starcie: 258 s przy celu 150 s – bez zmian względem k8; drugie i trzecie 175 s. Do decyzji (rozgrzewanie
  promptu SQL przy starcie albo przyjęcie czasu).
- Zrzuty Grzegorza (04, 07–11), nowy zbiór niewidziany (architekt, w nocy na `aip-bench`), review.
- Droga powrotu (gdyby była potrzebna): `docker tag aip-chat:k8 aip-chat:local && docker compose up -d --no-deps --force-recreate chat`;
  trwale `git revert -m 1 e18b1e4`.
- Czat i Ollama działają; Z3 (zatrzymanie) dziś wieczorem. Chmura wyłączona. Analytics, simulator, config pompy – bez zmian.
