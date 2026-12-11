# E6 – plan po powrocie (do review architekta)

Data: 11.12.2026 (noc). Autor: Claude Code. **Tylko plan – nic z niego nie wykonuję bez review architekta i „ok” Grzegorza.**
Podstawa: `decisions.md` („E6 k8 – po powrocie / produkt”, lista D14), `e6-noc-10-12-review.md`, `docs/stages/etap-6.md`.

Stan wyjściowy (11.12): produkcja na `be9aaf2` (k8); `aip-chat` i `aip-ollama` zatrzymane (Z3), reszta działa. Gałąź
`e6-po-powrocie` (10 commitów, `8ea2d24`) zmienia tylko kod usługi `chat` i testy – bez migracji, bez zmian w
`docker-compose.yml`, `config/` i Grafanie. Zmienia stały prefiks promptu (3 linie okresu „rok”).

## Kolejność

| # | Krok | Kto | Warunek startu |
| --- | --- | --- | --- |
| 1 | **k7c etapu 5** – osobny czat etapu 5 (Alarm krytyczny na żywo, liczby kryterium, wymiana łożyska, Word). Do końca k7c: bez restartu IPC, `analytics` i `simulator`, bez zmian modelu i configu pompy | Grzegorz + czat etapu 5 | powrót |
| 2 | **Start czatu w wersji k8:** `docker compose start ollama chat`; `/api/health` → `ready` (3–4 min); zrzuty 07–10 z `etap-6.md` (zrzut 10 – liczba dni do progu – **przed** wymianą łożyska, czyli może wejść w k7c) | Claude na sygnał; zrzuty Grzegorz | sygnał Grzegorza; nie koliduje z k7c (czat tylko czyta) |
| 3 | **Wdrożenie gałęzi `e6-po-powrocie`** (niżej) | Claude | k7c zamknięte, review tego planu, „ok” |
| 4 | **Pomiar na prawdziwym modelu** (produkcja, tylko odczyt): pierwsze pytanie SQL po starcie (było 255 s; cel p95 150 s – rozgrzewanie promptu SQL), strona logowania w ramce Grafany (zrzut), Q18 ×3 (reguła w kodzie → 3/3 ścieżką SQL), „w tym roku” ×1 | Claude; zrzut Grzegorz | krok 3 OK |
| 5 | **Nowy zbiór niewidziany + powtórka 20 pytań:** architekt pisze nowy holdout (stary zużyty; gałąź zmienia prompt i reguły routera). Przebieg: holdout i warianty na `aip-bench` nocą, 20 pytań harnessem na produkcji (`tests/run-harness-prod.sh`, ok. 10 min, 20 wierszy `chat_log`). Oczekiwane ≥ 17/20; harness liczy teraz oczekiwania (d) z danych (Q05, Q12, Q13) | architekt (pytania), Claude (przebieg) | krok 4 OK |
| 6 | **Powtórka testu Gemini** – tylko za nową zgodą Grzegorza: `cloud.enabled: true` na czas testu, najwyżej 2 wywołania, `gemini-3.5-flash-lite` ręcznie; zrzuty 04–06; przy okazji pomiar limitu 30 s dla modelu z myśleniem; potem `false`, restart `chat`, kontrola skrótu configu | Grzegorz + Claude | krok 3 OK (nowe przejścia 5xx / zerwane połączenie są w gałęzi) |
| 7 | **Restart IPC** jako test drop-inu `10-after-tailscale.conf` i `@reboot` („System restart required” od 10.12). Czat i Ollama muszą **działać** przed restartem. Oczekiwane po starcie: 9 usług `Up (healthy)`, czat na `100.102.169.119:8080`, `ActiveEnterTimestamp` Dockera późniejszy niż `tailscaled`, w `~/aip-chat-reboot.log` „działa – nic do zrobienia”, smartWARE działa, luka w danych ≤ czas restartu | Grzegorz (`sudo reboot`), Claude (kontrola) | po k7c; okno uzgodnione z Grzegorzem |
| 8 | **Decyzja: wolumen `aip_ollama`** (aip-bench, ok. 13 GB, modele z pomiarów). Propozycja: usunąć po kroku 5 (holdout potrzebuje `aip-bench`), zostawiając `gemma3:4b` w `aip_ollama_prod`; polecenie i kontrolę podam do akceptacji | Grzegorz | krok 5 zamknięty |
| 9 | Zamknięcie etapu 6: checklista (pkt 12–14, zrzuty), `docs/plan.md` → „Zakończony”, scalenie gałęzi do `main` | Grzegorz, Claude | kroki 2–6 |

## Krok 3 – wdrożenie gałęzi (szczegóły)

1. **Przed:** testy gałęzi bez bazy i z bazą na `aip-test` (stan z nocy 11.12 w raporcie); `StartedAt` / `RestartCount`
   wszystkich kontenerów i lista smartWARE do pliku; `MemAvailable`; `docker tag aip-chat:local aip-chat:k8` (obraz do powrotu).
2. Scalenie `e6-po-powrocie` → `main` (fast-forward albo merge – decyzja architekta), `git pull --ff-only` na IPC;
   `docker compose config` przed / po – **oczekiwana różnica: brak**.
3. `docker compose up -d --build --no-deps chat`. Odtworzony tylko `aip-chat`; Ollama, baza i reszta nietknięte.
4. Kontrola: `/api/health` → `ready` ≤ 10 min; port tylko na adresie Tailscale; `401` bez logowania; testy bez sieci
   (polecenie z „Konwencji” w `etap-6.md`); `mem-anon.sh`; jedno pytanie narzędziowe z okna.

**Kryteria zatrzymania:** odtworzony albo zrestartowany inny kontener niż `aip-chat`; smartWARE dotknięte; różnica w
`docker compose config`; czat nie osiąga `ready` w 10 min; `oom_kill` > 0 albo `MemAvailable` < 3 GiB; test nie przechodzi;
pytanie narzędziowe > 45 s albo błędna liczba względem pulpitu.

**Droga powrotu (bez bazy – gałąź nie ma migracji):** `docker tag aip-chat:k8 aip-chat:local` i
`docker compose up -d --no-deps chat` (bez `--build`); repo na IPC zostaje – kod w obrazie decyduje. Trwały powrót:
`git revert` scalenia na `main` i ponowne zbudowanie. Wolumen czatu (CSV, licznik limitów) zgodny w obie strony.

## Ryzyka i pytania do architekta

1. **Prompt się zmienia** (okres „rok”): wynik 17/20 z 9.12 dotyczy promptu `03c80b2`. Czy powtórka 20 pytań (krok 5) ma być
   warunkiem pozostawienia gałęzi na produkcji, czy wystarczy pomiar z kroku 4 i powtórka przy nowym holdoucie?
2. **Rok bieżący w T1** liczę z danych dobowych do ostatniej pełnej doby (bez dzisiejszej), z uwagą na karcie – zamiast łączyć
   dane dobowe z minutowymi. Zgoda, czy „w tym roku” ma obejmować dzisiejszą dobę?
3. **„W ostatnim roku”, „w skali roku”, „cały rok”** zostają niejednoznaczne (kod nie rozstrzyga). Czy przyjąć „ostatni rok” =
   ostatnie 365 dni (jak C7 dla miesiąca)?
4. Reguła Q18 dotyczy **jednego** nazwanego urządzenia. Ranking dni dla wszystkich maszyn zostaje przy wyborze modelu – rozszerzyć?
5. Kolejność kroków 2 i 3: czy start czatu w wersji k8 przed końcem k7c jest potrzebny (zrzut 10), czy czekamy z czatem do kroku 3?
6. Na IPC w `~/ai-predykcja` leżą nieśledzone `.env.bak-20261207` i `.env.save` (znane od k8). Nie dotykam; proponuję, żeby
   Grzegorz je usunął albo dopisał wzorzec do `.gitignore` przy okazji kroku 3.
