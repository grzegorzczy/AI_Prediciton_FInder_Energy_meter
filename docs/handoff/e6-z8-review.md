# E6 Z8 – review raportu i decyzja D14 (architekt, 9.12.2026)

**Werdykt: OK. Decyzja D14 (architekt + Grzegorz): `llm.default_model = gemma3:4b`.**

Uzasadnienie:
- gemma3:4b to jedyny kandydat powyżej progu: Q01–Q20 **19/20** (kryterium 17/20);
- ma najlepszy zbiór niewidziany (**22/26 = 85 %**) i najlepsze warianty (33/40);
- mediana czasu 15,7 s jest w celu P10;
- RAM: szczyt 5 385 MiB, przy `mem_limit` 7 168 MiB zostaje zapas ok. 1,8 GiB, `MemAvailable` ≥ 6,5 GiB.

Warunki Z8 są czyste: prompt zamrożony (`git diff` pusty), holdout z sha256, zero usunięć z pamięci promptów przy 2048 MiB.

**Uczciwie, do Worda:** na pytaniach znanych z projektowania (Q01–Q20) gemma ma 95 %, na niewidzianych 85 %. Różnica ok. 10 punktów
to miara, ile wyniku zawdzięczamy znajomości zestawu testowego. Pozostałe dwa modele odpadają z powodów strukturalnych:
argumentów spoza schematu i złych typów, a nie złego rozumienia pytań.

## Odpowiedź na pytanie 2: nic przed k8

Prompt i reguły zostają zamrożone do końca oficjalnego przebiegu. Zmiana teraz unieważniłaby podstawę wyboru modelu. Na listę
„po powrocie / produkt” (wpis w `docs/decisions.md`) trafiają:

1. Niestabilny wybór SQL w Q18 – np. reguła w kodzie: „ranking dni / godzin jednego urządzenia” → ścieżka SQL, podobnie jak pkt 4
   z review k4.
2. Holdout:
   - H11 (`idle_off_hours` zamiast `state_periods`);
   - H16 (prąd → `energy_summary` zamiast `measurement_stats`);
   - H17 (`state='vibration'` – rozróżnienie stan / wielkość);
   - H24 (profil godzinowy → SQL).
   Poprawki są ogólne, nie pod pytanie. Po nich **nowy** zbiór niewidziany – ten jest już „zużyty”.
3. Warianty: Q05b, Q06b (dzień tygodnia), Q12a, Q14b, Q18a/b, Q20b.
4. `strict_schema: true` (anyOf per narzędzie) – może usunąć błędy struktury u qwen2.5 i llama3.2, jeśli kiedyś będzie potrzebny
   mniejszy model (mniej RAM).
5. Czas SQL: (a) / (d) z k5b, ewentualnie nowsza Ollama.

Q18 na produkcji: jeśli pójdzie do `energy_summary`, wynik 19/20 jest nadal ≥ 17/20. Zapisujemy to w raporcie tak, jak wyjdzie.

**Dalej:** k8 wg planu i review `e6-k8-plan-review.md` (okno Grafany – godzina od Grzegorza).
