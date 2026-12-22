# E6 – wdrożenie gałęzi `e6-poprawki-1` i pomiar (wt 22.12.2026)

Autor: Claude Code. Polecenie Grzegorza 22.12 (review `e6-poprawki-1-review.md`; decyzja: kończymy dziś, bez przebiegu na
`aip-bench` i bez próby `swa_full`). Procedura jak 11.12 (`e6-wdrozenie-11-12-report.md`).

**Wynik: warunek pozostawienia niespełniony (Q13) → powrót do `e18b1e4` o 12:59:58. Produkcja działa na obrazie sprzed
wdrożenia. Kroku 5 (holdout v2, 3 pytania ręczne) nie wykonano – zgodnie z poleceniem stop.**

## Kroki 1–3 – wdrożenie

| Kontrola | Wynik |
| --- | --- |
| Stan przed (`~/dep2212/`) | 17 kontenerów (`before-containers.txt`), smartWARE 7 (`before-smartware.txt`), `MemAvailable` 8,0 GiB; repo IPC czyste na `e18b1e4` |
| Tag | `docker tag aip-chat:local aip-chat:e18b1e4` → `59c3def0e837` |
| Zakres gałęzi | tylko `services/chat/src/chat/*` i `tests/*`; bez zależności, compose, config, db, analytics, simulator |
| Merge | `926a9a1` (`--no-ff`) na `main`, push; na IPC `git pull --ff-only` |
| `docker compose config` przed / po | brak różnic; `config/*.yaml` – skróty bez zmian; chmura `enabled: false` |
| `docker compose build chat` | `pip install` **CACHED**, nic nie pobierane; obraz `72d34eb28be3` |
| `up -d --no-deps --force-recreate chat` | 12:21:05; model gotowy po 84 s, prompt SQL rozgrzany 12:26:33 (ok. 5,5 min; limit 10 min) |
| Port / logowanie | `100.102.169.119:8080` tylko; bez logowania **401** |
| Pozostałe kontenery i smartWARE | ten sam `StartedAt`, `RestartCount` i obraz – zmienił się tylko `aip-chat` |
| Testy bez sieci (kod z repo IPC, `tests/chat`, bez testów z bazą) | **1081 passed, 2 skipped** |
| `mem-anon.sh` | `aip-chat` 57 / 256 MiB; **`aip-ollama` 5776 / 7168 MiB = 80,6 % (próg 80 %)**; `oom_kill` 0 – niżej |

## Krok 4 – 20 pytań (harness produkcyjny, `chat_log` 146–165)

| | 11.12 (`e18b1e4`) | 22.12 (`926a9a1`) |
| --- | --- | --- |
| Kryterium (a–d) | 20/20 | **19/20** |
| Błędne | – | **Q13** „Za ile dni drgania pompy przekroczą próg alarmowy?” |
| Czas | mediana 16,0 s, p95 22,3, maks. 111,1 (Q18) | mediana 17,2 s, p95 85,7 (Q01, pierwsze pytanie), maks. 117,8 (Q18) |

**Warunek „żadne pytanie poprawne 11.12 nie jest teraz błędne” – niespełniony → powrót** (`docker tag aip-chat:e18b1e4
aip-chat:local; docker compose up -d --no-deps --force-recreate chat`, 12:59:58).

Q13 – diagnoza (tylko odczyt, bez dodatkowych przebiegów na modelu):

| Część | Wynik | Przyczyna |
| --- | --- | --- |
| a, b (wybór narzędzia) | `idle_off_hours` zamiast `pump_condition` | wybór modelu. **Prompt i katalog bez zmian** (`git diff e18b1e4 926a9a1` dla `prompt.py`, `catalog.py`, `llm/ollama.py`, `aliases.py`, `config/` – pusty); różni się tylko linia „Now:”. Poprawki 2a–2d działają po wyborze modelu i nie dotyczą tego pytania |
| c, d (wartość i fraza) | `KeyError: 'trend'`, brak „Szacowana liczba dni…” | **dane, nie wersja**: próg drgań przekroczony 14.12 06:44, Alarm z trendu zamknięty – T7 nie podaje już szacowanej liczby dni. Tak samo 21.12 na `e18b1e4`: warianty Q13a / Q13b – narzędzie dobre, d = NIE z tego samego powodu |

Wniosek: Q13 w obecnym stanie pompy nie może przejść c / d na **żadnej** wersji; o porażce zdecydował wybór narzędzia
w jednym przebiegu. Czy `e18b1e4` dziś wybrałby `pump_condition` – nie sprawdzałem (dodatkowy przebieg na modelu poza
poleceniem).

## Po powrocie

| Kontrola | Wynik |
| --- | --- |
| Obraz `aip-chat` | `59c3def0e837` (= przed wdrożeniem) |
| Gotowość | model po 14 s, prompt SQL po 83 s (Ollama nie była restartowana) |
| Port / logowanie | 401 bez logowania |
| Pozostałe kontenery, smartWARE, config | bez zmian; chmura wyłączona |
| `mem-anon.sh` | `aip-chat` 57 MiB; `aip-ollama` 5311 / 7168 MiB (74,1 %); `oom_kill` 0; `MemAvailable` 8,0 GiB |

**`aip-ollama` ponad 80 %:** kontener Ollamy nie był odtwarzany (start 21.12 00:53). 21.12 po nocy było 4091 MiB; wzrost to
pamięć podręczna promptów i KV po dniu pracy (zrzuty Grzegorza, harness), szczyt = limit (`peak` liczy też pamięć podręczną),
bez OOM. Po powrocie 74,1 %. Do obserwacji, bez działania.

## Do decyzji (stan repo ≠ produkcja)

- **`main` zawiera merge `926a9a1`, a produkcja działa na obrazie `e18b1e4`.** Repo na IPC jest na `926a9a1`; kod czatu jest
  w obrazie, więc działa `e18b1e4`, ale **następny `docker compose build chat` wdrożyłby poprawki**. Możliwości:
  (a) `git revert -m 1 926a9a1` na `main` (stan repo = produkcja; poprawki zostają na gałęzi);
  (b) zostawić `main`, a kryterium dla Q13 przepisać na stan pompy po przekroczeniu progu (dziś pytanie zakłada, że
  progu jeszcze nie ma) i powtórzyć krok 4.
- Holdout v2 i 3 pytania ręczne (krok 5) – niewykonane; skrypt gotowy w `~/dep2212/holdout_dep.py` (plik holdoutu w repo
  IPC: SHA-256 `5f51726e3a938ae7…`).

Pliki na IPC: `~/dep2212/` (stan przed / po / po powrocie, `build.log`, `harness-prod.log`, `compose-*.yml`).
Analytics, simulator, config pompy – bez zmian i restartów. Bez chmury, `.env`, `sudo`; IPC i Docker bez restartu.
