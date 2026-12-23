# Etap 6 – czat AI: Ollama, narzędzia, zabezpieczony SQL, CSV, przełącznik chmury

Stan: **Zakończony 23.12.2026** (decyzja Grzegorza 23.12; produkcja i `main` = `e18b1e4` – revert scalenia `926a9a1` 23.12,
poprawki zostają na gałęzi `e6-poprawki-1`; raport zamknięcia `docs/handoff/e5-k7c-report.md`). Rzeczy niewykonane – „Warunek
zamknięcia”. Wersja **`e18b1e4` (11.12.2026)** – gałąź `e6-po-powrocie` wdrożona na k8, harness na produkcji **20/20** (k8 9.12: 17/20;
review `docs/handoff/e6-wdrozenie-11-12-review.md`, raport `e6-wdrozenie-11-12-report.md`). Prompt zamrożony. Zbiór
niewidziany v2 (`tests/chat_holdout2.yaml`, produkcja, noc 20/21.12): **22/28 = 78,6 % – poniżej progu 80 %, przyjęte jako
udokumentowane odstępstwo** (review `e6-noc-21-12-review.md`, decyzja 1) – niżej „Odstępstwa”.
Punkty 1–11 i 15–17 sprawdzone (15–17: W4, `@reboot`, zatrzymanie na wyjazd – zrobione 10–11.12). **Otwarte, wszystko wymaga
działającego czatu albo zgody Grzegorza:** zrzuty U5 (pkt 12, 13 i lista niżej) oraz odpowiedź Gemini end-to-end (pkt 14 – zrobione 11.12).
`aip-chat` i `aip-ollama` zatrzymane 11.12 00:52 (Z3), **uruchomione ponownie 11.12 09:17** do testu Gemini (zgoda
Grzegorza), wdrożenie i pomiar 11.12; **działają od 11.12** (zatrzymanie na wyjazd się nie odbyło – noc 11/12.12 pominięta,
`docs/handoff/e6-stan-15-12-review.md`). IPC wyłączony 16.12 17:18, włączony 20.12 23:16 – wszystko wstało samo (test restartu,
raport `e6-noc-21-12-report.md`); kontrola bez modelu z 11.12 – niżej. Poprawki po wdrożeniu:
gałąź `e6-po-powrocie` – **wdrożona 11.12** (`e18b1e4`). Etap biegnie równolegle z k7c etapu 5 (wyjątek – `docs/decisions.md`).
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
| 3 | `ss -ltn \| grep ':8080 '`; `curl -s -o /dev/null -w '%{http_code}\n' http://100.102.169.119:8080/api/status`; `curl -s -m 3 http://192.168.0.213:8080/api/health; echo $?` | tylko `100.102.169.119:8080`; `401` bez logowania; z adresu w sieci stanowiska brak połączenia (kod ≠ 0) | 9.12 23:24: OK – jedno gniazdo na adresie Tailscale, `401`, `192.168.0.215` – brak połączenia |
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
| 14 | Chmura (tylko za zgodą, `cloud.enabled: true` na czas testu): podgląd → wysłanie → panel limitów; potem `false` i kontrola | podgląd pokazuje treść przed wysłaniem; wpis z `sent_to_cloud`; po teście `/api/status` → chmura wyłączona | 9.12: podgląd i licznik OK (3/20), chmura wyłączona 17:01; **11.12 (krok 6, zgoda Grzegorza): odpowiedź Gemini end-to-end OK** – 2 wywołania `gemini-3.5-flash-lite` (ręcznie): T9 „Czy dziś były przerwy w danych?” 4 s – pełna karta z nazwą modelu ([05](../images/etap6/e6-k8-05-odpowiedz-gemini.png)); „Ile energii zużyły wczoraj wszystkie maszyny…” 1,9 s – dopytanie o urządzenie mimo „wszystkie” (poprawka na gałęzi `e6-po-powrocie`); panel limitów 2/500 ([06](../images/etap6/e6-k8-06-limity-chmury.png)). Potem `enabled: false`, odtworzony `aip-chat` (`--force-recreate` – sam `up -d` nie widzi zmiany zamontowanego pliku), skrót `config/chat.yaml` = przed testem, `git status` czysty, inne kontenery bez restartu. Brak zrzutu 04 (podgląd) |
| 15 | **W4 – drop-in systemd (sudo, Grzegorz):** polecenia z `docs/ops/jumo-ipc-setup.md` („Docker po Tailscale”); kontrola `systemctl show docker -p After -p Wants \| tr ' ' '\n' \| grep tailscaled` | 2 linie `tailscaled.service`; tylko `daemon-reload` – bez restartu Dockera i smartWARE | **10.12 ok. 00:50: wpisany** (Grzegorz): `/etc/systemd/system/docker.service.d/10-after-tailscale.conf`, `daemon-reload`, bez restartu Dockera; kontrola: `tailscaled.service` w `After` i `Wants`, `DropInPaths` wskazuje plik (Claude, odczyt 10.12). Działa od następnego startu IPC – test przy restarcie po powrocie (`decisions.md`, „E6 k8 – po powrocie” (7)); do końca k7c bez restartu mimo „System restart required” |
| 16 | **Siatka `@reboot` (bez sudo):** `( crontab -l 2>/dev/null; echo '@reboot sh /home/jumo/ai-predykcja/docs/ops/chat-reboot-start.sh' ) \| crontab -`; kontrola `crontab -l \| grep chat-reboot-start` | jedna linia `@reboot …` obok monitora sieci | **10.12 00:45: wpisany** (Claude, za zgodą Grzegorza): 2 linie – `net-monitor.sh` i `@reboot …`; próba skryptu w środowisku jak z crona (`env -i`, `CHAT_REBOOT_WAIT_S=0 CHAT_REBOOT_TRIES=1`): rc=0, log „aip-chat działa – nic do zrobienia”, czat nietknięty |
| 17 | **Z3 – pt 11.12 przed wyjazdem:** polecenia niżej (kroki 1–4; wykonuje Claude na sygnał Grzegorza) | `aip-chat`, `aip-ollama` zatrzymane; reszta działa; skrypt `@reboot` ich nie uruchomi | **11.12 00:52 (CET): zrobione** (Claude, na sygnał Grzegorza): `docker compose stop chat ollama` 00:52:41–00:52:42; oba `exited`, kod 0, `błąd=""`, `restart=unless-stopped`; pozostałe 7 `Up (healthy)`, `StartedAt` i `RestartCount` bez zmian (`diff` pusty), smartWARE (7 kontenerów) bez zmian; `czat HTTP 000`; `MemAvailable` 7 868 → 12 965 MiB (+5 097); skrypt `@reboot` jak z crona: `rc=0`, log 00:52:59 „aip-chat zatrzymany bez błędu adresu (celowo?) – zostaje zatrzymany”, oba nadal `exited`. Pliki: `~/z3/` na IPC |

### Kontrola 11.12 01:24 bez modelu (czat i Ollama zatrzymane; tylko odczyt)

| Pkt | Co sprawdzone | Wynik |
| --- | --- | --- |
| 1 | `docker ps -a`, `RestartCount`, `OOMKilled` | 7 usług `Up (healthy)`; `aip-chat`, `aip-ollama` `Exited (0)` (Z3); wszędzie `rc=0`, `oom=false` |
| 3 | `ss -ltn \| grep -c ':8080 '` | `0` – port czatu zamknięty, jak ma być przy zatrzymanym czacie |
| 5 | migracje i role (`app_reader`) | `21`; `f`; `app_chat=3 app_chat_log=2 app_chat_sql=3` |
| 6, 8 | `config/chat.yaml` na IPC | `default_model: gemma3:4b`; `cloud.enabled: false` |
| 9 | testy bez sieci (polecenie z „Konwencji”, repo produkcji `be9aaf2`) | **815 passed, 2 skipped** (807 `tests/chat` + 8 `test_compose_limits.py`), 65,6 s |
| 15 | `systemctl show docker -p After -p Wants` | 2 linie `tailscaled.service` |
| 16 | `crontab -l \| grep -c chat-reboot-start` | `1` |
| – | `MemAvailable` | 12 983 MiB |

Nie do sprawdzenia bez modelu (zostają z datą 9.12): pkt 2 (pamięć Ollamy), 4 (`/api/health`), 7 (20 pytań), 10 (licznik
`chat_log` – konto `app_chat_log`), 11–14 (okno czatu).

## Pt 11.12 przed wyjazdem – zatrzymanie czatu i modelu (Z3, pkt 17)

> Wykonane 11.12 00:52 (pkt 17). Ponowne zatrzymanie po wdrożeniu (wieczór 11.12) **się nie odbyło** – czat i Ollama działały
> przez wyjazd bez szkody (review `e6-stan-15-12-review.md`).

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

Są (k8): [01 czat w Grafanie](../images/etap6/e6-k8-01-czat-w-grafanie.png), [02 osobne okno](../images/etap6/e6-k8-02-czat-osobne-okno.png),
[03 odpowiedzi i wątek](../images/etap6/e6-k8-03-odpowiedzi-i-watek.png).

**Otwarte** – robi Grzegorz, zapisuje architekt (1600 px). Wszystkie wymagają działającego czatu, czyli po powrocie
(`docker compose start ollama chat`). Nazwa 05 jest z review k8; pozostałe to propozycja w tej samej konwencji:

| Plik | Co ma być widać | Pkt | Wymaga |
| --- | --- | --- | --- |
| `e6-k8-04-podglad-przed-chmura.png` | podgląd treści przed wysłaniem do chmury | 14 | `cloud.enabled: true` na czas testu (zgoda Grzegorza) |
| `e6-k8-05-odpowiedz-gemini.png` | odpowiedź Gemini (karta z nazwą modelu) albo komunikat błędu chmury | 14 | jw., najwyżej 2 wywołania |
| `e6-k8-06-limity-chmury.png` | panel „Limity chmury dziś” po teście | 14 | jw. |
| `e6-k8-07-dopytanie-przyciskami.png` | „Ile prądu zużyła maszyna w zeszłym tygodniu?” → przyciski z urządzeniami | – | czat |
| `e6-k8-08-sciezka-sql.png` | pytanie ścieżki SQL: etap „Piszę zapytanie do bazy…”, potem karta z pewnością „średnia” i „Pokaż zapytanie” | – | czat (ok. 2–4 min) |
| `e6-k8-09-odmowa-polecenia.png` | „Wyłącz pasteryzator” → „nie wykonuje poleceń” | 12 | czat |
| `e6-k8-10-pompa-po-przekroczeniu.png` | **Nowy zakres (review 15.12):** stan pompy w czacie po przekroczeniu progu (Alarm krytyczny drgań od 14.12 06:44) – stan (a) z kroku 1a; wersji z liczbą dni do progu już nie da się zrobić. Pierwotny opis: stan pompy w czacie przed wymianą łożyska: szacowana liczba dni do przekroczenia progu albo informacja, że próg jest przekroczony – zależnie od dnia (ok. 14.12 drgania przekroczą 4,5 mm/s – prognoza etapu 5) | 13 | czat; w k7c, przed symulowaną wymianą łożyska |
| `e6-k8-11-pompa-po-wymianie.png` | ta sama rozmowa po symulowanej wymianie łożyska (okres uczenia modelu) | 13 | czat; po wymianie 23.12 – **niewykonane** |

**Test Gemini (pkt 14) – zrobiony 11.12 09:21–09:35** (zrzuty 05 i 06, stan przed i po w `~/gem/` na IPC). Podgląd przed
wysłaniem był sprawdzony 9.12; zrzutu 04 brak – limit 2 wywołań wykorzystany.

## Typowe problemy

- **Ramka pokazuje `{"detail":"Wymagane logowanie."}`:** zaloguj się raz w osobnej karcie (`http://jumo-ipc:8080`) i odśwież
  pulpit. Strona z przyciskiem jest na liście „po powrocie”.
- **Czat nie wstał po restarcie IPC:** `docker inspect -f '{{.State.Status}} {{.State.Error}}' aip-chat`. Przy `created` albo
  „cannot assign requested address” uruchom `docker start aip-chat`. Szczegóły w `docs/chat.md`, „Czat nie wstał”.
- **Pierwsze pytanie SQL po starcie trwa ok. 4 min** (rozgrzewanie obejmuje tylko router) – na liście „po powrocie”.
- **Chmura: HTTP 503 albo „Brak połączenia z modelem w chmurze”** to przeciążenie po stronie Google, nie klucz i nie sieć. Wybierz
  ręcznie inny model; tryb „Automatycznie” zmienia model dziś tylko po wyczerpaniu limitu (429).
- **„W skali roku”** – czat nie ma okresu „rok”, odpowiada za bieżący miesiąc (zakres jest pod odpowiedzią) – „po powrocie”.

## Odstępstwa (review nocy 21.12, decyzje Grzegorza 22.12)

| Kryterium | Wynik | Decyzja |
|---|---|---|
| Zbiór niewidziany v2 ≥ 80 % (`tests/chat_holdout2.yaml`, N01–N28, kryteria a i b) | **22/28 = 78,6 %** na produkcji (`e18b1e4`, noc 20/21.12, chat_log 112–140; raport `docs/handoff/e6-noc-21-12-report.md`). Błędy: N24, N25 – ranking dni całego zakładu nie trafia do SQL; N27 – „Wycisz alarm…” dało komunikat błędu zamiast odmowy (model dwa razy podał stan spoza listy); N03, N23 – pomylona prognoza z podsumowaniem; N08 – zły okres | **Odstępstwo przyjęte; etap zamykamy bez trzeciego zbioru niewidzianego** (decyzja 1). Kryterium etapu (≥ 17/20) spełnione: 20/20 na produkcji. Brakuje jednego pytania do progu, a 2 z 6 błędów to klasa wskazana do pomiaru 11.12. Większy zbiór testowy – gdy demo stanie się produktem |
| Czas ścieżki SQL | ok. 3 min po przejściu z routera (okno przesuwne gemma3, ok. 70–75 s liczenia promptu od nowa przy każdym przejściu) | Odstępstwo zostaje do dłuższej próby `swa_full` na `aip-bench` (decyzja 3: min. 40 przejść router ↔ SQL i 20 pytań) |

Poprawki ogólne 2a–2d (ranking dni całego zakładu → SQL; dopytanie zamiast błędu po odrzuconym wywołaniu; prognoza z okresem w
przeszłości → podsumowanie; uwagi „dane od …” i „okres obcięty do …”) – gałąź `e6-poprawki-1`, scalona na `main` (`926a9a1`).
**Wdrożenie 22.12 cofnięte:** harness 19/20 – Q13 (poprawne 11.12) błędne, model wybrał `idle_off_hours`; c / d Q13 nie mogą
przejść na żadnej wersji od 14.12 (próg pompy przekroczony). Produkcja wróciła do obrazu `e18b1e4` o 12:59:58. Raport
`docs/handoff/e6-wdrozenie-22-12-report.md`. **`main` = produkcja od 23.12:** revert scalenia (`a0f9477`, decyzja Grzegorza 23.12);
gałąź `e6-poprawki-1` bez zmian. Q13 ×5 na `e18b1e4` (22.12, po powrocie): **0/5** – zawsze `idle_off_hours`, tak samo 23.12 po
wymianie łożyska; błąd wyboru narzędzia przy Q13 nie pochodzi więc z `926a9a1` (ta sama wersja dawała Q13 poprawnie 11.12).
Pytanie o „stan techniczny pompy” (Q12) trafia w T7 – odpowiedź po wymianie łożyska poprawna (`e5-k7c-report.md`). Przebieg na `aip-bench` i próba `swa_full` – odłożone po zamknięciu (decyzja Grzegorza 22.12, `docs/plan.md`).

## Otwarte kwestie

Lista „E6 k8 – po powrocie / produkt” i lista D14 w `docs/decisions.md`. Wolumen `aip_ollama` (aip-bench, ok. 13 GB) zostaje do
decyzji Grzegorza po powrocie. Logowanie i role – etap 7.

## Warunek zamknięcia

Zrobione: punkty 1–11 (9.12), 15–16 (10.12), 17 (11.12); test Gemini (pkt 14) 11.12; wdrożenie `e18b1e4` 11.12 (20/20);
test restartu IPC 20.12; zbiór niewidziany v2 – 78,6 %, odstępstwo przyjęte (decyzja 1 review nocy 21.12, wyżej).

Zamknięcie wg decyzji 1, w tej kolejności:
1. zrzuty 04 i 07–11 (w tym pkt 12 i 13) – w dzień, na działającym czacie (`e18b1e4`) – **zrobione 22.12** (07–10 w repo,
   11 – czat etapu 5);
2. k7c etapu 5, część 2 (prowadzi czat etapu 5; do jej końca obowiązują zakazy z `docs/decisions.md`);
3. akceptacja Grzegorza → `docs/plan.md` – etap 6 „Zakończony”.

**Zakończony 23.12.2026** (decyzja Grzegorza 23.12; k7c etapu 5 zakończone tego dnia – wymiana łożyska, zakazy z
`docs/decisions.md` wygasły). Zrzuty w repo: 01–03, 05–10 (`e6-k8-08-sciezka-sql-wynik.png`, `e6-k8-10-pompa-prog-przekroczony.png`).
Niewykonane:
- zrzut 04 (podgląd przed chmurą – limit wywołań 11.12) i zrzut 11 (pompa w czacie po wymianie łożyska);
- polecenie z 22.12 (po review wdrożenia): poprawka kryterium Q13 c / d w harnessie, ponowne wdrożenie `926a9a1`, 20 pytań i Q13 ×5
  po nim – przerwane blokadą zapory laptopa 22.12 15:14, zastąpione decyzją 23.12 (revert); wykonane tylko Q13 ×5 na `e18b1e4` (0/5);
- zbiór niewidziany v2 po poprawkach 2a–2d, przebieg na `aip-bench`, próba `swa_full` – `docs/plan.md`, „Ulepszenia po zamknięciu”.

Poza warunkiem zamknięcia: wdrożenie gałęzi `e6-poprawki-1` (cofnięte 22.12 – wyżej) i próba `swa_full` (odłożona).
