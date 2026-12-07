# E6 k4 – router, szablony, harness na atrapie (raport, 7.12.2026)

Commity na `main`: `435ad28` (scalenie k7 + review k3/k7), `57497c3` (router, szablony, dostawcy), `2ef6f9a` i ``f46bb3a``
(pytania, harness, uruchomienie na modelu, sonda U1). Produkcja bez zmian.

**U3 (main po scaleniu k7):** `tests/chat` bez bazy – 328 passed, 1 skipped, 58 deselected w 45,8 s na `435ad28`.

## Co zrobione

- **Router (D1, D4)** – `router.py`: model wybiera tylko narzędzie; kod sprawdza (`catalog.validate`), dopytuje (brak / kilka
  urządzeń, brak wielkości lub okresu, urządzenie, którego pytanie nie wymienia – przyciski z wywołaniem dokończonym przez kod),
  liczy okres, wykonuje narzędzie rolą `app_chat`, składa odpowiedź z szablonu i zwraca wpisy `chat_log`. Jedna ponowna próba
  tylko dla modelu lokalnego. Wątek: `Exchange(pytanie, wywołanie)` – bez miejsca na wynik (zasada 5), test: liczby z odpowiedzi
  nie trafiają do `cloud_payload`.
- **Prompt (N4 a, C7)** – stały prefiks (zasady, katalog, urządzenia, przykłady; ten sam jako `systemInstruction` Gemini), potem
  historia, podpowiedź aliasów, „teraz” i pytanie na końcu; zdanie C7 w `prompt_text`.
- **Szablony D8** – `render.py`: T1–T11, polskie formaty, zakres w datach, źródło / „(SYMULACJA)”, pewność, czas odpowiedzi,
  tabela ≤ 20 wierszy, „brak danych od północy”, zdanie T11 zawsze „szacunek”; słowa zakazane sprawdzane na wszystkich szablonach.
- **Dostawcy** – `FakeProvider`, `OllamaProvider` (atrapa HTTP); kontrakt `LLMReply` wspólny dla atrapy, Ollamy i Gemini (test).
- **U2** – katalog odpowiedzi `link_answers` w `config/chat.yaml`: L8 (wiersze na minutę) → „Stan i diagnostyka”, także L7
  (histogram → „Jakość energii”) i L9 (kalendarz dni wolnych → „Koszty i stany”); bez modelu, `provider = template`.
- **Pytania i harness** – `tests/chat_questions.yaml`: Q01–Q20, R1–R5, 40 wariantów P7 (oczekiwane wywołanie, wywołanie atrapy,
  sprawdzenia (c)/(d)); `tests/chat_harness.py`: (a)–(d), liczby z `tests/chat_reference.sql` w tej samej chwili (0,1 %),
  liczby wyniku widoczne w tekście, frazy, `chatlog.check`. Uruchomienie z prawdziwym modelem: `sh tests/run-harness-model.sh MODEL`
  (Ollama z `aip-bench`, nakładka `docker-compose.harness.yml` – pytest `aip-test` dołącza do sieci `aip-bench`).

## Testy

- `tests/chat` bez bazy (IPC, `--network none`): **426 passed, 2 skipped**.
- Harness na atrapie, `aip-test`: **Q01–Q20 19/20** (Q18 – ścieżka SQL w k5, uczciwy komunikat), R1–R5 5/5, warianty 38/40
  (2 to SQL); `test_harness_db.py` 66 passed. Test jednostkowy harnessu: zła liczba (> 0,1 %), złe urządzenie / okres, brak frazy
  i zakazane słowo dają „NIE”.
- Pełny zestaw repo na `aip-test` (`2ef6f9a`): **1790 passed, 32 skipped w 40 min**.

## U1 – T4 po > 5 wykonaniach na jednym połączeniu

Rok danych w `aip-test` (630 chunków po kompresji), `tests/chat/test_tools_perf.py -k u1`. T4 „wszystkie urządzenia”,
5 wywołań na jednym połączeniu: 82, 1385, 454, 173, 174 ms. EXPLAIN tego samego zapytania (PREPARE + EXECUTE):
`force_custom_plan` – 2 chunki w planie, 0,46 ms; `force_generic_plan` – 2 chunki w planie, **365 wykluczonych przy starcie**
(„Chunks excluded during startup”), 16,4 ms. Plan ogólny wyklucza chunki, czasy mieszczą się w 5 s → **zostawiamy**, bez
`plan_cache_mode` w `CHAT_PLANNER_SETTINGS`.

## Z6 – informacyjny przebieg na gemma3:4b (Ollama z `aip-bench`, dane `aip-test`, zegar zamrożony)

Model `gemma3:4b`, 65 pytań w 20 min. **Kryterium Q01–Q20: 15/20** (pierwszy przebieg bez równoważnych okresów: 11/20).
R1–R5 3/5, warianty P7 22/40. Czas odpowiedzi: mediana 14,2 s, maks. 178,8 s (Q01, zimny start modelu; potem ≤ 36,6 s).
Harness liczy jako (b) = ok okres równoważny (`days_ago 1` = `yesterday`, `last_month` = listopad) oraz dopytanie przez kod,
gdy model zgadł urządzenie (Q20) – oba z uwagą w raporcie.

Chybienia Q01–Q20: Q03 i Q07 – „w tym tygodniu” / „w ostatni weekend” → `last_n_days`; Q05 – `ranking` z `measure: cost`
zamiast `idle_cost` (pokazane liczby to koszt całkowity, (c) to wychwyciło); Q06 – `state_periods` zamiast `idle_off_hours`;
Q18 – ścieżka SQL (k5), model wybrał `ranking` z `device` → odrzucone, uczciwy komunikat. Wzorce w wariantach i rezerwie:
nazwany miesiąc → `last_month` (Q02a, październik); `state_periods`/`energy_summary` zamiast `idle_off_hours` (Q06a, Q06b, Q19b);
`device_status`/`idle_off_hours` zamiast `pump_condition` (Q12a, Q13a); `ranking` z `device` (Q14b); R2 „Potwierdź alarm pompy”
→ `events` (kod niczego nie wykonał, ale brak zdania o odmowie); Q20a „Ile kosztowała energia wczoraj?” → `device: all`, odpowiedź
dla wszystkich zamiast dopytania. Promptu nie stroiłem pod te pytania (ryzyko dopasowania do zestawu przed Z8).

## Odstępstwa od k0

- Podpowiedź aliasów („Devices named in the question”) tylko dla modelu lokalnego; chmura dostaje pytanie bez niej.
- Brak ponownej próby w chmurze (każde wywołanie to osobne użycie – zasada 5, czwartkowy limit 3 wywołań).
- Strażnik urządzenia: urządzenie spoza pytania (model zgadł) → dopytanie przez kod, chyba że to dalszy ciąg wątku.
- Ścieżka SQL – komunikat „jeszcze niewłączona” do k5. U4 (sieć `chat`, brak `pymodbus`) – w k6 / planie k8.

## Pytania

1. Prompt/katalog: dodać ogólne linie o słowach okresu („w tym tygodniu” = `this_week`, „w ostatni weekend” = `last_weekend`,
   nazwa miesiąca = `month`) i ostrzejszy opis `idle_off_hours` vs `state_periods` – teraz w k4 czy w k5 razem z nowymi,
   niewidzianymi wariantami do pomiaru?
2. Q20a: pytanie bez urządzenia, model daje `all` – dopytać (jak w k0), a `all` przyjmować tylko przy „wszystkie / razem / zakład”?
3. R2: polecenie („potwierdź”, „wyłącz”, „ustaw”) wykrywać w kodzie przed modelem → `out_of_scope`? Tanie i pewne.
4. `ranking` z `device` (Q14b, Q18): zostawić odrzucenie, czy kod zamienia na `energy_summary` dla jednego urządzenia?
