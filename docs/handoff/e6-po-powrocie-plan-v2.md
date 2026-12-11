# E6 – plan po powrocie, wersja 2 (po review architekta 11.12)

Data: pt 11.12.2026. Autor: Claude Code. Zastępuje `e6-po-powrocie-plan.md`. Podstawa: `e6-noc-11-12-review.md`
(odpowiedzi 1–6, uwagi do kroków); Grzegorz potwierdził odpowiedzi 2, 3, 5 i 6 (11.12).
**Niczego z planu nie wykonuję bez sygnału Grzegorza** – poza krokiem 1a i zmianami na gałęzi z pt 11.12 (raport
`e6-pt-11-12-report.md`).

Stan wyjściowy: produkcja na `be9aaf2` (k8); `aip-chat` i `aip-ollama` zatrzymane (Z3), reszta działa. Gałąź
`e6-po-powrocie` zmienia tylko kod usługi `chat` i testy – bez migracji, bez zmian w `docker-compose.yml`, `config/`,
zależnościach (`requirements`) i Grafanie. Zmienia stały prefiks promptu (okresy roku).

## Kolejność

| # | Krok | Kto | Warunek startu |
| --- | --- | --- | --- |
| 1a | **T7 w stanach po powrocie – bez modelu, tylko `aip-test`** (zrobione 11.12, wynik w raporcie): (a) próg 4,5 mm/s przekroczony, Alarm krytyczny otwarty; (b) okres uczenia modelu po wymianie łożyska. Dla k8 i dla gałęzi. Jeśli k8 odpowiada źle, a gałąź dobrze – **decyzja Grzegorza:** wdrożyć gałąź przed wymianą łożyska (krok 3 dotyka tylko `aip-chat`) albo zrzut 10 bez czatu (pulpit „Pompa”) | Claude | – |
| 1 | **k7c etapu 5** – osobny czat etapu 5. Do końca k7c: bez restartu IPC, `analytics` i `simulator`, bez zmian modelu i configu pompy | Grzegorz + czat etapu 5 | powrót |
| 2 | **Start czatu (wersja k8) w ramach k7c, przed symulowaną wymianą łożyska:** `docker compose start ollama chat`; `/api/health` → `ready` (3–4 min). Warunek: liczby K7-U5 policzone już z historii. Alarm krytyczny (ok. 14.12) zapisze się, gdy czat jeszcze stoi – cel Z3 spełniony. Start zapisuje czat etapu 5 w planie k7c. Zrzuty 07–10 przed wymianą, zrzut 11 po wymianie | Claude na sygnał; zrzuty Grzegorz | sygnał Grzegorza; czat tylko czyta |
| 3 | **Wdrożenie gałęzi `e6-po-powrocie`** (niżej). Przy okazji Grzegorz: `ls -l ~/ai-predykcja/.env*` (bez treści) i usunięcie `.env.bak-20261207`, `.env.save` (stare kopie sekretów); `.env` zostaje | Claude; pliki – Grzegorz | k7c zamknięte (albo wcześniej – decyzja z 1a), „ok” Grzegorza |
| 4 | **Pomiar na prawdziwym modelu i warunek pozostawienia gałęzi** (produkcja, tylko odczyt): **20 pytań harnessem** (`tests/run-harness-prod.sh`, ok. 10 min, 20 wierszy `chat_log`); pierwsze pytanie SQL po starcie (było 255 s, cel p95 150 s); strona logowania w ramce Grafany (zrzut); Q18 ×3 (oczekiwane 3/3 ścieżką SQL); „w tym roku” ×1; **jedno pytanie T7** (stan pompy). **Warunek: ≥ 17/20 i żadne pytanie poprawne w k8 nie jest błędne w (a) ani (b).** Niespełniony → powrót do `aip-chat:k8` | Claude; zrzut Grzegorz | krok 3 OK |
| 5 | **Nowy zbiór niewidziany** (architekt; stary zużyty) – warunek **zamknięcia etapu 6**, nie wdrożenia. W zbiorze dwa pytania o ranking dni całego zakładu (reguła Q18 zostaje dla jednego urządzenia; rozszerzenie tylko, jeśli model się pomyli). Przebieg: holdout i warianty na `aip-bench` nocą | architekt (pytania), Claude (przebieg) | krok 4 OK |
| 6 | **Test Gemini** – tylko za nową zgodą Grzegorza: `cloud.enabled: true` na czas testu, najwyżej **2 wywołania**, `gemini-3.5-flash-lite` wybrany **ręcznie** (bez przełączania; w trybie „Automatycznie” przełączenie po 503 liczyłoby się do limitu 2); zrzuty 04–06; pomiar limitu 30 s; potem `false`, restart `chat`, kontrola skrótu configu. **Jeśli wpis 29 z 9.12 był odpowiedzią Gemini – tylko zrzuty 04 i 06** | Grzegorz + Claude | krok 3 OK |
| 7 | **Restart IPC** jako test drop-inu `10-after-tailscale.conf` i `@reboot`. Czat i Ollama muszą działać przed restartem. Oczekiwane: 9 usług `Up (healthy)`, czat na `100.102.169.119:8080`, `ActiveEnterTimestamp` Dockera późniejszy niż `tailscaled`, w `~/aip-chat-reboot.log` „działa – nic do zrobienia”, smartWARE działa | Grzegorz (`sudo reboot`), Claude (kontrola) | po k7c; okno uzgodnione |
| 8 | **Decyzja: wolumen `aip_ollama`** (aip-bench, ok. 13 GB). Propozycja: usunąć po kroku 5; polecenie i kontrolę podam do akceptacji | Grzegorz | krok 5 zamknięty |
| 9 | **Zamknięcie etapu 6:** checklista (pkt 12–14, zrzuty 04–11), `docs/plan.md` → „Zakończony”, scalenie gałęzi do `main`. **Word v6.1** (k7c + zrzuty 04–11) robi architekt; commit – Claude Code | Grzegorz, architekt, Claude | kroki 2–6 |

## Krok 3 – wdrożenie gałęzi

1. **Przed:** testy gałęzi bez bazy i z bazą na `aip-test`; `StartedAt` / `RestartCount` wszystkich kontenerów i lista smartWARE
   do pliku; `MemAvailable`; `docker tag aip-chat:local aip-chat:k8` (obraz do powrotu);
   `git diff be9aaf2..<gałąź> --stat -- services/chat/requirements.txt services/chat/Dockerfile` → **pusty**.
2. Scalenie `e6-po-powrocie` → `main`, `git pull --ff-only` na IPC; `docker compose config` przed / po – **brak różnicy**.
3. `docker compose build chat` – warstwa z pakietami **z pamięci podręcznej** (`CACHED` przy `pip install`), potem
   `docker compose up -d --no-deps chat`. Odtworzony tylko `aip-chat`.
4. Kontrola: `/api/health` → `ready` ≤ 10 min; port tylko na adresie Tailscale; `401` bez logowania; testy bez sieci
   (polecenie z „Konwencji” w `etap-6.md`); `mem-anon.sh`; potem krok 4.

**Kryteria zatrzymania:** zmiana `requirements` albo **pobieranie pakietów w czasie `build`** → stop i pytanie do Grzegorza;
odtworzony albo zrestartowany inny kontener niż `aip-chat`; smartWARE dotknięte; różnica w `docker compose config`; czat nie
osiąga `ready` w 10 min; `oom_kill` > 0 albo `MemAvailable` < 3 GiB; test nie przechodzi; warunek kroku 4 niespełniony.

**Droga powrotu (gałąź nie ma migracji):** `docker tag aip-chat:k8 aip-chat:local` i `docker compose up -d --no-deps chat`
(bez `--build`). Trwały powrót: `git revert` scalenia na `main` i ponowne zbudowanie. Wolumen czatu zgodny w obie strony.

## Ustalenia z review (dla porządku)

- **Rok bieżący** (odp. 2): T1 z danych dobowych do ostatniej pełnej doby, uwaga „bez dzisiejszej doby”; 1 stycznia – jasny
  komunikat z propozycją „dziś”.
- **Okresy roku** (odp. 3, „ok” Grzegorza 11.12): „w ostatnim roku / przez ostatni rok / ostatnie 12 miesięcy” = ostatnie
  365 pełnych dób z danych dobowych, z uwagą o pokryciu; „cały rok” i „w skali roku” → dopytanie przyciskami; czat nie
  przelicza wyniku na rok. „Od 2025 roku”, „w I połowie 2026” – bez zmian (niejednoznaczne).
- **`year` z pełną datą** od modelu – bez zmian; sprawdzi nowy zbiór niewidziany.
- **`.gitignore`:** `.env.*` z wyjątkiem `.env.example` – zrobione 11.12 (`edff2c7`).
