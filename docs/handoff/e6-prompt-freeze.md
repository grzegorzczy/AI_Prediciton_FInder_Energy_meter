# E6 – zamrożenie promptu i reguł czatu (8.12.2026, 19:02)

Kalendarz v3 (decyzja Grzegorza 8.12): prompt i reguły czatu zamrożone przed Z8.

## Stan zamrożony

- Commit bazowy: `52768c4` (main, wypchnięty). Ta notatka wchodzi w następnym commicie i niczego w kodzie nie zmienia.
- Ostatnia zmiana kodu czatu przed zamrożeniem: `a12d97a` (U5 + `sql_p95_s: 150`).

| Plik | Ostatni commit | Blob (`git rev-parse HEAD:<plik>`) |
| --- | --- | --- |
| `services/chat/src/chat/prompt.py` | `6df0c52` | `3f7eed90f02e1c33d55bbbd9da26271be76edfcf` |
| `services/chat/src/chat/catalog.py` | `1d1fed2` | `2a9bab18a3de74dea302f95211a80b818801b0bd` |
| `services/chat/src/chat/intents.py` | `1d1fed2` | `e02fcc7e4c7fc9603edb34c62b97e9187ae85f11` |
| `services/chat/src/chat/period_words.py` | `f8f08ff` | `a4d4172f4f8033d28f4890c6ce0b5b7e2104b5b3` |
| `services/chat/src/chat/aliases.py` | `0fd71bc` | `4091eee94ee7c2f6faf81d462a08d31c4be9211a` |
| `services/chat/src/chat/router.py` | `996a449` | `9bafe8c0ded4a524cfb792d359de6b34bacf5ca2` |
| `services/chat/src/chat/sqlpath.py` | `996a449` | `3450fbd3c68445e82cb0ef8370095f793fdeeb4a` |
| `config/chat.yaml` | `a12d97a` | `a0d374c07802edbbfc0549ca5c9e0a19b0879157` |

Sprawdzenie, że nic się nie zmieniło: `git diff --stat 52768c4 -- services/chat/src/chat/{prompt,catalog,intents,period_words,aliases,router,sqlpath}.py config/chat.yaml` ma dawać pusty wynik.

## Zasada

Bez zmian w tych plikach do końca Z8. Dotyczy to również poprawek „oczywistych” po wynikach holdoutu. Wnioski z Z8 trafiają do raportu, a zmiany wchodzą dopiero po review architekta i „ok” Grzegorza.
Z8 uruchamiam z kopii repo zrobionej z commitu, w którym są ta notatka i `tests/chat_holdout.yaml` (`git archive`); w raporcie Z8 podam hash tego commitu.

## Kolejny krok

1. Architekt dodaje `tests/chat_holdout.yaml` (zbiór niewidziany). Ja go nie tworzę.
2. Z8 nie wcześniej niż 20:00 i dopiero po dodaniu zbioru: gemma3:4b, qwen2.5:3b, llama3.2:3b; Q01–Q20 + R + P7 + holdout; aip-bench z `BENCH_CACHE_RAM=2048`. Raport rano.
