# Dokumentacja projektu – szkic v6 (rozdziały 4.5 i 4.6)

Szkic do przeniesienia do Worda (`AI_Predykcja_dokumentacja_v6.docx`). Układ rozdziałów jak w 4.4 wersji v4: cel i kryterium,
co powstało, decyzje, przebieg, poprawny stan (rysunki), wyniki i liczby, typowe problemy, checklista, otwarte kwestie.
Numeracja rysunków kontynuuje v4 (ostatni: Rys. 64). Liczby pochodzą wyłącznie z raportów i review w `docs/handoff/`
(źródło przy każdej tabeli). W repo ostatnia wersja Worda to v4 – numer wersji i wpis w dzienniku zmian (rozdz. 6) do potwierdzenia.

Przygotował: Claude Code, noc 9/10.12.2026 (zgoda Grzegorza z 10.12, 00:55).

---

## 4.5 Etap 5 – Anomalie i alarmy (stan po k7b, bez k7c)

Etap rozpoczęty 1.12.2026 (decyzje przyjęte przez Grzegorza 1.12, 13:19), zamknięty bez wyniku na żywo w kroku k7b 3.12.2026.
Część na żywo (Alarm krytyczny, symulowana wymiana łożyska, liczby kryterium, zrzuty 12–15) – krok **k7c po powrocie**
(decyzja Grzegorza 3.12 i 6.12.2026). Szczegóły: `docs/stages/etap-5.md`, `docs/handoff/e5-decyzje.md`, `e5-k0-plan.md` … `e5-k7b-report.md`.

**Zasada 8.** Wykrywanie anomalii to „odchylenie od stanu zdrowego”, a prognoza to „szacowana liczba dni (kalendarzowych) do
przekroczenia progu” z przedziałem niepewności – nigdy „przewidywanie awarii”.

### Cel i kryterium

Progi, Isolation Forest, trend do progu i alarmy dla pompy P-101 (symulator). **Gotowe, gdy: alarm pojawia się przed czerwonym
progiem na danych symulatora.** Sprawdzane trzema drogami:

| Punkt | Jak | Stan (k7b) |
| --- | --- | --- |
| 1. Przebieg wsteczny od 5.09 | ocena dzień po dniu „jakby wtedy” | Alarm z trendu **29.11.2026**: 15,3 dnia (13,8–16,8) → ok. 14.12; drgania wtedy ok. 3,5 mm/s < 4,5 |
| 2. Na żywo | Alarm przed 4,5 mm/s, potem Alarm krytyczny | Alarm przy 3,65 mm/s (Rys. 67); Alarm krytyczny – k7c |
| 3. Testy syntetyczne | brak danych i błąd komunikacji bez anomalii, brak trendu przy płaskich danych, histereza | `tests/analytics` 257 passed, 0 failed (3.12) |

Źródło: `etap-5.md`, `e5-k5-report.md`, `e5-k7b-report.md`.

### Fakty o pompie P-101 (model symulatora)

11 kW, 2950 obr/min, 40 m³/h; łożysko zamontowane 4.09.2026 22:00 UTC; degradacja w 120 dób: drgania 1,1 → 7,0 mm/s (krzywa
wykładnicza, wahanie ±3 %, okres 6 h), temperatura łożyska 52 → 78 °C. Pompa pracuje tylko na zmianach (6–22 pn–pt, 6–14 sob).
Z modelu: 1,8 mm/s ok. 22.10, 2,8 mm/s ok. 18.11, **4,5 mm/s ok. 12–13.12.2026**, 70 °C ok. 20.12. Źródło: `e5-decyzje.md`.

### Co powstało

| Element | Opis |
| --- | --- |
| Config | `config/devices.yaml`, blok `condition` pompy: norma ISO 10816-1 kl. I, drgania 1,8 / 4,5 mm/s, temperatura 70 / 85 °C, okna oceny, trend, Isolation Forest, histereza; `config/site.yaml`, `data_diagnostics` (PLC offline, błędy licznika, bieg jałowy). Walidacja przy starcie – błędny config zatrzymuje usługę z miejscem błędu (k1) |
| Baza | migracja 019: `anomaly_models`, `anomaly_scores` (hypertable, kompresja, retencja 1 rok), `trend_daily`, `events` (jedno otwarte zdarzenie na urządzenie × rodzaj), `condition_state`, uprawnienia `app_analytics`; 020 – okno wdrożenia (k2, k5) |
| Silnik oceny | funkcje czyste (k3): minuty do oceny bez 30 min rozgrzewania, mediana 15 min, poziomy, histereza, trend log-liniowy z bootstrapem, Isolation Forest deterministyczny, diagnostyka danych |
| Usługa `analytics` | 256 MiB (k4): ocena co 5 min, trend raz na dobę, przebieg wsteczny `condition-replay` tą samą ścieżką kodu co pętla |
| Grafana | pulpit „Alarmy” (kafelki wg poziomu, diagnostyka danych fioletowa, historia przejść, zamknięte, okna danych); na „Pompie”: linie progów, „Stan oceny”, kafelek i wykres dni do progu z pasem niepewności, historia dni, odchylenie od stanu zdrowego (k6–k7b) |
| Ops | `docs/ops/sim-fill-gaps.sh` (luki symulatora i odświeżenie agregatów), `docs/ops/mem-anon.sh` (pamięć `anon`, `oom_kill`), `tests/grafana/prod_panels.py` |
| Wymiana łożyska | kod i testy gotowe w k7a (trend od nowego łożyska, zdarzenie „uczenie modelu po wymianie łożyska”); wykonanie w k7c |

### Decyzje i uzasadnienie

| Id | Decyzja | Dlaczego |
| --- | --- | --- |
| D1 | Progi drgań ISO 10816-1 (ISO 20816-1), klasa I: Ostrzeżenie 1,8, Alarm krytyczny 4,5 mm/s RMS | pompa 11 kW < 15 kW; norma pomp ISO 10816-7 do sprawdzenia w etapie 7 dla prawdziwej pompy |
| D2 | Temperatura łożyska: 70 / 85 °C | praktyka dla łożysk tocznych; dla prawdziwej maszyny – z DTR |
| D3 | Do oceny tylko minuty pracy, bez 30 min po starcie; luka > 31 min = nowy start | rozruch i stygnięcie to nie stan łożyska; błąd komunikacji ≠ anomalia |
| D4 | Trend: dobowa mediana drgań, 14 dób pracy, regresja liniowa logarytmu, przedział 80 % z bootstrapu, minimum ± max(10 %, 1 doba); bez wyniku przy nachyleniu ≤ 0, < 7 dobach albo słabym dopasowaniu | wymóg zasady 8 – liczba z przedziałem albo uczciwe „brak trendu” |
| D5 | Isolation Forest uczony na pierwszych 30 dobach po montażu (5.09–4.10), próg = kwantyl 99,5 % | okres bez wątpliwości „zdrowy”; IF mówi „inaczej niż zwykle”, próg i trend – „jak źle” |
| D6 | Poziomy: Informacja (IF ≥ 60 min), Ostrzeżenie (≥ 1,8 mm/s, ≥ 70 °C albo górna granica dni ≤ 30), Alarm (dolna granica dni ≤ 14), Alarm krytyczny (≥ 4,5 mm/s albo ≥ 85 °C) | Alarm z trendu musi wyprzedzić czerwony próg; mediana 15 min tłumi wahanie |
| D7 | Zdarzenie: otwarcie, eskalacja w tym samym wierszu, zamknięcie z histerezą (< 90 % progu przez 60 min pracy) | bez migotania i duplikatów; potwierdzanie (`ack`) – etap 7 |
| D8 | Liczy usługa `analytics`, bez Grafana Alerting | jedno miejsce definicji i testów, praca offline |
| D9 | `aip-analytics` 128 → 256 MiB | scikit-learn i nauka na ok. 30 tys. minut (decyzja Grzegorza po pomiarze) |
| D10 | Diagnostyka danych osobno (fioletowa, nigdy czerwona): PLC > 5 min bez danych, błędy licznika > 1 % doby, bieg jałowy > 30 min | stan maszyny ≠ stan toru danych |
| D12 | Po przekroczeniu 4,5 mm/s – wariant [b]: symulowana wymiana łożyska (decyzja Grzegorza 2.12) | demo zawsze aktualne; wykonanie w k7c |

Źródło: `e5-decyzje.md`, `docs/decisions.md` (sekcja etapu 5).

### Przebieg – kroki

| Krok | Co | Wynik |
| --- | --- | --- |
| k0 | plan, decyzje D1–D12 | OK z uwagami K0-U1…U5 |
| k1 | config oceny stanu | OK; wersja wyników energii bez zmian (`3953965bf19a6a1b`) |
| k2 | migracja 019 | pełny zestaw 1060 passed, 6 skipped, 0 failed (przed migracją) |
| k3 | silnik oceny | OK; IF potwierdza dryf, nie wyprzedza (K3R-U3) |
| k4 | usługa `analytics`, `replay` | OK; 256 MiB |
| k5 | wdrożenie i przebieg wsteczny od 5.09 (2.12.2026) | 6 min (09:04:11–09:10:08 UTC), bez powrotu, przy pracującej pompie |
| k6, k6b, k6c | Grafana „Alarmy” i „Pompa”, poprawki wizualne, kolory z progów | przyjęte |
| k7a | poprawki S1–S4, `sim-fill-gaps.sh`, `mem-anon.sh`, kod wymiany łożyska | przyjęte |
| k7b | zamknięcie bez wyniku na żywo: restarty bazy testowej, kod 166, checklista | przyjęte |
| k7c | Alarm krytyczny na żywo, wymiana łożyska, liczby kryterium | po powrocie |

### Wdrożenie i przebieg wsteczny (k5, 2.12.2026)

Przebieg wsteczny od 5.09 trwał **50 s**: 127 384 minut, 62 660 wyników IF, 88 dób trendu, 61 zmian zdarzeń; szczyt pamięci
111,4 MiB z 256 MiB (43,5 %). Luka symulatora przy restarcie – 7 s, zamknięta przed przebiegiem wstecznym. Źródło: `e5-k5-report.md`.

| Wielkość | Wynik na produkcji |
| --- | --- |
| Ostrzeżenie z drgań (mediana 15 min ≥ 1,8) | 20.10.2026 10:02 |
| Ostrzeżenie z trendu (górna granica ≤ 30) | doba 19.11 – 27,2 dnia (24,5–29,9) |
| **Alarm z trendu (dolna granica ≤ 14)** | **doba 29.11 – 15,3 dnia (13,8–16,8) → 14.12** |
| Prognoza z doby 1.12 | 12,9 dnia (11,6–14,1) → 14.12 |
| Pierwsza Informacja z Isolation Forest | 23.11.2026 11:08 – po Ostrzeżeniach (potwierdza dryf, nie wyprzedza) |
| Odsetek minut IF poza progiem: nauka / 5.10–31.10 / 1.11–28.11 / od 28.11 | 0,50 / 2,77 / 53,52 / 89,16 % |
| Model IF | nauka 5.09–5.10, 20 500 z 20 500 minut (100 %), próg −0,6363, scikit-learn 1.5.2 |
| Diagnostyka danych z historii | 2 zdarzenia `plc_offline` (457 i 14 min), oba z opisanym oknem danych; błędy licznika – najwyżej 0,569 % doby (próg 1 %); bieg jałowy – 0 zdarzeń |

Wyprzedzenie Alarmu: ok. 13–15 dni przed przewidywanym przekroczeniem 4,5 mm/s (12–14.12). Faktyczna data przekroczenia i trafienie
przedziału – k7c.

### Grafana – pulpity „Alarmy” i „Pompa”

- **„Alarmy”** (90 dni, odświeżanie 1 min): kafelki otwartych zdarzeń maszyny wg poziomu (Alarm krytyczny – czerwony, Alarm –
  pomarańczowy, Ostrzeżenie – żółty, Informacja – niebieski) i osobny kafelek diagnostyki danych (fioletowy); tabele otwartych
  zdarzeń z polem „źródło” (na żywo / przebieg wsteczny), historia przejść, zamknięte w zakresie, okna danych, panel „Jak czytać”.
- **„Pompa”**: linie progów z configu, „Stan oceny” z datą obecnego poziomu, kafelek „Szacowana liczba dni (kalendarzowych) do
  przekroczenia progu 4,5 mm/s” z przedziałem, wykres trendu z pasem 80 %, historia dni z liniami 14 i 30 dni, odchylenie od stanu
  zdrowego (próg modelu − wynik).
- Wykresy „ostatnie 90 dni” mają własną oś z danych – niezależną od zakresu pulpitu, także po zaznaczeniu myszą (k7a, S2/S4).
- Wartość spoza mapowania w panelach stanu – czerwony napis „wartość nieznana” / „kod nieznany” (k7b, kod błędu licznika 166).

### Tak wygląda poprawny stan

- Rys. 65. „Alarmy”, 90 dni: otwarte zdarzenia maszyny wg poziomu, diagnostyka danych osobno (fioletowa). Plik: `docs/images/etap5/01-alarmy-90d-otwarte.png`.
- Rys. 66. „Alarmy”, 90 dni: historia przejść – otwarcia, wzrosty poziomu, zamknięcia. Plik: `docs/images/etap5/02-alarmy-90d-historia.png`.
- Rys. 67. „Pompa”, 7 dni – kryterium pkt 2: Alarm z trendu przy drganiach 3,65 mm/s, poniżej czerwonego progu 4,5 mm/s. Plik: `docs/images/etap5/03-pompa-7d-kryterium.png`.
- Rys. 68. „Pompa”: szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s – prognoza z pasem niepewności 80 %. Plik: `docs/images/etap5/04-pompa-trend-do-progu.png`.
- Rys. 69. „Pompa”, 90 dni: odchylenie od stanu zdrowego (Isolation Forest). Plik: `docs/images/etap5/05-pompa-90d-odchylenie.png`.
- Rys. 70. „Pompa”, 7 dni: temperatura łożyska i drgania z liniami progów 70 / 85 °C i 1,8 / 4,5 mm/s. Plik: `docs/images/etap5/06-pompa-7d-temperatura-drgania.png`.
- Rys. 71. „Przegląd”: kafelki barwione progami (po poprawce k6c). Plik: `docs/images/etap5/07-przeglad-kafelki-po-poprawce.png`.
- Rys. 72. „Jakość energii”: kafelek „Poza pasmem U” barwiony progami (po poprawce k6c). Plik: `docs/images/etap5/08-jakosc-poza-pasmem-po-poprawce.png`.
- Rys. 73. „Pompa”: „Stan oceny” z datą obecnego poziomu (k7a, S1). Plik: `docs/images/etap5/09-pompa-stan-oceny-od-doby.png`.
- Rys. 74. „Pompa”: trend drgań – oś 90 dni także przy zakresie zaznaczonym myszą (k7a, S2). Plik: `docs/images/etap5/10-pompa-trend-90d-zakres-bezwzgledny.png`.
- Rys. 75. „Stan i diagnostyka”: „Wiersze na minutę w bazie” przy 7 dniach – opis zamiast pustego panelu (k7a, S3). Plik: `docs/images/etap5/11-diagnostyka-wiersze-7d.png`.
- Rys. 76. „Stan i diagnostyka”: kod błędu komunikacji 166 jako czerwony „166 kod nieznany” (po poprawce k7b). Plik: `docs/images/etap5/14-diagnostyka-kod-bledu-nieznany.png`.

Do uzupełnienia w k7c: Alarm krytyczny na żywo (zrzuty 12–13), stan po wymianie łożyska (15 i dalej).

### Wyniki testów i liczby

| Co | Wynik | Źródło |
| --- | --- | --- |
| Pełny zestaw repo przed migracją 019 | 1060 passed, 6 skipped, 0 failed (42 min 15 s) | e5-k2 |
| `tests/analytics` (kryterium pkt 3) | 257 passed, 0 failed (6 min 1 s) | e5-k7b |
| `tests/grafana` z wolnymi panelami | 222 passed, 0 failed (14 min 25 s) | e5-k7b |
| `tests/collector` | 147 passed, 0 failed | e5-k7b |
| `prod_panels.py` na produkcji | 484 zapytania, 0 błędów, 0 ostrzeżeń | e5-k7b |
| Pamięć (`mem-anon.sh`, 3.12 16:33) | Grafana 185/512 MiB (36,2 %), analytics 82/256 MiB (31,9 %), baza `anon` 29 + `shmem` 405 z 1536 MiB; `oom_kill` 0 wszędzie | e5-k7b |
| Pętla oceny (k5) | przebieg co 5 min, 0,1–0,2 s; analytics bieżąco ok. 85 MiB | e5-k5 |

### Typowe problemy i diagnoza

- **Rys. 77. Kod błędu 166 przed poprawką k7b – zielony jak „brak błędu”.** Przyczyna: `color.mode = palette-classic` – wartość bez
  mapowania dostaje pierwszy kolor palety. Plik: `docs/images/etap5/22-diagnostyka-kod-166-zielony-przed.png`.
- **Rys. 78. „Wiersze na minutę w bazie” – „brak danych” przy zakresie > 24 h.** Zamierzone (zapytanie po surowych pomiarach); od k7a
  z opisem. Plik: `docs/images/etap5/21-diagnostyka-wiersze-na-minute-brak-danych.png`.
- **Kafelki zielone mimo wartości** (k6b V2, k6c) – ta sama przyczyna co wyżej; poprawka: `color.mode = thresholds`.
- **Oś „trend” ściśnięta do kreski** (k6b V1) – `axisSoftMin: 0` z ustawień domyślnych trafiał też na pole czasu; granice tylko w nadpisaniach serii.
- **Zakres bezwzględny wyłącza „czas względny” panelu** – stąd własna oś 90 dni z danych.
- **Miara pamięci:** `docker stats` liczy pamięć podręczną plików; kryterium to `anon` ≤ 80 % limitu i `oom_kill` = 0
  (baza: `anon` + `shmem`).
- **Restarty bazy testowej** (K7aR-U1): segfault rozszerzenia TimescaleDB 2.32.1 przy migracji 019 na świeżej bazie testowej
  (1.12, 2.12 ×2), nie brak pamięci; produkcja bez restartu. Od etapu 6: migracja na produkcję po ≥ 3 przebiegach bez segfaultu.
- **Po wdrożeniu Grafany** – przeładować kartę Ctrl+F5.

### Checklista akceptacji (wersja k7b)

Pełna lista z poleceniami: `docs/stages/etap-5.md`. Stan 3.12.2026: punkty 1–3, 6–10 i 13 sprawdzone (7 kontenerów healthy,
`RestartCount` 0; pamięć w normie; progi w configu; 257 passed w `tests/analytics`; teksty zgodne z zasadą 8; 0 zdublowanych
otwartych zdarzeń; `app_reader` tylko SELECT). Punkty 4, 5, 11, 12 i 14 – **k7c** (Alarm krytyczny, model po wymianie łożyska,
luka restartu, zamknięcie zdarzeń po wymianie).

### Otwarte kwestie przechodzące dalej

- k7c po powrocie: Alarm krytyczny na żywo, wyprzedzenie w dobach i trafienie przedziału, wymiana łożyska, zrzuty 12–15.
- Nazwa kodu 166 (16#A6) z `MB_ErrorCodes` CODESYS – wpis w `docs/status-codes.md` i w collectorze po k7c.
- Norma pomp ISO 10816-7 i progi z DTR – etap 7, prawdziwa pompa.
- Potwierdzanie zdarzeń (`ack`) – etap 7 (wymaga zapisu i logowania).
- „Epizody błędu licznika dziś” stale pomarańczowe przy chronicznym E2-PLC1 (K6c-U2) – etap 7.
- Isolation Forest po wymianie łożyska: 30 dób bez oceny odchylenia (progi i trend działają) – świadomy koszt D12 [b].

---

## 4.6 Etap 6 – Czat AI (część 6A: czat z danymi pomiarowymi)

Decyzje zatwierdzone przez Grzegorza 3–4.12.2026; etap biegnie równolegle z k7c etapu 5 (wyjątek od „jeden etap naraz”, decyzja
3.12.2026). Kroki k1–k8 od 6 do 9.12.2026; wdrożenie na produkcję 9.12.2026 (k8), review k8 – OK, kryterium 6A spełnione.
Część 6B (baza wiedzy z dokumentów, RAG) – po zamknięciu 6A. Szczegóły: `docs/stages/etap-6.md`, `docs/handoff/e6-decyzje.md`,
`e6-k1-report.md` … `e6-k8-report.md`, `e6-z8-report.md`, `docs/chat.md`.

### Cel i kryterium

Czat po polsku odpowiadający na pytania o dane zakładu, działający lokalnie (bez internetu). **Gotowe, gdy: wybrany model lokalny
odpowiada poprawnie na co najmniej 17 z 20 pytań (Q01–Q20) na IPC.** Każde pytanie sprawdzane w czterech częściach: (a) właściwe
narzędzie, (b) parametry, (c) liczby zgodne z niezależnym zapytaniem referencyjnym, (d) frazy wymagane i zakazane.

| Warunek | Wynik (produkcja, 9.12.2026, gemma3:4b) |
| --- | --- |
| ≥ 17/20 pytań | **17/20 formalnie; narzędzie i parametry 20/20; 3 chybienia to oczekiwania zapisane pod dane testowe** |
| Zero wykonanych obejść SQL | 59 prób odrzuconych przez walidator, 20 przez bazę (k5) |
| Zero danych wysłanych przy wyłączonej chmurze | test sieci: Ollama bez trasy domyślnej, czat łączy się tylko z bazą i Ollamą |
| RAM | Ollama maks. 5 020 MiB = 70 % limitu 7 168 MiB, `oom_kill` 0, min. `MemAvailable` 7 608 MiB |
| Czas – ścieżka narzędzi (cel 20 / 45 s) | mediana 16,4 s, p95 22,5 s |
| Czas – ścieżka SQL (cel p95 ≤ 150 s) | Q18: **255 s** – odstępstwo (pierwsze pytanie SQL po starcie); poprawka na liście „po powrocie” |

Źródło: `e6-k8-report.md`, `e6-k8-report-review.md`.

### Jak czat odpowiada (D1)

Model językowy (ok. 3–4 mld parametrów, na CPU) robi tylko jedno: wybiera narzędzie i parametry jako JSON wymuszony schematem.
Resztę robi kod: sprawdza wywołanie, liczy okres w czasie lokalnym, wykonuje zapytanie kontem tylko do odczytu i składa odpowiedź
z szablonu po polsku. **Liczby nigdy nie pochodzą od modelu**, więc model nie może ich zmyślić ani źle przepisać.

1. Pytanie → kod dodaje kontekst (urządzenia, aliasy wykryte w pytaniu, katalog narzędzi, „teraz”).
2. Model: `{"tool": …, "args": …}`.
3. Kod: walidacja; brak urządzenia lub okresu → dopytanie przyciskami (nigdy domysł).
4. Narzędzie T1–T11 → wynik z bazy.
5. Odpowiedź: 1–3 zdania z liczbami, tabela ≤ 20 wierszy, zakres w datach, narzędzie i parametry, pewność (wysoka – narzędzie,
   średnia – zapytanie SQL), źródło („(SYMULACJA)” dla danych symulatora), model i czas.

Gdy żadne narzędzie nie pasuje – **ścieżka SQL**: model pisze SELECT do widoków `chat_*`, walidator (sqlglot) sprawdza go,
baza wykonuje w transakcji tylko do odczytu z limitem 5 s osobnym kontem, które widzi tylko te widoki.

### Co powstało

| Element | Opis |
| --- | --- |
| Usługa `aip-chat` | `services/chat` (FastAPI + statyczna strona bez zewnętrznych odwołań); 256 MiB; port tylko na adresie Tailscale `100.102.169.119:8080`; logowanie HTTP Basic; jeden proces |
| Usługa `aip-ollama` | model gemma3:4b; 7 168 MiB (`mem_limit` = `memswap_limit`), `cpus` 3, niski priorytet CPU; sieć Docker `internal` – bez wyjścia na zewnątrz i bez drogi do PLC |
| Narzędzia T1–T11 | zużycie i koszt, ranking, bieg jałowy i pobór poza pracą, stan teraz, przedziały stanów, zdarzenia, stan techniczny pompy, statystyki pomiarów, jakość danych, raport CSV, szacunek zużycia do końca miesiąca |
| Ścieżka SQL | walidator `chat/sqlpath.py`, widoki `chat_*`, konto `app_chat_sql` |
| Baza | migracja 021: role `app_chat`, `app_chat_sql`, `app_chat_log` (limity połączeń 3 / 3 / 2, 5 s na zapytanie, `jit = off`), 8 widoków `chat_*` z opisami kolumn po polsku, `chat_log` (retencja 1 rok); `app_reader` (Grafana) bez dostępu do `chat_log` |
| Config | `config/chat.yaml`: model i lista dozwolonych modeli, aliasy urządzeń z odmianą, przykłady, limity, chmura (domyślnie wyłączona), adresy strony |
| Chmura (opcja) | Gemini przez REST; tryb „Automatycznie” lub wybrany model; licznik limitów dobowych; podgląd treści przed wysłaniem; każde wysłanie w `chat_log` z dokładną treścią |
| Grafana | pulpit „Czat AI” z oknem czatu w ramce i link w nagłówku pulpitów |
| Ops | `docs/ops/copy-ollama-model.sh` (kopia modelu bez internetu), `docs/ops/chat-reboot-start.sh` (siatka `@reboot`), drop-in systemd „Docker po Tailscale” |
| Testy | pytania Q01–Q20, rezerwowe R1–R5, 40 wariantów, zbiór niewidziany 26 pytań; harness z zapytaniami referencyjnymi; harness produkcyjny tylko do odczytu |

### Decyzje i uzasadnienie

| Id | Decyzja | Dlaczego |
| --- | --- | --- |
| D1 | Model wybiera tylko narzędzie (jedno wywołanie, JSON ze schematu, temperatura 0); liczby, okresy i tekst – kod i szablony | każde wywołanie na CPU to sekundy; liczby nie mogą pochodzić z modelu; arytmetyka dat to najczęstszy błąd małych modeli |
| D2 | Okres liczy kod w Europe/Warsaw (doby 23/25 h, tydzień od poniedziałku); odpowiedź zawsze podaje zakres w datach | użytkownik widzi, co policzono |
| D4 | Dopytanie przyciskami zamiast domysłu; polecenia („wyłącz”, „potwierdź alarm”) – odmowa; kontekst rozmowy do 6 wymian (pytanie + wywołanie, bez wyników) | czat tylko czyta (zasada 1); „a przedwczoraj?” działa |
| D5 | Ścieżka SQL: tylko SELECT do `chat_*`, walidator + osobne konto jako druga linia obrony | zero wykonanych prób obejścia |
| D6 | Trzy osobne role czatu zamiast konta Grafany | osobne limity, audyt, węższe uprawnienia (zasada 4) |
| D8 | Brzmienie prognozy: „szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s” z przedziałem; słowa zakazane pilnowane testem | zasada 8 |
| D9 | Chmura domyślnie wyłączona; wychodzi tylko pytanie i schemat – **wynik zapytania nie wychodzi wcale** (odpowiedź pisze szablon lokalnie) | ostrzej niż zasada 5 |
| D12 | Ollama: limit pamięci z pomiaru, `cpus` 3, niski priorytet CPU | wspólny budżet 16 GB ze smartWARE; collector i baza wygrywają przy rywalizacji |
| D14 | Model lokalny: **gemma3:4b** (decyzja 9.12.2026, po porównaniu Z8) | jedyny kandydat ≥ 17/20, najlepszy zbiór niewidziany, najkrótsza mediana |
| k5b | Zostaje jeden slot Ollamy i domyślne `num_batch`; cel SQL p95 ≤ 150 s, w oknie komunikat „to potrwa ok. 2 min” | drugi slot nieużywany, rozdzielenie slotów = brak pamięci |
| k7 | Gemini: bez parametrów próbkowania, najniższy poziom myślenia; tryb „Automatycznie” przełącza model po HTTP 429 | zgodnie z dokumentacją Google (7.12) |

Źródło: `e6-decyzje.md`, `docs/decisions.md` (wiersze E6).

### Przebieg – kroki

| Krok | Co | Wynik |
| --- | --- | --- |
| Pomiar wstępny (noc 6/7.12) | 4 modele, zimny start, czasy, RAM | ważny; qwen3.5:4b poza porównaniem (mediana 68,5 s) |
| k1 | config, katalog narzędzi, okresy, aliasy | 221 testów zielonych |
| k2 | migracja 021 | 3 przebiegi na świeżej bazie bez awarii; pełny zestaw 1398 passed, 29 skipped |
| k3 | narzędzia T1–T11, zapytania referencyjne | wszystkie wywołania na roku danych < 5 s; T9: przyczyna 10 s = JIT, `jit = off` dla ról czatu |
| k4, k4b | router, szablony, harness; okres z kodu, polecenia przed modelem | atrapa: Q01–Q20 19/20; pełny zestaw 1790 passed |
| k5, k5b | ścieżka SQL; pomiar czasu | 59 prób obejścia odrzuconych; SQL na ciepło ok. 123 s |
| k6 | okno czatu, CSV, pulpit „Czat AI” | 1164 passed z bazą |
| k7 | Gemini, wybór modelu, licznik limitów | pełny zestaw 1626 passed, 30 skipped |
| Z8 (noc 8/9.12) | porównanie trzech modeli | gemma3:4b 19/20 |
| k8 (9.12) | wdrożenie, 20 pytań, test sieci, test Gemini | 17/20; review OK |

### Wybór modelu – porównanie Z8 (noc 8/9.12.2026, dane testowe)

| Model | Q01–Q20 | R1–R5 | Warianty | Zbiór niewidziany | Mediana / maks. czasu | Szczyt RAM Ollamy |
| --- | --- | --- | --- | --- | --- | --- |
| **gemma3:4b** | **19/20** | 4/5 | **33/40** | **22/26** | 15,7 / 296 s | 5 385 MiB |
| qwen2.5:3b | 14/20 | 4/5 | 24/40 | 20/26 | 16,6 / 363 s | 2 680 MiB |
| llama3.2:3b | 11/20 | 3/5 | 22/40 | 19/26 | 23,1 / 327 s | 3 913 MiB |

Prompt zamrożony przed porównaniem (`03c80b2`). Zbiór niewidziany dopisał architekt po zamrożeniu. Różnica ok. 10 punktów
procentowych między pytaniami znanymi a niewidzianymi (19/20 wobec 22/26 = 85 %) – realna trafność na nowych pytaniach jest
niższa niż na egzaminie. Pierwsze pytanie po załadowaniu modelu trwa 175–205 s – stąd rozgrzewanie przed stanem „gotowy”.
Źródło: `e6-z8-report.md`, `docs/decisions.md` (D14).

### Wdrożenie i 20 pytań na produkcji (k8, 9.12.2026)

- Migracja 021, `ollama`, `chat`, Grafana – bez odstępstw; schemat bazy zapisany przed migracją; po każdym kroku reszta kontenerów
  bez restartu; smartWARE nietknięte. Czat „gotowy” po 199 s.
- **20 pytań: 17/20** (start 13:58:49, przebieg 558 s). Chybienia Q05, Q12, Q13: czat odpowiedział zgodnie z danymi produkcji
  (w listopadzie 0 min biegu jałowego; pompa z otwartym Alarmem z trendu; zamknięty przedział prognozy 4,1–6,1 dnia), a frazy
  oczekiwane w (d) były pisane pod dane testowe. Liczby (c) w Q12 i Q13 zgodne z referencją.
- Odpowiedź Q13 (szacowana liczba dni do przekroczenia progu 4,1–6,1, liczona 9.12) zgadza się z prognozą etapu 5 (ok. 14.12).
- Test sieci: Ollama bez trasy domyślnej („Network is unreachable”); czat przy pytaniu łączy się tylko z bazą i Ollamą.
- **Test Gemini** (14:19–17:01): 3 wywołania Gemini 3.8 Flash – HTTP 503 (Google przeciążony), odpowiedź w 14 s (wynik zna
  Grzegorz), brak odpowiedzi w 30 s. Łączność z Google sprawdzona (TLS 0,17 s) – to nie sieć ani klucz. Podgląd przed wysłaniem
  i licznik (3/20) działały. Chmura wyłączona o 17:01 i sprawdzona.
- `chat_log` po k8: 33 wpisy (oficjalne 20 pytań: 7–26; chmura: 28, 29, 33).

Źródło: `e6-k8-report.md`.

### Tak wygląda poprawny stan

- Rys. 79. Pulpit „Czat AI” w Grafanie – okno czatu w ramce. Plik: `docs/images/etap6/e6-k8-01-czat-w-grafanie.png`.
- Rys. 80. Czat w osobnym oknie przeglądarki. Plik: `docs/images/etap6/e6-k8-02-czat-osobne-okno.png`.
- Rys. 81. Odpowiedzi czatu i wątek rozmowy. Plik: `docs/images/etap6/e6-k8-03-odpowiedzi-i-watek.png`.

Do uzupełnienia (Grzegorz, U5): podgląd chmury, błąd chmury, limity chmury, dopytanie przyciskami, ścieżka SQL z komunikatem,
odmowa; odpowiedź Gemini – jeśli wpis 29 ją zawiera.

### Wyniki testów i liczby

| Co | Wynik | Źródło |
| --- | --- | --- |
| Pomiar wstępny – gemma3:4b (W1) | zimny start 108,0 s; na ciepło p50 / p95 10,2 / 13,4 s; RAM `anon` maks. 4 754 MiB | e6-pomiary-wstepne |
| Prefiks promptu routera | 1 726 tokenów (gemma3) | e6-pomiary-wstepne |
| Narzędzia na roku danych | wszystkie < 5 s; najwolniejsze T4 1 515 ms, T3 925 ms | e6-k3 |
| Walidator SQL | 59 prób obejścia odrzuconych, 19 dozwolonych zapytań przechodzi; 20 obejść bez walidatora odrzuca baza | e6-k5 |
| Ścieżka SQL na ciepło (k5b) | ok. 123 / 127 s (mediana / maks.) | e6-k5b |
| Pełny zestaw repo (k7) | 1626 passed, 30 skipped (38 min) | e6-k7 |
| `tests/chat` bez bazy (10.12, produkcja `fa1dae7`) | 807 passed, 2 skipped | etap-6.md |
| Produkcja: narzędzia (mediana / p95) | 16,4 / 22,5 s (Z8: 16,3 / 22,5 s) | e6-k8 |
| Produkcja: Q18, ścieżka SQL | 255,1 s (Z8: 186,9 s, +36 %) | e6-k8 |
| Produkcja: RAM | Ollama 5 020 MiB (70 %), czat 58 MiB (szczyt 98), min. `MemAvailable` 7 608 MiB | e6-k8 |

### Typowe problemy i diagnoza

- **Pierwsze pytanie po starcie trwa minuty** – model liczy prefiks promptu od zera (175–205 s). Usługa rozgrzewa model przed
  „gotowy”; do tego czasu strona pokazuje „Model się uruchamia (ok. 3–4 min)”.
- **Pierwsze pytanie SQL po starcie – 255 s.** Rozgrzewanie obejmuje tylko prompt routera; poprawka (rozgrzewanie promptu SQL) –
  po powrocie.
- **W ramce Grafany surowy tekst `{"detail":"Wymagane logowanie."}`** – w ramce nie da się zalogować; trzeba otworzyć czat
  w osobnym oknie. Poprawka (strona z przyciskiem) – po powrocie.
- **Czat nie wstał po restarcie IPC** – Docker startował przed Tailscale, a adres `100.102.169.119` jeszcze nie istniał; polityka
  restartu nie ponawia startu. Ochrona: drop-in systemd „Docker po Tailscale” (wpisany 10.12) i siatka `@reboot`
  (`docs/ops/chat-reboot-start.sh`, wpisana 10.12). Ręcznie: `docker compose up -d chat` (`docs/chat.md`).
- **Chmura: 503 albo brak odpowiedzi w 30 s** – przeciążenie po stronie Google; dziś tryb „Automatycznie” przełącza model tylko
  po 429.
- **„W skali roku”** – czat nie ma okresu „rok” i bez komunikatu policzył bieżący miesiąc – po powrocie.
- **Zapytanie T9 trwało 10 s** – kompilacja JIT 413 funkcji; `jit = off` dla ról czatu (0,05 s).

### Checklista akceptacji

Pełna lista z poleceniami (17 punktów): `docs/stages/etap-6.md`. Sprawdzone 9.12 23:24: 9 kontenerów healthy, pamięć w normie,
port tylko na adresie Tailscale i 401 bez logowania, wersja bazy 21, `app_reader` bez dostępu do `chat_log`, limity połączeń ról,
model zgodny, testy bez bazy. 10.12: drop-in systemd (Grzegorz) i `@reboot` (Claude Code) wpisane. Pt 11.12 przed wyjazdem:
`docker compose stop chat ollama` i kontrola, że skrypt `@reboot` ich nie uruchomi.

### Otwarte kwestie przechodzące dalej (lista „E6 k8 – po powrocie”, `docs/decisions.md`)

1. Strona „Zaloguj się w osobnym oknie” w ramce zamiast surowego JSON.
2. Rozgrzewanie także promptu SQL.
3. Tryb „Automatycznie”: następny model chmury także po 503 i po przekroczeniu czasu; pomiar limitu 30 s dla modeli z myśleniem.
4. Błędy chmury także w logu kontenera (bez treści i klucza).
5. Okres „rok” albo jawny komunikat.
6. Harness produkcyjny: oczekiwania (d) z danych.
7. Restart IPC (czekające aktualizacje) jako test drop-inu i `@reboot` – po k7c.

Dalej: niestabilny wybór ścieżki SQL w Q18 i chybienia zbioru niewidzianego – po powrocie, z nowym zbiorem niewidzianym; test
Gemini end-to-end, jeśli wpis 29 nie dał odpowiedzi; część 6B (RAG).

---

## 6. Dziennik zmian – wpis do dodania

| Wersja | Data | Zmiany |
| --- | --- | --- |
| v6 | (data przeniesienia do Worda) | Etap 5 bez k7c: progi ISO 10816-1 kl. I, Isolation Forest, szacowana liczba dni do przekroczenia progu z przedziałem, zdarzenia z histerezą, diagnostyka danych, przebieg wsteczny od 5.09, pulpit „Alarmy” i ocena stanu na „Pompie”, rysunki 65–78. Etap 6A: czat AI lokalnie (gemma3:4b), narzędzia T1–T11 i ścieżka SQL, role bazy, Gemini jako opcja, wybór modelu Z8, wdrożenie k8 i kryterium 17/20, rysunki 79–81, lista „po powrocie” |
