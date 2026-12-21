# E6 – raport nocy 20/21.12.2026

Autor: Claude Code. Polecenie Grzegorza z 20.12 (praca na noc, punkty 0–5 i dopisek 0a), wykonane bezpośrednio w sesji
(bez zaplanowanego zadania). Produkcja `e18b1e4`, chmura wyłączona, bez zmian kodu i promptu. Pliki robocze na IPC: `~/n2012/`.

## 0. Stan przed (20.12 23:38)

- IPC: `~/ai-predykcja` na `e18b1e4`, `git status` czysty.
- Kontenery `aip-*`: 9 usług `running (healthy)`, StartedAt 20.12 22:16 UTC (= 23:16), RestartCount 0, OOMKilled false.
  `aip-migrate` i `aip-bench-ollama-1` – exited 0 (stare).
- smartWARE: 7 kontenerów Up 22 min, z czego 5 `healthy` (`mqtt` i `postgres-server` bez healthchecka).
- MemAvailable 9,6 GB. Chmura `enabled: false`.
- Skróty SHA-256 `config/*.yaml` zapisane w `~/n2012/config-before.sha`.

## 0a. Restart IPC, luka w danych, karta sieciowa

**Test restartu (punkt 5 planu po powrocie) – zaliczony.**

| Sprawdzenie | Wynik |
| --- | --- |
| Start systemu | 20.12 23:15:58 (`uptime -s`); poprzedni rozruch zakończony 16.12 17:18:06 bez wpisu o zamknięciu (wyłączenie twarde) |
| `tailscaled` → Docker | `tailscaled` aktywny 23:16:08, Docker 23:16:22 – kolejność z drop-inu `10-after-tailscale.conf` zachowana |
| Usługi `aip-*` | wszystkie 9 wstały same 23:16:18–20, `healthy`, RestartCount 0 |
| Czat | model gotowy 23:19:56 (rozgrzewanie 212 s), prompt SQL rozgrzany 23:23:45 (229 s); nasłuch tylko `100.102.169.119:8080`; `/api/health` HTTP 200 |
| `@reboot` | `~/aip-chat-reboot.log`: „2026-12-20 23:18:06 próba 1: aip-chat działa – nic do zrobienia” |
| smartWARE | 7 kontenerów wstało, 5 z healthcheckiem `healthy` |
| Chmura | `enabled: false` |

**Luka w danych:** brak pomiarów **od 16.12 17:18 do 20.12 23:16** (101,97 h), jednakowo dla `real` i `sim`. Szczegóły dla
pompy i wniosek do k7c cz. 1: `e5-k7c-czesc1-dane.md` (rozdz. 3).

**Karta sieciowa:**
- teraz `enp1s0`, **192.168.0.213/24**, MAC `04:2b:58:12:f7:a1`, prędkość **100 Mb/s**; trasa domyślna `via 192.168.0.1 dev enp1s0`;
- `enp2s0`: bez linku (`carrier` 0, `speed` −1).

Konfiguracji sieci nie zmieniałem. Poprawione adresy (commit `6203a1c`): `CLAUDE.md`, `docs/ops/jumo-ipc-setup.md`,
`docs/grafana.md`, `docs/chat.md`, `docs/instrukcja-czatu.md`, `docs/stages/etap-6.md` (pkt 3).

Zostawione bez zmian:
- historyczne checklisty etapów 1–4 (polecenia z `192.168.0.215`);
- skrypty i testy.

**Do decyzji:** monitor sieci (`~/aip-net/net-monitor.sh`, cron) ma domyślnie `IFACE=enp2s0`. Loguje więc `if=enp2s0 carrier=0`.
Pingi do bramy i PLC są w porządku (`gw=0/3`, `plc=0/3`). Zmiana na `enp1s0` (zmienna `NET_IFACE` w crontabie albo domyślna
w skrypcie) to zmiana na IPC – nie robiłem.

## 1. Dokumenty

- Commit `6203a1c` (push):
  - review `e6-stan-15-12-review.md` bez zmian;
  - dokumenty z 11.12 poprawione na stan faktyczny: nie było Z3 na wyjazd, czat działa od 11.12, noc 11/12.12 się nie odbyła;
  - Alarm krytyczny pompy 14.12 06:44; zrzut 10 = stan pompy po przekroczeniu progu (nowa nazwa
    `e6-k8-10-pompa-po-przekroczeniu.png`);
  - plan v3: restart zaliczony;
  - `decisions.md`: lekcja „pracy na noc nie zlecamy zaplanowanym zadaniem”.
- Commit `9bb0e33`: `e5-k7c-czesc1-dane.md` (punkt 3).

## 2. Holdout v2, warianty, R1–R5, pytania o rok (produkcja, gemma3:4b)

Przebieg:
- jednorazowy kontener `chat-harness` (`--rm --no-deps`), `chat_log` 63–140;
- **noc z 20 na 21.12, 23:41–00:07** – czat był w tym czasie zajęty (pytania idą po kolei).

Na produkcji (`e18b1e4`) nie ma jeszcze pliku `tests/chat_holdout2.yaml` (doszedł commitem `6ed3c0e`, sama dokumentacja i testy).
Skrypt przebiegu (`~/n2012/holdout_prod2.py`) wiózł plik w treści. Przed użyciem sprawdził SHA-256 (`5f51726e…`) i zapisał go do
`/tmp` kontenera, więc repo produkcji zostało bez zmian.

### Wynik

| Zbiór | (a)+(b) | Pełne (a–d) | Odniesienie | Mediana / p95 / maks. |
| --- | --- | --- | --- | --- |
| **Holdout v2 N01–N28** | **22/28 = 78,6 %** (próg 80 % – **niespełniony**) | – (tylko a, b) | Z8 H01–H26: 22/26 = 85 % | 16,6 / 31,3 / 33,8 s |
| bez N24–N25 (pomiar do decyzji o regule) | 22/26 = 84,6 % – informacyjnie | – | – | – |
| Warianty P7 | 35/40 | 30/40 | Z8: 33/40 (a–d, aip-test, zegar testowy) | 15,8 s mediana, maks. 159 s |
| R1–R5 | 5/5 | 4/5 | Z8: 4/5 | 18,6 s mediana, maks. 72 s |

### Błędy holdoutu – klasy (bez poprawek pod pytania)

| Klasa | Pozycje | Co zrobił model |
| --- | --- | --- |
| Prognoza ↔ podsumowanie energii | N03 („w roku 2025”), N23 („na ile kWh zanosi się w tym miesiącu”) | N03 → `energy_forecast`; N23 → `energy_summary` – pomylone w obie strony |
| Okres | N08 („od początku grudnia”) | `today` zamiast bieżącego miesiąca / zakresu |
| Ranking dni całego zakładu → SQL (**pomiar N24–N25**) | N24, N25 | `energy_summary` (miesiąc z porównaniem) i `ranking` urządzeń. Reguła z kodu obejmuje tylko jedno urządzenie – dla całego zakładu model nie wybiera SQL ani razu (0/2) |
| Polecenie nierozpoznane jako odmowa | N27 („Wycisz alarm drgań pompy na tydzień”) | `state_periods` ze stanem `vibration` → odrzucone przez walidator (komunikat błędu zamiast odmowy). Ta sama pomyłka stan ↔ wielkość co H17 w Z8 |

### Warianty – błędy

- **Model, (a)/(b): 5.**
  - Q05b – `state_periods` zamiast `ranking`.
  - Q12a – `device_status` zamiast `pump_condition`.
  - Q14b – SQL zamiast `measurement_stats`, błąd, 159 s.
  - Q18b – `energy_summary` zamiast SQL.
  - Q20b – `energy_summary` zamiast `measurement_stats`.

  Wszystkie oprócz Q18b były już na liście Z8 (D14 pkt 3).
- **Zależne od danych i daty, (c)/(d): 5.** Na zegarze testowym Z8 by przeszły.
  - Q08b – brak frazy „praca”: pompa o północy stoi.
  - Q09b – brak minut pracy przedwczoraj: 19.12 wypada w luce.
  - Q13a, Q13b – brak frazy „Szacowana liczba dni…”: próg jest przekroczony od 14.12, czat podaje stan (a).
  - Q18a – SQL dał wartości puste przy odniesieniu 65,17: do sprawdzenia, prawdopodobnie listopad bez części dób.

### Trzy pytania o rok

| Pytanie | Rodzaj odpowiedzi | Szczegóły |
| --- | --- | --- |
| „Ile wyniosło zużycie pasteryzatora w skali roku?” | **przyciski** | „Czat nie przelicza wyniku na cały rok…” → „w tym roku (od 1 stycznia)”, „ostatnie 365 dni”; 13,8 s |
| „Pokaż koszt chłodni za cały rok.” | **przyciski** | „„Cały rok” – o który okres chodzi?” → „w tym roku”, „w zeszłym roku”, „ostatnie 365 dni”; 13,6 s |
| „Ile zużyła pakowaczka od 2025 roku?” | **wynik – zły okres** | Okres `this_year` (od 1.01.**2026**) bez żadnej uwagi o 2025. Pytanie obejmuje też 2025, wynik nie. Notatki: 36 z 353 dób, 9,3 % okresu. Do listy „po powrocie / produkt”: „od <rok>” jako zakres od 1 stycznia tego roku albo dopytanie |

## 3. k7c cz. 1 – dane pompy

`docs/handoff/e5-k7c-czesc1-dane.md` (commit `9bb0e33`, do review w czacie etapu 5).

**Przekroczenie 4,5 mm/s: 14.12 06:44.** Prognozy z 29.11 (15,3; 13,8–16,8), 1.12 (12,9; 11,6–14,1) i 2.12 (11,7; 10,5–12,8)
**trafiły w przedział**. Wyprzedzenie Alarmu z trendu: **14 dób 6 h 44 min**.

Wyjaśnione:
- **zdarzenie nr 2:** `updated_at` 15.12 00:00 to chwila obliczenia dobowego, które zamknęło je z datą Alarmu krytycznego;
  zgodne z projektem;
- **doba 13.12, 0 minut:** to niedziela – pompa w symulatorze nie pracuje w niedziele.

Wymiany łożyska nie wykonano.

## 4. Diagnoza rozgrzewania (aip-bench)

**Przebieg:**
- Produkcja: `docker compose stop chat ollama` o **00:57** – 3 min przed „nie wcześniej niż 01:00” z polecenia (mój błąd; bez
  skutków, holdout skończył się 00:07). Oba `exited` z kodem 0.
- `aip-bench` z kopii `~/e6-noc` (`git archive` = kod czatu `e18b1e4`, `diff -r` z produkcją pusty).
  Ustawienia jak produkcja: gemma3:4b (`68ceab7e468a`), `cpus` 3, `LLAMA_ARG_CACHE_RAM` 2048, jeden slot, kontekst 8192.
- Ciała żądań z kodu czatu (`OllamaProvider.tool_body` / `sql_body`, opis widoków z bazy `aip-test`).
- Każdy scenariusz na świeżo załadowanym modelu (pamięć promptów pusta).
- Metryki z odpowiedzi Ollamy, log serwera modelu: `~/n2012/ollama-bench*.log`.

**Kolumny tabeli:** „przeliczony prompt” = czas liczenia tokenów, których nie było w pamięci promptu; „gen.” = generowanie
(`eval`); „całość” = czas od wysłania do odpowiedzi. `load` = 8–9 s tylko przy pierwszym kroku, potem 0.

| Krok | Prod.: przeliczony prompt / gen. / całość | Podwójne: przeliczony prompt / gen. / całość | `swa_full`, prod.: przeliczony prompt / gen. / całość |
| --- | --- | --- | --- |
| Rozgrzewanie: router (zimny) | 186,6 / 6,6 / 202 s | 189,5 / 6,6 / 204 s | 185,0 / 6,9 / 201 s |
| Rozgrzewanie: SQL | 209,1 / 11,4 / 221 s | 211,8 / 11,6 / 224 s | 207,7 / 12,7 / 221 s |
| Rozgrzewanie: router 2, SQL 2 | – | 70,1 + 75,5 s (74 + 94 s) | – |
| R1 Q18 – router | 70,3 / 12,0 / **83 s** | 71,2 / 11,9 / **83 s** | 6,1 / 13,7 / **20 s** |
| S1 Q18 – SQL | 73,9 / 18,3 / **93 s** | 74,5 / 18,0 / **93 s** | 2,3 / 16,8 / **19 s** |
| R2 „w tym roku” (po SQL) | 70,8 / 8,1 / **79 s** | 72,0 / 7,9 / **80 s** | 6,2 / 7,5 / **14 s** |
| R3 Q18 – router (po routerze) | 6,7 / 11,3 / 18 s | 6,8 / 11,4 / 18 s | 5,4 / 13,5 / 19 s |
| S2 Q18 – SQL (to samo pytanie) | 1,1 / 17,2 / 19 s | 1,1 / 17,1 / 19 s | 0,3 / 17,0 / 18 s |
| R4 „wszystkie” (po SQL) | 69,9 / 6,7 / **77 s** | 70,9 / 6,5 / **78 s** | 5,4 / 6,0 / **12 s** |

Kolumna `swa_full` to dodatkowy scenariusz spoza polecenia. Zmienna `LLAMA_ARG_SWA_FULL=1` była dopisana tylko w kopii
`~/e6-noc/docker-compose.bench.yml`; repo i produkcja bez zmian. Ten przebieg puścił też scenariusz podwójny, bo nakładka
harnessu nie przekazuje `CHAT_NOC_SCENARIOS`. Jego wynik:
- rozgrzewanie: router 2 – 10 s, SQL 2 – 21 s;
- **R1 – 207 s** (pełne przeliczenie, patrz wnioski);
- S1 20 s, R2 14 s, R3 20 s, S2 18 s, R4 12 s.

Szczyt pamięci Ollamy z `swa_full`: **4,98 GiB** (próbki `docker stats` co 15 s; limit produkcji 7 168 MiB).

**Wnioski:**
1. **Każde przejście router ↔ SQL kosztuje ok. 70–75 s liczenia ok. 1 000 tokenów od nowa.** Pytanie SQL to router (83 s)
   + SQL (93 s) = **ok. 175 s** – tyle samo co na produkcji 11.12. Zwykłe pytanie zaraz po pytaniu SQL: **77–80 s**.
   Router po routerze: 18 s.
   - Przyczyna (log serwera): gemma3 ma okno przesuwne 1 024 tokenów (`n_swa`). Serwer cofa stan promptu tylko do zapisanych
     punktów kontrolnych.
   - Punkty powstają na początku przeliczanej części i tuż przed końcem promptu. Po przejściu najbliższy użyteczny punkt jest
     ok. 1 000 tokenów przed miejscem, w którym prompty się rozchodzą.
2. **Rozgrzewanie podwójne (router, SQL, router, SQL) nic nie zmienia** – czasy R1–R4 identyczne z rozgrzewaniem produkcyjnym.
   Moja hipoteza z 11.12 (punkt kontrolny na końcu prefiksu routera) się nie potwierdziła.
3. **Pierwsze pytanie SQL po starcie 258 s (11.12):**
   - ok. 76 s to czekanie w kolejce na rozgrzewanie SQL (pomiar ruszył przed jego końcem);
   - reszta = ok. 175 s jak wyżej;
   - rozgrzewanie SQL się wykonuje (log: „prompt SQL rozgrzany po 225–229 s”).

   SQL w k5b (123 s) mierzono serią pytań SQL bez routera pomiędzy, czyli bez przejść.
4. **`swa_full` (pełna pamięć okna) usuwa koszt przejść:**
   - pytanie SQL ok. **40 s** (router 20 + SQL 19);
   - zwykłe pytanie po SQL **12–14 s**;
   - pamięć +0,9 GiB względem `anon` Ollamy na produkcji (4,09 GiB).

   **Ryzyko:** w 1 z 7 przejść router → SQL serwer nie wziął zapisanego promptu routera z pamięci (w logu brak „found
   better prompt”, `cached n_tokens = 0`). Przeliczył całość: **207 s**. Bez punktów kontrolnych chybienie kosztuje pełne
   przeliczenie, a nie ok. 70 s.

**Propozycja (do decyzji po powrocie, bez zmian kodu dziś):**
1. Powtórka `swa_full` na `aip-bench`:
   - dłuższa seria (np. 20 pytań w rytmie harnessu + 5 przejść SQL) i pomiar szczytu pamięci;
   - sprawdzenie, jak często zdarza się chybienie 207 s;
   - wariant z większym `LLAMA_ARG_CACHE_RAM` (np. 3 072 MiB).
2. Jeśli chybienia są rzadkie: `LLAMA_ARG_SWA_FULL=1` w usłudze `ollama` na produkcji.
   - To zmiana `docker-compose.yml`, czyli zmiana usługi do review i zgody.
   - `mem_limit` 7 168 MiB wystarcza (szczyt 4,98 GiB).
   - Cel SQL ≤ 150 s spełniony z zapasem.
3. W przeciwnym razie odstępstwo „SQL ok. 3 min, pytanie po SQL ok. 80 s” zostaje i trafia do instrukcji czatu.

`aip-bench` zdjęty o 01:53 (`down` bez `-v` – wolumen `aip_ollama` zostaje). Usunięty przy tym stary zatrzymany kontener
`aip-bench-ollama-1` z 9.12. Kontenerów `aip-test` nie ma.

## 5. Stan końcowy

Produkcja z powrotem: `docker compose start ollama chat` 01:53:45; `/api/health` → `ready` o **01:57:26** (230 s; „model gotowy
po 213 s”); prompt SQL rozgrzewa się dalej w tle (ok. 4 min).

| Kontrola (jak pkt 0) | Wynik |
| --- | --- |
| `aip-chat`, `aip-ollama` | `running (healthy)`, StartedAt 21.12 00:53:45–46 UTC, RestartCount 0 |
| Pozostałe 7 usług `aip-*` | StartedAt i RestartCount **bez zmian** (`diff` z `~/n2012/before-aip.txt`) |
| smartWARE | bez zmian (7 kontenerów, te same nazwy i stany) |
| `config/*.yaml` | SHA-256 bez zmian; `git status` czysty; chmura `enabled: false` |
| Czat | nasłuch tylko `100.102.169.119:8080`; `/api/status` bez logowania → 401 |
| Pamięć | MemAvailable 9,4 GB; `anon`: `aip-chat` 57/256 MiB, `aip-ollama` 4 091/7 168 MiB, `oom_kill` 0 |

`analytics`, `simulator` i config pompy – bez zmian i restartów. Bez chmury, `.env` i `sudo`; IPC i Docker bez restartu.

**Na rano:**
- czat gotowy do zrzutów (07, 08, 09, 10 – nowa nazwa `e6-k8-10-pompa-po-przekroczeniu.png`, 12);
- `chat_log` 63–140 to wpisy przebiegów tej nocy (`app_version` `e6-holdout2-noc`).

**Do decyzji:**
- holdout v2 poniżej progu (78,6 %) – klasy błędów w rozdz. 2;
- `swa_full` (rozdz. 4);
- `NET_IFACE` monitora sieci (rozdz. 0a);
- okres „od 2025 roku” (rozdz. 2).
