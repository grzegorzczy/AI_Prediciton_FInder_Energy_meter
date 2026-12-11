# E6 – review wdrożenia gałęzi i pomiaru (pt 11.12.2026, architekt)

Dotyczy: `e6-wdrozenie-11-12-report.md`; produkcja `e18b1e4` (merge `--no-ff` gałęzi `cf3ada1`).

**Werdykt: wdrożenie przyjęte, gałąź zostaje na produkcji.**
- Warunek z review nocy 11.12 jest spełniony: 20/20, bez regresji względem k8.
- Wdrożenie przebiegło czysto: odtworzony tylko `aip-chat`, `docker compose config` bez różnic, build z pamięci podręcznej,
  pozostałe 15 kontenerów nietknięte, testy 1038 passed, pamięć w normie.
- Uczciwie zaznaczone, że Q05, Q12 i Q13 przeszły dzięki poprawce harnessu z 10.12, a nie dzięki zmianie modelu – przyjmuję.
- Pkt A: test Gemini szedł na nowym kluczu. Grzegorz może usunąć stary klucz w AI Studio.
- Pkt B: przyjmuję, że w audycie nie da się tego ustalić (`app_chat_log` widzi tylko `id` i `time`). Poprawka obsługuje oba przypadki
  i działa na produkcji.

## Uwagi – do diagnozy w nocy, bez zmian w kodzie przed wyjazdem

1. **Pierwsze pytanie SQL po starcie: 258 s** (k8: 255 s, cel ≤ 150 s). Rozgrzewanie promptu SQL z gałęzi nie dało efektu.
   Do ustalenia, a nie do zgadywania:
   - czy rozgrzewanie SQL w ogóle się wykonało (log, czas);
   - czy pamięć podręczna promptów (`LLAMA_ARG_CACHE_RAM` 2048 MiB) mieści oba prefiksy naraz (router i SQL);
   - ile z 258 s to przetwarzanie promptu (`prompt_eval_count` / `prompt_eval_duration`), a ile generowanie.

   Drugie i trzecie pytanie SQL trwały po 175 s, a w k5b SQL „na ciepło” trwał 123 s – różnicę też wyjaśnić.
2. **„Ile energii zużył pasteryzator w tym roku?” – 79,6 s**, przy medianie pytań narzędziowych 16 s. Rozbić czas na model
   i zapytanie do bazy, i sprawdzić, czy pytanie narzędziowe zaraz po pytaniu SQL jest zawsze wolne. Podejrzenie: prefiks SQL
   wypiera z pamięci podręcznej prefiks routera. W harnessie pytanie po Q18 było szybkie (p95 22 s), więc to podejrzenie trzeba
   potwierdzić pomiarem. Dla demo ma to znaczenie: zwykłe pytanie po pytaniu SQL nie może trwać 80 s.
3. Odstępstwo „SQL > 150 s” zostaje w dokumentacji jak w k8. Decyzja o naprawie (rozgrzewanie, większy `CACHE_RAM`, osobny model
   albo przyjęcie czasu) po powrocie, na podstawie pomiarów z nocy.

## Prompt zamrożony i nowy zbiór niewidziany

- Prefiks `e6-prompt-prefix-e18b1e4.txt` (SHA-256 `b244ea0e…`) jest zamrożony. Do końca nocnego przebiegu żadnych zmian w kodzie
  czatu.
- Architekt napisał `tests/chat_holdout2.yaml` (N01–N28, 6 408 B, SHA-256 `5f51726e…`). Zakres:
  - wszystkie narzędzia;
  - nowe okresy: rok liczbą, zeszły rok, ostatni rok, zakres dat;
  - „wszystkie”;
  - pytanie w wątku (N02 `after` N01);
  - dwa pytania o ranking dni całego zakładu (N24, N25 – pomiar do decyzji o rozszerzeniu reguły);
  - dopytanie i odmowy.
- Pliku nie zmieniać. Jeśli harness nie obsługuje `after` albo `null` na liście okresów, przebieg ręczny dla tych pozycji,
  wynik w raporcie.
- **Próg zamknięcia etapu 6: ≥ 80 % (a)+(b).** Przy niższym wyniku: podział błędów na klasy, bez poprawek pod konkretne pytania.

## Noc 11/12.12 (zakres dla Claude Code)

0. Wieczorem, przed przebiegiem: **Z3** – `docker compose stop chat ollama` na produkcji. Kontrola jak pkt 17 checklisty (oba
   `exited` z pustym błędem; pozostałe usługi z tym samym `StartedAt` i `RestartCount`; smartWARE bez zmian; `@reboot` na sucho
   → „zostaje zatrzymany”). Powód: modele z produkcji i z `aip-bench` naraz nie zmieszczą się w budżecie RAM.
1. `aip-bench`, tylko `gemma3:4b` (ten sam ID co na produkcji), kod `e18b1e4`:
   - `chat_holdout2.yaml` – (a)+(b), czasy;
   - warianty P7 (40) i R1–R5 – dla porównania z Z8 (33/40).
2. Diagnoza czasów z uwag 1–2:
   - sekwencja router → SQL → router → SQL → router po świeżym starcie, z rozgrzewaniem jak na produkcji;
   - metryki Ollamy dla każdego kroku (`load`, `prompt_eval`, `eval`);
   - log rozgrzewania SQL;
   - „w tym roku” z rozbiciem na model i bazę.

   Wnioski i propozycje w raporcie, bez zmian w kodzie.
3. Ręcznie, informacyjnie: „Ile wyniosło zużycie pasteryzatora w skali roku?”, „Pokaż koszt chłodni za cały rok.”,
   „Ile zużyła pakowaczka od 2025 roku?”. Zapisać rodzaj odpowiedzi: przyciski, wynik albo komunikat.
4. Dokumenty na `main`:
   - `e6-po-powrocie-plan-v3.md` (gałąź już wdrożona 11.12; zostaje k7c cz. 1, zrzut 11 po wymianie łożyska, restart IPC, decyzja
     o czasie SQL, zamknięcie etapu);
   - wpis do `docs/decisions.md`: wdrożenie 11.12 oraz warunek dla k7c – `train_from` w configu pompy = pierwsza pełna doba po
     montażu (do `e5-k7c-plan.md`);
   - lekcja z testu chmury do `docs/chat.md`: zmiana zamontowanego `config/chat.yaml` wymaga `--force-recreate`;
   - `etap-6.md`: wdrożenie `e18b1e4`, wynik 20/20, zrzuty.
5. Koniec do 07:00: `aip-bench` zdjęty; produkcja – czat i Ollama zatrzymane (Z3), reszta bez zmian; raport
   `docs/handoff/e6-noc-12-12-report.md`; `git checkout main`.

Granice: analytics, simulator, config pompy – bez zmian i restartów; bez chmury, `.env` i `sudo`; żadnych zmian kodu czatu
(prompt zamrożony).
