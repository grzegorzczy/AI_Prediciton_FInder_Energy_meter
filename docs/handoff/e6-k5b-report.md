# E6 k5b – czas ścieżki SQL: pomiar (b) i wariantów (raport, 8.12.2026)

**Wynik: (b) `OLLAMA_NUM_PARALLEL 2` nie spełnia warunków** – SQL p95 125 s, tyle samo co przy jednym slocie. Pomiar pokazał inną
dźwignię: **`num_batch 256` daje SQL ≤ 72 s bez zmiany promptu**, ale w 2 z 3 rund router wysłał Q18 do `energy_summary`.
Proszę o decyzję przed zamrożeniem promptu (śr 18:00).

## Jak działa Ollama 0.40.21 (z kodu wydania, nie z domysłu)

- Ollama uruchamia `llama-server` z llama.cpp `b12973` (`LLAMA_CPP_VERSION`): `-c 16384 -np 2` daje 8192 tokeny na slot.
  `ollama serve --help` nie ma zmiennej typu „pamięć podręczna dla wielu użytkowników”. Poza `NUM_PARALLEL` nie ma czego włączać.
- **Wybór slotu** (`server-slot-sched.cpp`): wygrywa slot o najdłuższym wspólnym początku (próg 0,1), potem pusty, potem najdawniej
  użyty. Prompt SQL zaczyna się prefiksem routera (N4 a), więc w logu zawsze widać `selected slot by LCP similarity` → slot 0.
  **Slot 1 nie został użyty ani razu.**
- **Pamięć promptów w RAM** (`--cache-ram`, domyślnie 8192 MiB) zapisuje i przywraca stany slotów. To ona skraca SQL z ok. 190 s (k5)
  do ok. 123 s, także przy jednym slocie.
- **gemma3 ma okno przesuwne (SWA)**, więc stan da się odtworzyć tylko w punkcie kontrolnym. Ostatni wypada `4 + ub` tokenów przed
  końcem promptu, przy domyślnym `-ub 1024`. Każde pytanie SQL liczy więc od nowa ok. 1 020 tokenów (ok. 75 s) i pisze zapytanie
  (20–30 s). `num_batch` (opcja Ollamy → `-b/-ub`) przesuwa ten punkt.

## Pomiar

Warunki: `aip-bench` + `aip-test`, gemma3:4b, `num_ctx` 8192, rozgrzewanie (router, potem SQL), 3 rundy: Q01, Q18, Q08, Q18a.
Czasy to całe pytanie (router + SQL + baza). SQL liczony tylko z pytań, które poszły ścieżką SQL (p95 przy n ≤ 6 = maksimum).
RAM to `anon + file_mapped` kontenera Ollamy (szczyt), przy działającej produkcji. Test `test_k5b_sql_latency_with_slots`,
skrypt `tests/k5b-measure.sh`.

| wariant | SQL ciepło: n, mediana / maks. | router (rundy 2–3) | RAM szczyt | MemAvailable min. | uwagi |
| --- | --- | --- | --- | --- | --- |
| NP 1, wspólny prefiks (stan k5) | 6, 123 / 127 s | 14 / 15 s | 5 718 MiB | 6 479 MiB | odniesienie |
| **(b)** NP 2, wspólny prefiks | 6, 121 / 125 s | 14 / 14 s | 6 111 MiB | 6 054 MiB | slot 1 pusty |
| NP 2, prompt SQL z własnym początkiem | 5, 84 / 629 s | 15 / 76 s | **7 092 MiB** | 5 066 MiB | **OOM** (zabity llama-server, zimny start) |
| NP 2, własny początek, `num_batch 256` | 5, 58 / 656 s | 11 / 14 s | **7 025 MiB** | 5 075 MiB | **OOM** jak wyżej |
| **NP 1, wspólny prefiks, `num_batch 256`** | **4, 69 / 72 s** | 14 / 15 s | **5 265 MiB** | 6 889 MiB | Q18 → `energy_summary` w r1 i r3 |

- Pierwsza runda po rozgrzaniu: router 75–82 s przy `ub 1024`, 27 s przy `ub 256`. Rozgrzewanie: router ok. 205 s, potem SQL
  ok. 235 s (oba `ub`). Zimne liczenie promptu przy `ub 256` jest wolniejsze o ok. 2,5 %.
- W pamięci RAM leżał najwyżej 1 stan (≤ 982 MiB). Limit `--cache-ram` 8 GiB jest jednak większy niż `mem_limit` 6 144 MiB z k8:
  przy wielu rozmowach z różną historią stanów może być więcej (OOM jak w wierszach z własnym początkiem).
- Q18a: zła odpowiedź we wszystkich wariantach z domyślnym `ub` – model liczy doby zamiast dni tygodnia (jakość, nie czas – Z8).

## Wnioski i propozycja

1. **(b) odrzucam:** zero zysku i +390 MiB RAM. Rozdzielenie slotów (własny początek promptu SQL) kończy się OOM.
2. **Propozycja (d): `num_batch: 256` w `config/chat.yaml` (`llm`)** – opcja ładowania modelu, nie prompt. Spełnia SQL ≤ 90 s,
   router bez pogorszenia czasu i RAM w budżecie. Zmienia jednak arytmetykę modelu (inny podział na partie). Q18 jest dla gemmy decyzją
   na granicy: przy `ub 1024` 3/3 trafień, przy `ub 256` 1/3. **Warunek przyjęcia jak dla (a): powtórka Z6 na gemma3:4b
   z `num_batch 256`, Q01–Q20 ≥ 19/20.** Zmiana kodu: `OllamaProvider` przekazuje `num_batch` z configu (dziś tylko `num_ctx`,
   `num_thread`) + test. Z6 trwa ok. 1 h na `aip-test`.
3. Jeśli Z6 z (d) da < 19/20 → (a) wg review albo zostaje stan k5 (SQL ok. 125 s, cel = p95 + 20 % ≈ 150 s).
4. **Ryzyko RAM (dotyczy też stanu k5):** proponuję w k8 ograniczyć pamięć promptów llama-server zmienną `LLAMA_ARG_CACHE_RAM`
   (np. 1536 MiB). Ollama przekazuje `llama-server` całe środowisko (`llama_server.go`: `cmd.Env = os.Environ()`), a zmienną opisuje
   README llama.cpp b12973. Nie mierzyłem jej – do sprawdzenia przed k8.

## Pytania

1. Czy robię (d): zmiana w `OllamaProvider` + powtórka Z6 z `num_batch 256` dziś wieczorem, przed zamrożeniem?
2. Czy `LLAMA_ARG_CACHE_RAM` (wartość do pomiaru) wchodzi do planu k8?

**Przy okazji (z review k5, commit `996a449`):** osobny wiersz `chat_log` na każde wysłanie do chmury (`turn_id`, `attempt`),
błąd bazy przycięty do 500 znaków, wpis w `decisions.md` o tabelach katalogu. Testy bez bazy: 706 passed.
Strona k6 (Z7) gotowa na gałęzi `worktree-agent-ae93f4fc5e4210015` (`669502e`), niescalona – testy na `aip-test` i raport k6 osobno.
