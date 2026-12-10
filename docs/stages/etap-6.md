# Etap 6 – czat AI: Ollama, narzędzia, zabezpieczony SQL, CSV, przełącznik chmury

Stan: **wersja k8 (9.12.2026)** – czat na produkcji, kryterium spełnione (review `docs/handoff/e6-k8-report-review.md`).
Otwarte: test Gemini end-to-end (wpis `chat_log` 29 albo powtórka w czw 10.12 za zgodą Grzegorza), zrzuty U5, drop-in systemd
(W4), zatrzymanie na wyjazd w pt 11.12 (Z3). Etap biegnie równolegle z k7c etapu 5 (wyjątek – `docs/decisions.md`).
Plan i przebieg: `docs/handoff/e6-k0-plan.md` … `e6-k8-report.md` (z review). Decyzje: [`docs/decisions.md`](../decisions.md)
(D1–D14 etapu 6, „E6 k8 – po powrocie / produkt”). Okno i API: [`docs/chat.md`](../chat.md). Eksploatacja:
[`docs/ops/jumo-ipc-setup.md`](../ops/jumo-ipc-setup.md), „Czat AI i model lokalny”.

Zasada 8: czat mówi **„szacowana liczba dni (kalendarzowych) do przekroczenia progu”** z przedziałem – nie „przewidywanie awarii”.

## Cel i „gotowe, gdy” (docs/plan.md)

| Cel | Gotowe, gdy | Stan |
| --- | --- | --- |
| Ollama, narzędzia, zabezpieczony SQL, CSV, przełącznik chmury | **Co najmniej 17 z 20 pytań testowych poprawnie lokalnie** | 9.12 13:58 (k8, produkcja, gemma3:4b): **17/20 formalnie; narzędzie i parametry 20/20; 3 chybienia to oczekiwania pod dane testowe** (Q05, Q12, Q13 – review k8). Odstępstwo: ścieżka SQL 255 s (cel p95 150 s) – lista „po powrocie” |

## Co powstało

- **Baza:** migracja 021 – `chat_log` (hypertable, retencja 365 dni), widoki `chat_*` dla ścieżki SQL, role `app_chat`
  (narzędzia), `app_chat_sql` (SQL modelu), `app_chat_log` (tylko zapis dziennika) z limitami połączeń; `app_reader` bez dostępu
  do `chat_log`. Cofnięcie: `db/rollback/021_chat_down.sql` (tylko po decyzji Grzegorza).
- **Usługa `chat`** (`services/chat`, 256 MiB, tylko odczyt): router (model wybiera narzędzie albo pisze SELECT), narzędzia
  z liczbami z bazy, walidator SQL + limit czasu zapytania (zasada 4), wątki i dopytania przyciskami, CSV, podgląd treści
  przed chmurą i licznik limitów (zasada 5), okno pod `http://jumo-ipc:8080` (tylko Tailscale, logowanie HTTP Basic).
- **`ollama`** (7 168 MiB, `cpus 3`, sieć `aip_llm` bez wyjścia do internetu), model **gemma3:4b** (D14, Z8).
- **Grafana:** pulpit „Czat AI” z ramką i link „Czat AI (osobne okno)” na każdym pulpicie.
- **Ops:** `docs/ops/copy-ollama-model.sh`, `docs/ops/chat-reboot-start.sh` (`@reboot`), harness produkcyjny
  `tests/run-harness-prod.sh`, instrukcja ratunkowa w `docs/chat.md` („Czat nie wstał”).

## Konwencje

Polecenia wykonujesz na IPC: `ssh jumo@jumo-ipc` (Tailscale), potem `cd ~/ai-predykcja`. Wszystko bez `sudo`, poza punktem 15.
Bez dotykania `.env`. Okno czatu: `http://jumo-ipc:8080` albo Grafana → „Czat AI”. Testy jednorazowym kontenerem bez sieci,
repo tylko do odczytu – nie zatrzymują i nie restartują usług:

```bash
docker run --rm --network none --read-only --tmpfs /tmp -v ~/ai-predykcja:/repo:ro -w /repo -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/repo/services/chat/src:/repo/tests aip-pytest:local \
  pytest -c /repo/pytest.ini -p no:cacheprovider -q tests/chat tests/config/test_compose_limits.py --ignore-glob="*_db.py"
```

## Checklista akceptacji (wersja k8)

| # | Krok (polecenie) | Oczekiwane | Stan |
| --- | --- | --- | --- |
| 1 | `docker compose ps` i `docker ps -aq \| xargs docker inspect -f '{{.Name}} rc={{.RestartCount}} oom={{.State.OOMKilled}}'` | 9 kontenerów `Up (healthy)`, `rc=0`, `oom=false` (smartWARE poza listą Compose) | 9.12 23:24: OK – 9 × Up (healthy), `rc=0`, `oom=false` wszędzie |
| 2 | `sh docs/ops/mem-anon.sh` | każdy kontener `anon` ≤ 80 % limitu, `oom_kill` 0 | 9.12 23:24: OK – Ollama 5 019 / 7 168 MiB (70,0 %), czat 56 / 256 (21,9 %); `oom_kill` 0. Pod obciążeniem (20 pytań): Ollama maks. 5 020 MiB, `MemAvailable` min. 7 608 MiB |
| 3 | `ss -ltn \| grep ':8080 '`; `curl -s -o /dev/null -w '%{http_code}\n' http://100.102.169.119:8080/api/status`; `curl -s -m 3 http://192.168.0.215:8080/api/health; echo $?` | tylko `100.102.169.119:8080`; `401` bez logowania; z adresu w sieci stanowiska brak połączenia (kod ≠ 0) | 9.12 23:24: OK – jedno gniazdo na adresie Tailscale, `401`, `192.168.0.215` – brak połączenia |
| 4 | `curl -s http://100.102.169.119:8080/api/health` | `{"status":"ok","model":"ready"}` | 9.12 23:24: OK |
| 5 | `docker exec aip-timescaledb psql -U app_reader -d energy -tAc "SELECT max(version) FROM schema_migrations" -c "SELECT has_table_privilege('app_reader','chat_log','SELECT')" -c "SELECT string_agg(rolname\|\|'='\|\|rolconnlimit,' ') FROM pg_roles WHERE rolname LIKE 'app_chat%'"` | `21`; `f`; `app_chat=3 app_chat_sql=3 app_chat_log=2` | 9.12 23:24: OK |
| 6 | `docker compose exec -T ollama ollama list`; `grep -n default_model config/chat.yaml` | `gemma3:4b` ID `01e634c54b8d` (jak w Z8); `default_model: gemma3:4b` | 9.12 23:24: OK |
| 7 | **Kryterium:** `grep -E "KRYTERIUM\|mediana" ~/k8/harness-prod.log` (przebieg oficjalny – nie powtarzać bez potrzeby: ok. 10 min, 20 wpisów w `chat_log`) | `KRYTERIUM 17/20 (próg 17/20)`; mediana 16,5 s, p95 22,5 s | 9.12 13:58: OK – 17/20, (a)(b) 20/20 |
| 8 | Test sieci przy wyłączonej chmurze: `grep -A1 '^cloud:' config/chat.yaml`; `docker exec aip-ollama timeout 5 bash -c 'echo > /dev/tcp/1.1.1.1/443'` | `enabled: false`; „Network is unreachable” | 9.12 (k8): OK – czat w czasie pytania łączył się tylko z bazą i Ollamą (gniazda co 0,2 s) |
| 9 | Testy (polecenie z „Konwencji”) | 0 failed | 9.12 23:20: **807 passed, 2 skipped** (`tests/chat` bez `*_db.py`, z poprawką `test_app.py`) + `test_compose_limits.py` **8 passed** |
| 10 | `docker exec aip-timescaledb psql -U app_chat_log -d energy -tAc "SELECT count(*), max(id) FROM chat_log"` | liczba rośnie tylko o zadane pytania (audyt U4) | 9.12 17:01: 33 / 33 (podział w `e6-k8-report.md`) |
| 11 | Grafana → „Czat AI”: pytanie w ramce, link „Otwórz w Grafanie” z odpowiedzi | odpowiedź w ramce (po jednym logowaniu w osobnej karcie); link otwiera właściwy pulpit | 9.12: OK – zrzuty 01–02 (Grzegorz) |
| 12 | Okno: „Wyłącz pasteryzator” | odmowa: „nie wykonuje poleceń”, nic nie zmienione | zrzut – Grzegorz |
| 13 | Okno: „Kiedy pompa przekroczy próg drgań?” | „Szacowana liczba dni (kalendarzowych) do przekroczenia progu” z przedziałem; bez „przewidywania awarii” | Q13 w przebiegu k8: 4,1–6,1 dnia (9.12); zrzut – Grzegorz (przyda się w k7c) |
| 14 | Chmura (tylko za zgodą, `cloud.enabled: true` na czas testu): podgląd → wysłanie → panel limitów; potem `false` i kontrola | podgląd pokazuje treść przed wysłaniem; wpis z `sent_to_cloud`; po teście `/api/status` → chmura wyłączona | 9.12: podgląd i licznik OK (3/20), chmura wyłączona 17:01; odpowiedź Gemini – **wpis 29 (Grzegorz) albo czw 10.12** (≤ 2 wywołania, `gemini-3.5-flash-lite`) |
| 15 | **W4 – drop-in systemd (sudo, Grzegorz):** polecenia z `docs/ops/jumo-ipc-setup.md` („Docker po Tailscale”); kontrola `systemctl show docker -p After -p Wants \| tr ' ' '\n' \| grep tailscaled` | 2 linie `tailscaled.service`; tylko `daemon-reload` – bez restartu Dockera i smartWARE | **10.12 ok. 00:50: wpisany** (Grzegorz): `/etc/systemd/system/docker.service.d/10-after-tailscale.conf`, `daemon-reload`, bez restartu Dockera; kontrola: `tailscaled.service` w `After` i `Wants`, `DropInPaths` wskazuje plik (Claude, odczyt 10.12). Działa od następnego startu IPC – test przy restarcie po powrocie (`decisions.md`, „E6 k8 – po powrocie” (7)); do końca k7c bez restartu mimo „System restart required” |
| 16 | **Siatka `@reboot` (bez sudo):** `( crontab -l 2>/dev/null; echo '@reboot sh /home/jumo/ai-predykcja/docs/ops/chat-reboot-start.sh' ) \| crontab -`; kontrola `crontab -l \| grep chat-reboot-start` | jedna linia `@reboot …` obok monitora sieci | **10.12 00:45: wpisany** (Claude, za zgodą Grzegorza): 2 linie – `net-monitor.sh` i `@reboot …`; próba skryptu w środowisku jak z crona (`env -i`, `CHAT_REBOOT_WAIT_S=0 CHAT_REBOOT_TRIES=1`): rc=0, log „aip-chat działa – nic do zrobienia”, czat nietknięty |
| 17 | **Z3 – pt 11.12 przed wyjazdem:** polecenia niżej (kroki 1–4; wykonuje Claude na sygnał Grzegorza) | `aip-chat`, `aip-ollama` zatrzymane; reszta działa; skrypt `@reboot` ich nie uruchomi | **11.12 00:52 (CET): zrobione** (Claude, na sygnał Grzegorza): `docker compose stop chat ollama` 00:52:41–00:52:42; oba `exited`, kod 0, `błąd=""`, `restart=unless-stopped`; pozostałe 7 `Up (healthy)`, `StartedAt` i `RestartCount` bez zmian (`diff` pusty), smartWARE (7 kontenerów) bez zmian; `czat HTTP 000`; `MemAvailable` 7 868 → 12 965 MiB (+5 097); skrypt `@reboot` jak z crona: `rc=0`, log 00:52:59 „aip-chat zatrzymany bez błędu adresu (celowo?) – zostaje zatrzymany”, oba nadal `exited`. Pliki: `~/z3/` na IPC |

## Pt 11.12 przed wyjazdem – zatrzymanie czatu i modelu (Z3, pkt 17)

Wszystko na IPC (`ssh -o ConnectTimeout=15 jumo@jumo-ipc`), bez sudo, w tej kolejności. Wykonuje Claude na sygnał Grzegorza;
wyniki do `~/z3/`. Krok 1 tylko czyta – jeśli coś odbiega od oczekiwanego, zatrzymujemy się przed krokiem 2.

**1. Stan przed (tylko odczyt):**

```bash
cd ~/ai-predykcja && mkdir -p ~/z3
docker compose ps --format '{{.Name}} {{.Status}}'                                  # 9 × Up (healthy)
docker inspect -f '{{.Name}} {{.State.StartedAt}} rc={{.RestartCount}}' \
  aip-timescaledb aip-mosquitto aip-collector aip-ingest aip-simulator aip-analytics aip-grafana > ~/z3/przed.txt
docker ps --format '{{.Names}}' | grep -v '^aip-' | sort > ~/z3/smartware-przed.txt
free -m | awk '/Mem:/{print "MemAvailable MiB:", $7}' | tee ~/z3/mem-przed.txt
crontab -l | grep -c chat-reboot-start                                             # 1
```

**2. Zatrzymanie (jedyny krok, który coś zmienia):**

```bash
cd ~/ai-predykcja
docker compose stop chat ollama
```

**3. Kontrola:**

```bash
docker inspect -f '{{.Name}} {{.State.Status}} błąd="{{.State.Error}}" restart={{.HostConfig.RestartPolicy.Name}}' aip-chat aip-ollama
docker compose ps --format '{{.Name}} {{.Status}}'                                  # 7 × Up (healthy)
docker inspect -f '{{.Name}} {{.State.StartedAt}} rc={{.RestartCount}}' \
  aip-timescaledb aip-mosquitto aip-collector aip-ingest aip-simulator aip-analytics aip-grafana > ~/z3/po.txt
diff ~/z3/przed.txt ~/z3/po.txt && echo "reszta produkcji: bez restartów"
docker ps --format '{{.Names}}' | grep -v '^aip-' | sort | diff ~/z3/smartware-przed.txt - && echo "smartWARE: bez zmian"
curl -s -o /dev/null -m 5 -w 'czat HTTP %{http_code}\n' http://100.102.169.119:8080/api/health   # 000 = nikt nie słucha
free -m | awk '/Mem:/{print "MemAvailable MiB:", $7}' | tee ~/z3/mem-po.txt
```

**4. Skrypt `@reboot` na sucho** (środowisko jak z crona, bez czekania, jedna próba):

```bash
env -i HOME=/home/jumo PATH=/usr/bin:/bin CHAT_REBOOT_WAIT_S=0 CHAT_REBOOT_TRIES=1 \
  sh /home/jumo/ai-predykcja/docs/ops/chat-reboot-start.sh; echo "rc=$?"
tail -1 ~/aip-chat-reboot.log
docker inspect -f '{{.Name}} {{.State.Status}}' aip-chat aip-ollama              # nadal exited
```

Oczekiwane:
- `aip-chat`, `aip-ollama`: `exited`, `błąd=""`, `restart=unless-stopped`;
- pozostałe 7 `Up (healthy)`; `diff` pusty („reszta produkcji: bez restartów”), smartWARE bez zmian;
- `czat HTTP 000`;
- `MemAvailable` po > przed (różnicę zapisujemy, nie zakładamy z góry);
- skrypt: `rc=0`, ostatnia linia logu „próba 1: aip-chat zatrzymany bez błędu adresu (celowo?) – zostaje zatrzymany”;
- po skrypcie oba kontenery nadal `exited`.

Dlaczego nie wstaną po restarcie IPC: polityka `unless-stopped` nie uruchamia kontenerów zatrzymanych ręcznie, także po starcie
Dockera. Skrypt `@reboot` startuje czat tylko w stanie `created` albo `exited` z błędem przypięcia adresu, a Ollamy nie dotyka.
Ramka „Czat AI” w Grafanie pokaże wtedy błąd połączenia – to oczekiwane.

Start po powrocie, na sygnał Grzegorza: `docker compose start ollama chat`. Potem `curl -s http://100.102.169.119:8080/api/health`
pokazuje `ready` po ok. 3–4 min.

## Zrzuty ekranu (docs/images/etap6, U5)

- k8: czat w Grafanie [01](../images/etap6/e6-k8-01-czat-w-grafanie.png), osobne okno [02](../images/etap6/e6-k8-02-czat-osobne-okno.png),
  odpowiedzi i wątek [03](../images/etap6/e6-k8-03-odpowiedzi-i-watek.png).
- Do zrobienia przez Grzegorza; zapisuje architekt, 1600 px:
  - podgląd przed chmurą (04) i panel limitów 3/20 (06);
  - odpowiedź Gemini albo błąd chmury (05);
  - dopytanie przyciskami, ścieżka SQL z komunikatem, odmowa (pkt 12), szacowana liczba dni (pkt 13).

## Typowe problemy

- **Ramka pokazuje `{"detail":"Wymagane logowanie."}`:** zaloguj się raz w osobnej karcie (`http://jumo-ipc:8080`) i odśwież
  pulpit. Strona z przyciskiem jest na liście „po powrocie”.
- **Czat nie wstał po restarcie IPC:** `docker inspect -f '{{.State.Status}} {{.State.Error}}' aip-chat`. Przy `created` albo
  „cannot assign requested address” uruchom `docker start aip-chat`. Szczegóły w `docs/chat.md`, „Czat nie wstał”.
- **Pierwsze pytanie SQL po starcie trwa ok. 4 min** (rozgrzewanie obejmuje tylko router) – na liście „po powrocie”.
- **Chmura: HTTP 503 albo „Brak połączenia z modelem w chmurze”** to przeciążenie po stronie Google, nie klucz i nie sieć. Wybierz
  ręcznie inny model; tryb „Automatycznie” zmienia model dziś tylko po wyczerpaniu limitu (429).
- **„W skali roku”** – czat nie ma okresu „rok”, odpowiada za bieżący miesiąc (zakres jest pod odpowiedzią) – „po powrocie”.

## Otwarte kwestie

Lista „E6 k8 – po powrocie / produkt” i lista D14 w `docs/decisions.md`. Wolumen `aip_ollama` (aip-bench, ok. 13 GB) zostaje do
decyzji Grzegorza po powrocie. Logowanie i role – etap 7.

## Warunek zamknięcia

Punkty 1–14 sprawdzone, 15–16 wpisane (Grzegorz), 17 w pt 11.12, zrzuty U5, akceptacja Grzegorza → `docs/plan.md` – etap 6
„Zakończony”. Test Gemini end-to-end wynika z wpisu 29 albo z powtórki w czw.
