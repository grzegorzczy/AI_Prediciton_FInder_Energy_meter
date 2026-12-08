# E6 – plan do wyjazdu v3: kalendarz o dzień wcześniej (decyzja Grzegorza 8.12.2026)

Architekt, 8.12.2026, 15:45. **Zmienia tylko kalendarz z rozdz. 2 `e6-plan-do-wyjazdu-v2.md`.** Zasady Z1–Z8, kolejność ratunkowa
i reszta v2 obowiązują bez zmian. Powód: k1–k7 są gotowe, a nic nie czeka na decyzje. Wszystko przesuwamy o dzień, a czwartek zostaje
zapasem.

| Kiedy | Co |
| --- | --- |
| **wt 8.12, popołudnie** | 1. Zrzut osadzenia na `aip-test` (Grzegorz, `run-chat-k6.sh`, po nim Ctrl+C). Do tego czasu Claude Code nie używa `aip-test`. 2. Pomiar `LLAMA_ARG_CACHE_RAM` 1536 MiB na `aip-bench` (review k5b, pkt 4–5) + poprawka testu pliku `aip-bench`. 3. Plan k8 → review architekta (dziś). |
| **wt 8.12, ok. 19:00** | **Zamrożenie promptu i reguł** (commit w raporcie). Potem architekt dodaje `tests/chat_holdout.yaml`. |
| **wt→śr, noc** | **Z8:** gemma3:4b, qwen2.5:3b, llama3.2:3b na Q01–Q20 + R1–R5 + P7 + zbiór niewidziany (`aip-test` + `aip-bench`). Start po dodaniu zbioru niewidzianego, nie wcześniej niż 20:00. |
| **śr 9.12, rano** | Raport Z8 → wybór modelu (D14) → „ok” do planu k8 → **k8**: wdrożenie (021, `ollama`, `chat`, Grafana w uzgodnionym oknie). |
| **śr 9.12, po południu** | **20 pytań na produkcji (kryterium 17/20)**, test sieci, test Gemini (najwyżej 3 wywołania, po podglądzie, za zgodą Grzegorza), zrzuty, checklista `docs/stages/etap-6.md`. |
| **śr 9.12, wieczór** | Word v6 (architekt). |
| **czw 10.12** | **Zapas:** poprawki, powtórki, uzupełnienia, ewentualnie tłumaczenie wartości słownikowych w CSV. |
| **pt 11.12** | Przed wyjazdem `docker compose stop chat ollama` (Z3) i kontrola reszty produkcji. |

„Wczoraj” w oficjalnym przebiegu w śr = wtorek, czyli dzień pracy (warunek D13 spełniony). Klucz Gemini Grzegorz wymienia przed k8.
