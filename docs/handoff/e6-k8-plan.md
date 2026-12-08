# E6-k8 – plan: wdrożenie czatu na produkcję

Data: 8.12.2026. Podstawa: `e6-k0-plan.md` (k8, U3, droga powrotu), `e6-plan-do-wyjazdu-v2.md` (Z2), kalendarz v3 (k8 w śr 9.12
po raporcie Z8 i wyborze modelu D14), `e6-k5b-k6-review.md`, odpowiedzi architekta do `a12d97a`. Bez `sudo` po mojej stronie,
`.env` nieczytany, smartWARE nietknięte, do PLC nic nie piszemy. **k8 = wyłącznie dodawanie:** migracja 021, usługi `ollama`
i `chat`, Grafana z pulpitem „Czat AI”. Bez zmian w `analytics`, `simulator`, configu oceny pompy i `devices.yaml` (k7c).

## 1. Pomiar `LLAMA_ARG_CACHE_RAM` (aip-bench, 8.12) – wynik

gemma3:4b, `num_ctx` 8192, `OLLAMA_NUM_PARALLEL=1`, kontener 7 GiB (`mem_limit` = `memswap_limit`), `tests/k5b-measure.sh`
(Q01, Q18, Q08, Q18a × 3 rundy, baza `aip-test`). Logi na IPC: `~/k8cr/`.

| `LLAMA_ARG_CACHE_RAM` | Dochodzi do llama-server | SQL mediana / maks. | Router na ciepło | Usunięcia z pamięci promptów | Szczyt `anon + file_mapped` | Min. `MemAvailable` |
| --- | --- | --- | --- | --- | --- | --- |
| 8192 (domyślne, k5b) | – | 123 / 127 s | 10–15 s | 0 | 5 718 MiB | 6 479 MiB |
| **1536** | tak (`size limit: 1536 MiB`) | 121 / **321 s** | 10–15 s, **raz 80 s** | **2** | 5 486 MiB | 6 618 MiB |
| **2048** | tak (`size limit: 2048 MiB`) | 123 / 127 s | 10–15 s | 0 | 5 718 MiB | 6 402 MiB |

* **1536 MiB nie wystarcza.** Pamięć trzyma jeden prompt naraz (limit 8192 tokenów), ale przy zapisie nowego wpisu musi
  zmieścić stary i nowy. Wpis rośnie z punktami kontrolnymi SWA (po 116 MiB) do 810–870 MiB; dwa takie wpisy > 1536 MiB, więc
  llama-server usuwa akurat wpis, który chciał odtworzyć („removing oldest entry”). Skutek: prompt SQL liczony od 1 734 tokenów
  (302 s zamiast ok. 100 s) i jedno pytanie routera 80 s na ciepło; w rundzie 3 router nie wybrał dla Q18 ścieżki SQL
  (przy 8192 i 2048 – zawsze SQL).
* **Propozycja: 2048 MiB.** Wyniki jak przy domyślnym 8192, bez usunięć; największy wpis 982 MiB. Limit chroni przed wzrostem
  pamięci promptów w długiej pracy (do 32 punktów kontrolnych × 116 MiB na wpis): górna granica = część stała ok. 4 736 MiB
  (5 718 − 982) + 2 048 = ok. 6 784 MiB < 7 168 MiB, czyli bez OOM nawet przy pełnej pamięci promptów.
* **`mem_limit` = `memswap_limit` = 7 168 MiB potwierdzony:** szczyt 5 718 MiB × 1,25 = 7 148 → 7 168 (D12). Pierwsze dwa
  pytania po starcie Ollamy (80 s) – zimny prefiks; w produkcji pokrywa je rozgrzewanie czatu.
* Poprawka testu pliku `aip-bench` (`BENCH_NUM_PARALLEL`, `BENCH_CACHE_RAM`) – `2177db2`, `b38a8a9`; `tests/test_bench_files.py`
  38 passed. **Z8 dziś w nocy z `BENCH_CACHE_RAM=2048`** (ustawienie z k8).

## 2. Warunki przed k8 (śr rano)

| # | Warunek | Kto |
| --- | --- | --- |
| W1 | Raport Z8 i wybór modelu (D14); `config/chat.yaml` `llm.default_model` = wybrany (zostaje na liście `llm.models` z digestem) | architekt, Grzegorz |
| W2 | W produkcyjnym `.env`: `APP_CHAT_PASSWORD`, `APP_CHAT_SQL_PASSWORD`, `APP_CHAT_LOG_PASSWORD`, `CHAT_BASIC_USER`, `CHAT_BASIC_PASSWORD`; `GEMINI_API_KEY` (wymieniony) | Grzegorz |
| W3 | „ok” do tego planu i uzgodnione okno na restart Grafany | architekt, Grzegorz |
| W4 | Drop-in systemd (pkt 5) wpisany – może być po k8, działa od następnego startu IPC | Grzegorz (sudo) |

## 3. Zmiany w repo (dwa commity – Grafana osobno)

Produkcja stoi na `8a38304`. `git diff 8a38304..HEAD` poza czatem, testami i dokumentacją: `db/migrate.py`, `021_chat.sql`,
`config/chat.yaml`, pliki `aip-bench`/`aip-test`, `grafana/generate.py`, `grafana/dashboards-chat/`, `.env.example`. **Żadnej
zmiany w `grafana/dashboards/`, `config/devices.yaml`, usługach danych** – `git pull` nie zmienia pracy działających kontenerów
(produkcyjna Grafana czyta tylko `grafana/dashboards/`).

**Commit A (usługi):** `docker-compose.yml`:
* `migrate`: `APP_CHAT_PASSWORD`, `APP_CHAT_SQL_PASSWORD`, `APP_CHAT_LOG_PASSWORD` z `:?` (review k2).
* `ollama`: obraz jak w `aip-bench` (`0.40.21@sha256:8079…`), `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`,
  `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_KEEP_ALIVE=-1` (model zostaje w pamięci – rozgrzewanie czatu), `LLAMA_ARG_CACHE_RAM=2048` (pkt 1),
  **`mem_limit` = `memswap_limit` = 7168m** dla gemma3:4b (D12: 5 718 × 1,25 = 7 148 → 7 168; inny model – D12 z pomiaru Z8),
  `cpus: 3` (wariant W2 z komentarza `llm.num_thread: 3`; w Z8 i pomiarach `aip-bench` kontener ma `cpus: 4`, model liczy 3 wątkami), `cpu_shares: 128` (usługi danych mają pierwszeństwo), bez portów, tylko sieć `aip_llm` (`internal: true`
  – bez wyjścia do internetu i bez drogi do PLC), wolumen `aip_ollama_prod`.
* `chat`: obraz `aip-chat:local` z `services/chat`, sieci `aip_backend` (baza; wyjście do internetu tylko dla Gemini – chmura
  domyślnie wyłączona, brak ruchu sprawdza test sieci) i `aip_llm` (Ollama pod `http://ollama:11434`, `llm.ollama_url`), port **`100.102.169.119:8080:8080`** (tylko
  Tailscale – decyzja 8.12), wolumen `aip_chat_state` na `/var/lib/chat` (licznik limitów chmury, pliki CSV), `read_only`,
  `cap_drop: ALL`, `no-new-privileges`, `mem_limit` = `memswap_limit` = 256m (k6: 53–54 MiB), `restart: unless-stopped`.
* `tests/config/test_compose_limits.py`: budżet stałych usług 2 816 → **10 240 MiB** (+7 168 Ollama, +256 czat) – do zgody.
  Z JUMO smartWARE (0,4–1 GB) ok. 11,2 GB z 15,7 GB; kryterium P9 (`MemAvailable` ≥ 3 GiB) mierzone w pkt 4.6.
* `ops/copy-ollama-model.sh` – kopia wybranego modelu (manifest + bloby z manifestu) z wolumenu `aip_ollama` (aip-bench, ten
  sam model co w Z8) do `aip_ollama_prod`, obrazem `aip-pytest:local`, bez internetu; kontrola: `ollama list` – to samo ID.
* `db/rollback/021_chat_down.sql` – cofnięcie 021 (widoki `chat_*`, `chat_log`, role czatu); tylko przygotowany, nie uruchamiany.
* `docs/chat.md` – instrukcja ratunkowa (pkt 5), `docs/ops/jumo-ipc-setup.md` – drop-in, `docs/stages/etap-6.md` (checklista).

**Commit B (Grafana, dopiero w oknie z pkt 4.5):** `CHAT_IN_PRODUCTION = True`, `python grafana/generate.py` (czat w
`grafana/dashboards/`), usunięcie `grafana/dashboards-chat/`, `grafana-chat` w `docker-compose.test.yml` na `grafana/dashboards/`,
`GF_PANELS_DISABLE_SANITIZE_HTML=true` w `grafana`. Osobny commit, bo Grafana sama wczytuje pulpity po `git pull` – linki
„Czat AI” nie mogą pojawić się przed startem czatu.

## 4. Kolejność na produkcji (każdy punkt z kontrolą; różnica → stop, raport)

1. **Stan „przed”:** `docker compose config` do pliku, `docker ps -a` z `StartedAt` i `RestartCount` wszystkich kontenerów
   (także smartWARE), `free -m`, `df -h`, `git status` (nieśledzone `.env.bak-*`, `.env.save` zostają).
2. **`git pull --ff-only`** (commit A); `docker compose config` po – różnica tylko: `ollama`, `chat`, zmienne `migrate`, sieć
   `aip_llm`, wolumeny `aip_ollama_prod`, `aip_chat_state`.
3. **Migracja 021:** `docker compose up -d --build --no-deps migrate`. **Kryterium zatrzymania: awaria bazy przy migracji**
   (restart `timescaledb`, segfault w logu – K7aR-U1). Kontrola: `schema_migrations` = 21, role czatu z LOGIN, `app_reader`
   bez SELECT na `chat_log`, 20 wierszy real/s, `StartedAt` bazy bez zmian.
4. **Ollama:** `sh ops/copy-ollama-model.sh <model>`, `docker compose up -d --no-deps ollama`; kontrola U3 (`RestartCount`
   i `StartedAt` reszty bez zmian), `ollama list` = ID z Z8, w logu `size limit: 2048 MiB`.
5. **Czat:** `docker compose up -d --build --no-deps chat`; kontrola U3, `/api/health` → `ready` po rozgrzewaniu (≤ 10 min),
   port tylko na `100.102.169.119:8080` (`ss -ltn`), okno z laptopa przez Tailscale, 401 bez logowania.
6. **Grafana (okno uzgodnione z Grzegorzem):** commit B, `git pull --ff-only`, `docker compose up -d --no-deps grafana`
   (restart tylko `grafana`); kontrola: zdrowa, pulpity z repo, alerty bez zmian, `RestartCount` reszty bez zmian, ramka czatu
   pod `http://jumo-ipc:3000` (zrzut – Grzegorz).
7. **Pomiar RAM i CPU pod obciążeniem** (przy 20 pytaniach): `mem-anon.sh`; Ollama `anon + file_mapped` ≤ 80 % limitu,
   `oom_kill` = 0, `pgmajfault` ≈ 0, `MemAvailable` ≥ 3 GiB (P9), `pg_stat_activity` wobec sumy `CONNECTION LIMIT`.
8. Testy: `test_compose_limits.py`, test sieci (zero ruchu do internetu przy wyłączonej chmurze), `chat_harness.py`
   na produkcji (odczyt, nowa rozmowa na pytanie) – 20 pytań i 17/20 po południu (v3).

## 5. Tailscale przed Dockerem (odpowiedź architekta do `a12d97a`)

**Sprawdzone 8.12 (Docker 25.0.4 na IPC, bez sudo):** kontener z `--restart unless-stopped` i portem na adresie, którego nie ma,
kończy się błędem `bind: cannot assign requested address`, zostaje w stanie `created`, **0 restartów po 77 s** – restart
policy nie ponawia startu po nieudanym przypięciu portu (dotyczy nieudanego startu; zachowania przy starcie demona nie da się
sprawdzić bez restartu Dockera – zakładam to samo). Bez zabezpieczenia czat nie wstanie po restarcie IPC, jeśli Docker zdąży
przed Tailscale.

* **Drop-in (wpisuje Grzegorz, sudo):** `/etc/systemd/system/docker.service.d/10-after-tailscale.conf` z `[Unit]`
  `After=tailscaled.service` i `Wants=tailscaled.service`, potem tylko `sudo systemctl daemon-reload` – bez restartu Dockera
  i smartWARE; działa od następnego startu komputera. Dziś `docker.service`: `After=network-online.target containerd.service`.
* **Ograniczenie:** `tailscaled` ma `Type=notify` – nie wiem, czy zgłasza gotowość dopiero po przypisaniu adresu
  `100.102.169.119`. Nie zgaduję (zasada 7): sprawdzimy przy najbliższym restarcie IPC (`docker ps` – czat `Up`).
* **Propozycja – siatka bez sudo (do decyzji):** wpis w crontabie użytkownika `jumo`:
  `@reboot sleep 120 && cd ~/ai-predykcja && docker compose up -d --no-deps chat` (kontener `created` startuje; działający –
  bez zmian). Alternatywa `net.ipv4.ip_nonlocal_bind=1` (sudo, ustawienie całego systemu) – nie proponuję.
* **Instrukcja ratunkowa** w `docs/chat.md`: czat nie odpowiada po restarcie IPC → `docker ps -a` (stan `created`/`Exited`
  128) → `cd ~/ai-predykcja && docker compose up -d --no-deps chat`.

## 6. Droga powrotu i kryteria zatrzymania

Zatrzymanie: awaria bazy przy migracji; jakakolwiek różnica U3 (inne kontenery odtworzone, smartWARE dotknięte); OOM Ollamy;
`MemAvailable` < 3 GiB; czat nie wstaje. Powrót: `docker compose stop chat ollama`; 021 – `db/rollback/021_chat_down.sql`
tylko po decyzji Grzegorza (021 tylko dodaje obiekty, może zostać); Grafana – `git revert` commitu B i restart `grafana`.

## 7. Dziś wieczorem (kalendarz v3, poza k8)

* **Ok. 19:00 – zamrożenie promptu i reguł:** commit z hashem w krótkiej notatce `docs/handoff/e6-prompt-freeze.md` (pliki:
  `services/chat/src/chat/{prompt,catalog,intents,period_words,aliases,router,sqlpath}.py`, `config/chat.yaml` – sekcje
  modelu, przykładów i podpowiedzi). Od tej chwili bez zmian w tych plikach do końca Z8. `tests/chat_holdout.yaml` dodaje architekt.
* **Z8 (nie wcześniej niż 20:00, po dodaniu zbioru niewidzianego):** na IPC przez `nohup`, kolejno gemma3:4b, qwen2.5:3b,
  llama3.2:3b: `BENCH_CACHE_RAM=2048 sh tests/run-harness-model.sh <model> questions,reserve,variants,holdout`. Z6 trwał
  20–22 min na model; z SQL i zbiorem niewidzianym szacuję 40–60 min na model, koniec przed 24:00. Raport rano.

## 8. Pytania do architekta

0. `LLAMA_ARG_CACHE_RAM` = 2048 MiB zamiast 1536 (pkt 1) – zgoda?
1. Budżet RAM w `test_compose_limits.py` 10 240 MiB – zgoda?
2. Modele do `aip_ollama_prod` kopiowane z `aip_ollama` (bez internetu, ten sam digest co Z8) zamiast pobierania – zgoda?
   Katalog modeli tylko do odczytu (D7) – po powrocie (nie sprawdzone).
3. Crontab `@reboot` jako siatka obok drop-inu – tak/nie?
4. Test Gemini po południu wymaga `cloud.enabled: true` i restartu `chat`; po teście z powrotem `false` – tak?
