# E6 Z8 – porównanie modeli lokalnych (noc 8→9.12.2026)

**Warunki.** Kod `38f0793`: pliki zamrożone bez zmian od `52768c4` (`git diff` pusty). Do kopii dołożony `tests/chat_holdout.yaml`
(26 pytań, 4 849 B, sha256 `c7830be162114b89172e8d18e46f19627b2ed39a60d5660b7ac882e81c7c1e74`). Plik wchodzi do repo w tym commicie,
bez zmian. Środowisko: aip-test (dane testowe, zamrożony zegar) + Ollama z aip-bench: `NUM_PARALLEL 1`, ctx 8192, `cpus 4`,
`BENCH_CACHE_RAM=2048`. Sekcje: `questions,reserve,variants,holdout`. Start 23:39, koniec 03:13, rc=0 dla każdego modelu.
Logi na IPC: `~/z8/` (`<model>.log`, `mem.log` co 60 s, `<model>.cache.log`).

| Model | Q01–Q20 (a–d) | R1–R5 | Warianty P7 | Holdout (a, b) | Mediana / maks. | Przebieg | Szczyt RAM Ollamy | Min. `MemAvailable` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **gemma3:4b** | **19/20** | 4/5 | **33/40** | **22/26** | 15,7 / 296 s | 68 min | 5 385 MiB | 6 730 MiB |
| qwen2.5:3b | 14/20 | 4/5 | 24/40 | 20/26 | 16,6 / 363 s | 67 min | 2 680 MiB | 9 482 MiB |
| llama3.2:3b | 11/20 | 3/5 | 22/40 | 19/26 | 23,1 / 327 s | 78 min | 3 913 MiB | 8 340 MiB |

W logu llama-server każdego modelu jest `size limit: 2048 MiB` i ani jednego usunięcia wpisu z pamięci promptów.
Pierwsze pytanie po załadowaniu modelu (Q01) trwa 175–205 s, bo prefiks jest liczony od zera. Dlatego rozgrzewanie przed `ready`
zostaje w k8.

## Chybienia

- **gemma3:4b.** Q01–Q20: tylko **Q18** – router wybrał `energy_summary` zamiast ścieżki SQL (ranking dni jednego urządzenia).
  W teście tokenów, w tym samym przebiegu, Q18 poszło ścieżką SQL (187 s, wynik poprawny). Wybór SQL dla Q18 jest więc niestabilny.
  - Holdout: H11 (`idle_off_hours` zamiast `state_periods`/SQL), H16 (`energy_summary` zamiast `measurement_stats`),
    H17 (`state_periods.state='vibration'` odrzucone przez walidację), H24 (`measurement_stats` zamiast SQL/`energy_summary`).
  - Warianty: Q05b, Q06b (fraza okresu), Q12a, Q14b (SQL zamiast `measurement_stats`, błąd po 296 s), Q18a/b, Q20b.
- **qwen2.5:3b.** Głównie argumenty spoza schematu, które walidacja odrzuca: `ranking` z `device` (Q04, Q05, H06, H07),
  `csv_report.metric='energy'`, `agg 'all'`. Do tego nadmiar `clarify` (Q06, H08, H12, H26) i Q18 → `energy_summary`.
- **llama3.2:3b.** Typy argumentów: napisy zamiast liczb i wartości logicznych (`events.open_only`, `pump_condition.history_days`,
  `ranking.top_n`), `compare` wewnątrz `period`, `data_quality` z urządzeniem `'null'`.
  Chybia całe grupy T5/T8/T9 (Q10–Q14, Q16).

Liczby w odpowiedziach zawsze pochodzą z bazy, nie od modelu. Złe wywołanie kończy się odrzuceniem przez walidację albo
dopytaniem; złe narzędzie daje poprawne liczby, ale odpowiedź na inne pytanie (to łapią kryteria a/b).

## Wniosek (do decyzji D14 – architekt + Grzegorz)

Rekomendacja: **gemma3:4b.** To jedyny kandydat powyżej progu 17/20 (19/20), ma najlepszy holdout (22/26 = 85 %) i warianty,
i najkrótszą medianę czasu. Kosztuje najwięcej RAM: szczyt 5 385 MiB, przy limicie `mem_limit` 7 168 MiB z k8 to zapas
ok. 1,8 GiB; `MemAvailable` hosta ≥ 6,5 GiB. qwen2.5:3b i llama3.2:3b są poniżej progu z powodów strukturalnych
(argumenty, typy), których nie poprawimy bez zmiany promptu, a ten jest zamrożony.

Ryzyko dla 20 pytań na produkcji (k8): Q18 może pójść do `energy_summary`, wtedy wynik 19/20 – nadal ≥ 17/20.
Czas na produkcji przy `cpus 3` porównam z tą tabelą (uwaga U2 z review k8).

## Pytania

1. D14: gemma3:4b jako `llm.default_model` w k8 – zgoda?
2. Niestabilny wybór SQL w Q18 i chybienia holdoutu (H11, H16, H17, H24): zostawiamy do po powrocie (prompt zamrożony),
   czy któreś z nich ma wejść przed k8?
