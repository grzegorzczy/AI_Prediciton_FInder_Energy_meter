# E6 k7 – Gemini w chmurze, wybór modelu i licznik limitów (raport, 7.12.2026)

Gałąź `worktree-agent-a6ab978111cbd25b9` (z wciągniętym `main` do `267ff98`), **nie scalona** – scalenie do `main` po review.
Szczegóły decyzji, uwagi reviewera i odpowiedzi: `e6-k7-notatka.md`. Produkcja bez zmian; chmura w repo dalej `enabled: false`.

## Co zrobione

- **Dostawca Gemini** (`llm/cloud.py`): REST `generateContent`, jedno żądanie na pytanie, klucz tylko ze zmiennej z `.env`
  w nagłówku, adres tylko Google AI Studio (atrapa – tylko IP pętli), przekierowania wyłączone. `cloud_payload` – jedyne miejsce
  składające treść; ten sam słownik idzie na drut i do `chat_log` (zasada 5), także przy każdym błędzie po złożeniu żądania.
- **Wybór modelu i licznik** (decyzja Grzegorza 7.12): `cloud.models` z limitami z AI Studio; tryb „Automatycznie” (pierwszy
  dostępny, po 429 to samo pytanie do następnego, powrót na pierwszy po odnowieniu) i tryb ręczny (bez przełączania, komunikat
  z „limit wg Google” / „limit wg licznika aplikacji”); licznik w pliku JSON w wolumenie `chat`, rezerwacja atomowa przed wysłaniem;
  wcześniejsze nieudane próby trafiają do `chat_log` (`earlier_attempts`). Panel „Limity chmury dziś” – dane gotowe (`panel_rows`), strona w k6.
- **Parametry żądania wg dokumentacji Gemini** (ustalenia 7.12): bez `temperature` / `topP` / `topK` / `candidateCount`;
  `thinkingConfig.thinkingLevel` – najniższy dla modelu (3.8 Flash `low`, Flash-Lite `minimal`), **małymi literami**; wielkie tylko
  ręcznie (`cloud.thinking_level_case: upper`), kod sam nie przełącza. Tokeny myślenia doliczone do `output_tokens`.
- **Reviewer** (obowiązkowy w k7): 11 uwag, wszystkie poprawione (tabela w notatce).

## Testy

- `tests/chat` bez bazy, kontener `--network none` na IPC: **328 passed** (atrapa HTTP, zamrożony zegar: reset o północy PT,
  zmiana czasu, powrót na pierwszy model, tryb ręczny, licznik po restarcie z pliku, brak parametrów próbkowania, poziom myślenia).
- **Pełny zestaw repo na `aip-test` ze stanem gałęzi** (`git archive` commitu `1bb5083` w `~/k7-full`, log `~/aip-e6k7-full.log`):
  **1626 passed, 30 skipped** w 38 min (na `main` 1467 passed – różnica to testy k7; pominięte te same 30 co w k3: Grafana bez
  `AIP_SLOW_PANELS` i testy `perf`). W tym `tests/db/test_migration_021.py` (role czatu, `jit = off`) i `tests/chat/test_tools_db.py`.
- **Obraz `chat` z nowym `Dockerfile`** (`aip-chat:k7-check`, poza projektami Compose, 137 MB): domyślne polecenie
  `chat.config --check` i `--check --strict` z configiem gałęzi → „OK: … chmura wyłączona” (kod 0, `--network none`); proces jako
  `chat` (uid 10006); `/var/lib/chat` – `chat:chat 750`, zapis działa; import `cloud`, `quota`, `cloud_choice`, `chatlog` bez błędów.

## Czego nie sprawdzono (zgodnie z planem)

- Kontener `chat` w sieci bez wyjścia na `aip-test` – śr 9.12 (k6).
- Prawdziwe wywołanie Gemini – czw 10.12, najwyżej 3 wywołania wg `docs/decisions.md` (drugie i trzecie tylko po 400 formatu).

## Do decyzji

Brak. Gałąź gotowa do review; po „ok” scalam do `main`.
