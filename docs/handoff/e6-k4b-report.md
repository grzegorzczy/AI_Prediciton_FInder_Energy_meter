# E6 k4b – okres z kodu, `all` przy słowie zbiorczym, polecenia przed modelem (raport, 7.12.2026)

Commit na `main`: `6df0c52` (kod, testy i review k4). Produkcja bez zmian.

## Co zrobione (odpowiedzi 1–3 z review k4)

1. **Okres w pytaniu** – `chat/period_words.py`: zamknięty słownik dla wszystkich rodzajów z D2, napisany z D2, U2 i C7, a nie
   z chybionych pytań. Obejmuje odmianę, brak polskich znaków, liczebniki słowne, nazwy miesięcy z rokiem i bez (bez roku =
   ostatni, który nie jest w przyszłości), daty (`5 grudnia`, `5.12`, `2026-12-05`) i `od … do …`.
   - **Jednoznaczny** = w pytaniu jest jeden okres i nie ma wyrażenia spoza D2 (dzień tygodnia, pora dnia, godzina, przyszłość,
     rok / kwartał, „od wczoraj”, „tydzień temu”). Para ten / poprzedni („w tym tygodniu z zeszłym”) daje okres bieżący.
   - Model lokalny dostaje podpowiedź `Period named in the question: {...}`, tylko gdy okres jest jednoznaczny.
   - **Router**: okres jednoznaczny, a model podał inny zakres albo żaden → okres z kodu. `chat_log.tool_args` dostaje
     `period_source: "code"` i `model_period`. Okres równoważny (ten sam zakres) zostaje, tak jak podał model. „Teraz” to tylko
     podpowiedź; dla zdarzeń „otwarte teraz” kod okresu nie zmienia.
   - Prompt: jedna linia na rodzaj okresu z D2. Ostrzejsze opisy: T3 `idle_off_hours` (bieg jałowy i czuwanie, minuty, kWh i zł)
     vs T5 `state_periods` (lista przedziałów, bez energii i kosztu) vs T7 `pump_condition` (ocena stanu pompy) vs T4 (nie ocena
     pompy). W T2: `idle_cost` = bieg jałowy, `cost` = koszt całkowity.
2. **`device: all`** – przyjmowane tylko ze słowem zbiorczym (`chat/intents.py`): „wszystk*”, „razem”, „łącznie”, „cały
   zakład” / „zakład*”, „każda maszyna”, „w sumie” oraz „maszyny / maszyn” w liczbie mnogiej. To ostatnie z D2 („maszyny” = all;
   Q07). „Tej maszyny” (liczba pojedyncza) się nie liczy. Inaczej kod dopytuje przyciskami; „A przedwczoraj?” po pytaniu
   o wszystkie zostaje przy `all`.
3. **Polecenia** – czasownik z listy z review w trybie rozkazującym (także „-cie”, „-my”) albo „proszę / (czy) możesz + czasownik”
   na początku pytania → `out_of_scope` z szablonu z review, bez modelu (`provider = template`, `tool_args.source = code`).
   Wyjątek: „zmień na … / zmień okres …”, czyli dalszy ciąg rozmowy.

Harness: uwaga „okres z kodu (model: …)” i obsługa zbioru niewidzianego (niżej).

## Testy

- `tests/chat` bez bazy (IPC, `--network none`): **562 passed, 2 skipped**. Nowe testy:
  - `test_period_words.py` – 53 wyrażenia dla wszystkich rodzajów, wielkość liter i środek zdania, 13 przypadków
    niejednoznacznych, „mają” ≠ maj, rok przy przełomie roku;
  - `test_intents.py` – w tym obowiązkowe negatywy z review;
  - 14 testów routera.
- Z bazą na `aip-test` (`test_harness_db`, `test_tools_db`, `test_router`): **177 passed, 1 skipped**; atrapa Q01–Q20 19/20,
  40 wariantów.

## Z6 – gemma3:4b, powtórka informacyjna (Ollama z `aip-bench`, zegar zamrożony, `6df0c52`)

| | Q01–Q20 | R1–R5 | warianty P7 | mediana | maks. |
|---|---|---|---|---|---|
| k4 | 15/20 | 3/5 | 22/40 | 14,2 s | 178,8 s |
| k4b | **19/20** | 4/5 | 31/40 | 16,0 s | 204,2 s (zimny start) |

- Jedyne chybienie w Q01–Q20 to Q18 (ścieżka SQL, k5).
- Kod zmienił okres modelu tylko raz (Q20). Resztę poprawy dała podpowiedź i nowe opisy, a nie nadpisywanie.
- R2 odmawia w 0,0 s.
- Chybienia w wariantach:
  - Q05b – `state_periods` zamiast ranking;
  - Q12a – `device_status` zamiast `pump_condition`;
  - Q14b, Q18a – ranking z `device`, czyli punkt 4 do k5;
  - Q06b – „w zeszły wtorek” to wyrażenie niejednoznaczne, model dał zły dzień;
  - Q20b – model dał okres `now` bez słowa okresu;
  - R4 – brak „szczyt”;
  - Q10a i Q11a – model dał `period: now` przy zdarzeniach otwartych i `device: all` przy zdarzeniach; to znaczy to samo co brak,
    więc to sztywność harnessu, nie błąd. Zostawiam bez zmian do decyzji.

## Wzór wpisu – zbiór niewidziany `tests/chat_holdout.yaml` (sprawdzane tylko (a) i (b))

```yaml
holdout:
  - id: H01
    question: "Ile kosztował prąd w pasteryzatorze przedwczoraj?"
    tool: energy_summary          # (a): narzędzie albo lista dopuszczalnych, np. [energy_summary, clarify]
    device: sim_pasteryzator      # (b): id z devices.yaml, all, null (pytanie bez urządzenia → oczekiwane dopytanie) albo lista
    period: days_ago              # (b): rodzaj z D2 albo lista; null, gdy narzędzie nie ma okresu
    fake: {period: {kind: days_ago, n: 2}}   # opcjonalnie: okres wzorcowy – równoważny zakres modelu też się liczy
```

Harness ładuje plik sam, jeśli istnieje, i podaje w raporcie osobną linię `holdout (a, b): x/n`. Uruchomienie:
`sh tests/run-harness-model.sh MODEL questions,holdout`.

## Odstępstwa i pytania

- Słowa zbiorcze szersze niż lista w review: „maszyny” (D2, Q07), „zakład”, „w sumie”, „każde urządzenie”. Zostawić?
- Q10a / Q11a: czy harness ma uznawać `now` / `all` przy zdarzeniach otwartych za równoważne brakowi (z uwagą), jak okresy
  równoważne?
- Limit długości katalogu w teście podniesiony z 4200 do 4800 znaków (linie okresów i opisy).
