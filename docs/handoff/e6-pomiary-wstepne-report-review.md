# E6 – review raportu z nocy pomiaru `e6-pomiary-wstepne.md` (architekt, 7.12.2026)

**Werdykt: OK. Pomiar ważny.** Propozycje z rozdz. 8 raportu przyjmuję z jednym doprecyzowaniem (N4, niżej). Wartości oznaczone
„po pomiarze” w `config/chat.yaml` i rozdz. 6 `e6-k0-plan.md` są od teraz ustaleniami, nie propozycjami. Usuń oznaczenie „propozycje do review”.

## Przyjęte ustalenia

| Pozycja | Ustalenie |
| --- | --- |
| Modele do porównania w Z8 | gemma3:4b, qwen2.5:3b, llama3.2:3b |
| Model domyślny do Z8 | gemma3:4b (tymczasowo) |
| Ollama w k8 | `mem_limit` = `memswap_limit` według wybranego modelu: gemma3:4b 6 144 MiB, qwen2.5:3b 3 328 MiB, llama3.2:3b 4 096 MiB. Do tego `cpus` 3, `num_thread` 3 (W2) i `cpu_shares` 128 (D12). |
| Parametry modelu | `num_ctx` 8192, `keep_alive` "-1", rozgrzewanie modelu przy starcie `chat`, `max_exchanges` 6 |
| Cel czasu P10 (p50 ≤ 20 s, p95 ≤ 45 s) | dotyczy ciepłej ścieżki narzędzi |

Produkcja przez całą noc bez wpływu (`link_status`, `analytics`, smartWARE, zero restartów i segfaultów). `meter_status ≠ 0` w dobach
5.12 i 6.12 mieści się w zwykłym zakresie. To pełny warunek, żeby w k8 wdrożyć Ollamę obok produkcji.

## Odpowiedzi na pytania z rozdz. 9

1. **qwen3.5:4b zostaje poza Z8.** Mediana 68,5 s przekracza cel P10 trzykrotnie, a model zająłby ok. 30 min nocy. Sprawdzimy go ponownie przy
   nowszej Ollamie, jeśli demo stanie się produktem. Wpis w `docs/decisions.md` z tym powodem.
2. **Zostajemy przy W2 i `num_ctx` 8192, bez dodatkowych faz w nocy Z8.** W2 zmierzono przez 15 min ciągłych pytań bez wpływu
   na produkcję. RAM nie jest ograniczeniem (`MemAvailable` min. 8 GiB), więc 4096 nic by nie dało, a groziłoby obcięciem promptu
   z lukami i 6 wymianami.
3. **N4: wariant (a), (b) tylko jako rezerwa, bez (c).** Doprecyzowanie:
   - prompt SQL zaczyna się **bajt w bajt** od stałego prefiksu routera (reguły, katalog, urządzenia). Część SQL (opis widoków `chat_*`,
     reguły zapytań) idzie **za** tym prefiksem. Po pytaniu SQL wspólny początek zostaje w pamięci, a następne pytanie routera jest ciepłe;
   - opisu widoków **nie** dokładamy do prefiksu routera. Dłuższy prompt mógłby obniżyć trafność wyboru narzędzia przez mały model,
     a to ona decyduje o kryterium 17/20;
   - kolejność w obu ścieżkach: stały prefiks → historia wątku (rośnie tylko na końcu) → „teraz” → pytanie. Wszystko, co zmienne,
     idzie na koniec. Dotyczy także braku ponownego użycia S01 w S02: w k5 sprawdź, czy przed częścią SQL nie stoi nic zmiennego;
   - **test bez modelu (k4, k5):** początek promptu SQL jest identyczny z prefiksem routera, „teraz” stoi za historią, a dwa pytania
     w różnych minutach mają wspólny początek aż do „teraz”;
   - (b), czyli ponowne rozgrzanie w tle, tylko gdy (a) okaże się niewykonalne. Kosztuje ok. 2 min CPU po każdym pytaniu SQL.
4. **Cel czasu ścieżki SQL (Q18): p95 ≤ 90 s.** W tym czasie okno czatu pokazuje komunikat „Piszę zapytanie do bazy – to potrwa do ok. 1,5 min”.
   Kryterium 17/20 dotyczy poprawności i się nie zmienia. P10 obowiązuje ścieżkę narzędzi.
5. **Zimny start.** Rozgrzewanie modelu przy starcie `chat` idzie w tle. Do jego końca okno pokazuje „Model się uruchamia (ok. 2 min)”
   i nie przyjmuje pytań. W k8 oficjalne 20 pytań puszczamy dopiero po zakończonym rozgrzewaniu.

## Odpowiedzi na pytania z k7 (gałąź agenta, przed review k7)

1. **`cloud.model`:** stabilny model Gemini z rodziny Flash (nie wersja preview), który w AI Studio, na stronie limitów projektu Grzegorza,
   ma darmowy limit. Grzegorz odczyta nazwę przy tworzeniu klucza i ją poda, a Claude Code wpisze ją do `chat.yaml`. Modele preview
   odrzucamy, bo mają ostrzejsze limity i mogą zniknąć. Do czasu wpisania `model: null` = chmura nie startuje (test).
   Darmowy limit Google może wykorzystywać do ulepszania usług. W demie wysyłamy tylko pytanie i schemat (zasada 5), w produkcie
   plan płatny (O1).
2. **`responseJsonSchema`:** zgoda. Pole wybierane w configu (`responseJsonSchema` / `responseSchema`), oba warianty testowane na atrapie
   HTTP, bez automatycznego ponawiania. Jeśli jedyne ręczne wywołanie zwróci 400, drugie (po przełączeniu pola) tylko za ponowną zgodą
   Grzegorza.
3. **`LLMReply` jako kontrakt dla k4:** tak, pod warunkiem że ten sam typ zwracają `FakeProvider`, `OllamaProvider` i dostawca Gemini,
   przy modelu lokalnym `cloud_payload` = `None`, a pola `chat_log` wypełnia się wyłącznie z `LLMReply`. Test kontraktu dla trzech dostawców.
4. **Poprawka SQL (k5):** tak. Do modelu idzie tylko komunikat walidatora (nasz tekst) albo klasa błędu bazy (SQLSTATE) ze stałym polskim
   opisem, nigdy surowy tekst błędu bazy, bo może zawierać wartości z danych. Ta sama zasada dla modelu lokalnego i chmury (jedna droga, jeden test).

Scalenie k7 do `main` dopiero po `reviewer`, pytest na `aip-test` i review raportu k7.
