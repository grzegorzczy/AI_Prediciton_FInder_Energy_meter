# E6 – plan po powrocie, wersja 3 (po wdrożeniu 11.12)

Data: pt 11.12.2026. Autor: Claude Code. Zastępuje `e6-po-powrocie-plan-v2.md` (kroki 1a, 3, 4 i 6 v2 – zrobione).
Podstawa: `e6-wdrozenie-11-12-review.md`. **Niczego nie wykonuję bez sygnału Grzegorza.**

## Stan wyjściowy (wyjazd Grzegorza sob 12.12 w południe)

- Produkcja **`e18b1e4`**: gałąź `e6-po-powrocie` wdrożona 11.12 (merge `--no-ff`); obraz powrotu `aip-chat:k8`.
  Pomiar na gemma3:4b: harness **20/20**, Q18 3/3 ścieżką SQL. Prompt **zamrożony** – prefiks `e6-prompt-prefix-e18b1e4.txt`
  (SHA-256 `b244ea0e…`).
- Test Gemini (pkt 14) zrobiony 11.12 na nowym kluczu, zrzuty 05 i 06; chmura wyłączona.
- `aip-chat` i `aip-ollama` **działają od 11.12** – zatrzymanie na wyjazd (Z3) i noc 11/12.12 się nie odbyły (zaplanowane zadanie
  pominięte; review `e6-stan-15-12-review.md`). Bez szkody: bez restartów i OOM, smartWARE działa.
- Pompa: **Alarm krytyczny drgań od 14.12 06:44** (zdarzenie na żywo etapu 5). Zrzut 10 = stan pompy po przekroczeniu progu.
- IPC wyłączony 16.12 17:18, włączony 20.12 23:16 (luka danych 102 h) – wszystkie usługi i czat wstały same: **krok 5 zaliczony**.
- Nowy zbiór niewidziany `tests/chat_holdout2.yaml` – przebieg **na produkcji** (review 15.12), po zrzutach; **próg zamknięcia etapu 6: ≥ 80 %**.
  Diagnoza rozgrzewania router ↔ SQL – osobno na `aip-bench`, gdy model produkcji może stać kilka godzin.

## Kolejność

| # | Krok | Kto | Warunek startu |
| --- | --- | --- | --- |
| 1 | **k7c etapu 5, cz. 1** – osobny czat etapu 5 (Alarm krytyczny na żywo ok. 14.12, liczby kryterium K7-U5). Do końca k7c: bez restartu IPC, `analytics` i `simulator`, bez zmian modelu i configu pompy. **Warunek do planu k7c:** `train_from` w configu pompy po wymianie łożyska = **pierwsza pełna doba po montażu** (czat oznacza doby przed `train_from` jako „poprzednie łożysko”; `docs/decisions.md`) | Grzegorz + czat etapu 5 | powrót |
| 2 | **Start czatu w k7c, przed wymianą łożyska:** `docker compose start ollama chat`, `/api/health` → `ready` (ok. 3,5 min); zrzuty 04 (podgląd chmury – tylko za zgodą, chmura na czas zrzutu bez wysłania), 07–10. Start zapisuje czat etapu 5 w planie k7c | Claude na sygnał; zrzuty Grzegorz | liczby K7-U5 policzone |
| 3 | **Zrzut 11 po symulowanej wymianie łożyska** (okres uczenia modelu – wersja `e18b1e4` to obsługuje, sprawdzone na aip-test) | Grzegorz | wymiana w k7c |
| 4 | **Decyzja: czas pierwszego pytania SQL** (258 s przy celu 150 s; drugie i trzecie 175 s) – na podstawie diagnozy z nocy 11/12.12: rozgrzewanie SQL, większy `LLAMA_ARG_CACHE_RAM`, osobny model albo przyjęcie czasu. Zmiana kodu = nowa wersja promptu → ponowny pomiar | Grzegorz + architekt | raport nocy 11/12.12 |
| 5 | ~~Restart IPC~~ – **zaliczony 20.12** (wyłączenie przez Grzegorza 16.12, start 20.12 23:16): 9 usług `healthy`, czat sam na `100.102.169.119:8080`, Docker po `tailscaled`, `~/aip-chat-reboot.log` „działa – nic do zrobienia”, smartWARE `healthy` | – | zrobione |
| 6 | **Wolumen `aip_ollama`** (aip-bench, ok. 13 GB) – usunąć po zamknięciu oceny holdoutu v2; polecenie do akceptacji | Grzegorz | krok 7 |
| 7 | **Zamknięcie etapu 6:** holdout v2 ≥ 80 % (a)+(b); checklista (pkt 12–13, zrzuty 04, 07–11); Word v6.1 (architekt; commit – Claude Code); `docs/plan.md` → „Zakończony” | Grzegorz, architekt, Claude | kroki 2–5 |

## Droga powrotu (gdyby wersja `e18b1e4` sprawiła problem w k7c)

`docker tag aip-chat:k8 aip-chat:local && docker compose up -d --no-deps --force-recreate chat`; trwale `git revert -m 1 e18b1e4`.
Gałąź nie ma migracji – wolumen czatu zgodny w obie strony.
