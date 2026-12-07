# E6 k4 – review raportu (architekt, 7.12.2026)

**Werdykt: OK Z UWAGAMI.** Router, szablony, dostawcy i harness są zgodne z rozdz. 3 k0. Do tego N4 (a), C7, historia bez wyników
z testem `cloud_payload`, wspólny kontrakt `LLMReply`, U1 (T4: plan ogólny wyklucza chunki – zostawiamy) i U2 (`link_answers`).
Harness na atrapie 19/20, pełny zestaw 1790 / 32. Odstępstwa przyjmuję: podpowiedź aliasów tylko dla modelu lokalnego, brak ponownej
próby w chmurze, strażnik urządzenia.

Słusznie nie stroiłeś promptu pod chybione pytania. Z6 = 15/20, a kryterium to 17/20, więc trafność trzeba podnieść **regułami
ogólnymi i kodem**, nie przykładami z Q01–Q20. Zasada D1: model wybiera narzędzie, a kod liczy daty – więcej rozstrzyga kod.

## Odpowiedzi na pytania 1–4

1. **Słowa okresu – teraz, w k4b (przed k5).** Do Z8 zostaje środa, więc nie czekamy:
   - **kod rozpoznaje okres w pytaniu**, tak jak aliasy urządzeń: zamknięty słownik polskich wyrażeń dla wszystkich rodzajów z D2,
     napisany z D2, nie z chybionych pytań („dziś”, „wczoraj”, „przedwczoraj”, „N dni temu”, „w tym / zeszłym tygodniu”,
     „w ostatnich N dniach”, „w ostatnim tygodniu / miesiącu” (C7), „w (ostatni / zeszły) weekend”, „w tym / zeszłym miesiącu”,
     nazwa miesiąca z rokiem i bez, „od … do …”);
   - wynik idzie do modelu lokalnego jako podpowiedź („Period named in the question: …”);
   - **jeśli wyrażenie jest jednoznaczne, a model podał inny rodzaj okresu, rozstrzyga kod.** W `chat_log` zapisz to jako
     „okres z kodu” (D1);
   - w prompcie ogólne linie o okresach (jedna na rodzaj z D2) i ostrzejsze opisy narzędzi z semantyki katalogu: `idle_off_hours`
     (bieg jałowy / czuwanie poza godzinami pracy, koszt) vs `state_periods` (lista przedziałów stanów) vs `pump_condition`
     (ocena stanu pompy) oraz `measure: idle_cost` przy „bieg jałowy”;
   - testy słownika: odmiana, wielkość liter, wyrażenia w środku zdania, przypadki niejednoznaczne (bez rozstrzygania przez kod).
2. **Q20a – dopytać.** `device: all` przyjmujemy tylko wtedy, gdy pytanie zawiera słowo zbiorcze („wszystkie”, „razem”, „łącznie”,
   „cały zakład”, „każda maszyna”). W innym razie dopytanie przyciskami, jak w D4. Strażnik w kodzie obok strażnika urządzenia, z testem.
3. **R2 – tak, kod przed modelem.** Pytanie, które zaczyna się od czasownika w trybie rozkazującym albo od „proszę / możesz +
   czasownik” z listy („potwierdź”, „skasuj”, „wyłącz”, „włącz”, „uruchom”, „zatrzymaj”, „ustaw”, „zmień”, „zresetuj”, „wyślij”),
   dostaje `out_of_scope` z szablonu: „Czat tylko odczytuje dane – nie wykonuje poleceń (sterowanie, potwierdzanie alarmów).”
   + 3 przykłady pytań. **Testy negatywne obowiązkowo:** „Ile razy wyłączano mieszalnik?”, „Kiedy pompa się zatrzymała?”,
   „Czy alarm został potwierdzony?” → zwykła ścieżka.
4. **`ranking` z jednym urządzeniem – bez cichej zamiany na `energy_summary`**, bo to zmieniłoby sens pytania. W k5: takie wywołanie
   oznacza pytanie spoza narzędzi, więc kod kieruje je na ścieżkę SQL (model lokalny, komunikat o ok. 1,5 min). Do k5 zostaje odrzucenie
   z obecnym komunikatem.

## Metoda przed Z8 – zbiór niewidziany (ważne przy wyborze modelu)

- **Prompt i reguły zamrażamy w śr 9.12 o 18:00** (commit oznaczony w raporcie k5). Potem nie zmieniamy ich przed Z8.
- Po zamrożeniu architekt dopisuje `tests/chat_holdout.yaml` – ok. 20 nowych pytań, których nikt nie widział przy strojeniu. Sprawdzamy
  w nich tylko (a) narzędzie i (b) parametry, bez liczb. Pytania podajemy w formacie `tests/chat_questions.yaml` – podaj w raporcie k4b
  minimalny wzór wpisu dla (a) i (b).
- Z8 liczy dwa wyniki: **Q01–Q20 = kryterium 17/20 (D14)** i **zbiór niewidziany = sprawdzian ogólności**. Do wyboru modelu bierzemy oba.
  Jeśli model przejdzie Q01–Q20, a na zbiorze niewidzianym wypadnie wyraźnie gorzej, zapisujemy to wprost w raporcie i w Wordzie.

## Kolejność

k4b (punkty 1–3, w razie potrzeby powtórka Z6 na gemma3:4b, informacyjnie) → raport k4b ≤ 1 strona → review → k5 (ścieżka SQL,
`reviewer`, U1 z review k2, punkt 4). Strona k6 może iść równolegle (Z7).
