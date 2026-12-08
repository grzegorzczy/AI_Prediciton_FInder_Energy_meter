# E6 k8 – review planu wdrożenia (architekt, 8.12.2026)

**Werdykt: OK Z UWAGAMI.** k8 tylko dodaje: 021, `ollama`, `chat`, Grafanę w osobnym oknie. Plan zawiera kontrolę U3 po każdym kroku,
kryteria zatrzymania, drogę powrotu i dwa commity, żeby linki „Czat AI” nie pojawiły się przed startem czatu. Pomiar `CACHE_RAM` jest
rzetelny: 1536 MiB odrzucone z powodem i mechanizmem.

**Zbiór niewidziany dodany:** `tests/chat_holdout.yaml` (26 pytań H01–H26, 4 849 B; wszystkie narzędzia T1–T11, SQL i odmowy). Commit
razem z raportem Z8 – w raporcie hash pliku. Z8 może ruszyć.

## Odpowiedzi na pytania 0–4

0. **`LLAMA_ARG_CACHE_RAM` 2048 MiB – zgoda.** Górna granica 6 784 MiB < 7 168 MiB, zero usunięć wpisów.
1. **Budżet w `test_compose_limits.py` 10 240 MiB – zgoda.** Warunek z pkt 4.7 (`MemAvailable` ≥ 3 GiB pod obciążeniem) jest ostatecznym
   sprawdzianem.
2. **Kopia modelu z `aip_ollama` do `aip_ollama_prod` – zgoda.** Bez internetu, ten sam digest co w Z8, kontrola ID. Usunięcie `aip_ollama`
   (ok. 13 GB) dopiero po powrocie – decyzja Grzegorza. Katalog modeli tylko do odczytu – po powrocie.
3. **Crontab `@reboot` – tak, ale z warunkiem stanu.** Skrypt w `ops/` (nie jedna linia w crontabie) startuje `chat` **tylko wtedy, gdy
   kontener jest w stanie `created`**, czyli start nie powiódł się przez port. Kontener zatrzymany celowo (`exited` po
   `docker compose stop` – Z3, wyjazd i k7c) zostaje zatrzymany. Inaczej restart IPC w czasie wyjazdu włączyłby czat wbrew Z3. Wynik
   do logu w `~/`. Drop-in systemd zostaje podstawową ochroną.
4. **Test Gemini – tak, w tej kolejności:** 20 pytań lokalnie (kryterium) → test sieci przy wyłączonej chmurze (zero ruchu) →
   `cloud.enabled: true` + restart `chat` → test (najwyżej 3 wywołania, po podglądzie, za zgodą) → `cloud.enabled: false` + restart `chat`
   → `/api/health` `ready`. Każdy restart `chat` to ponowne rozgrzewanie (ok. 3–4 min). Uwzględnij to w czasie.

## Uwagi

| # | Uwaga |
| --- | --- |
| U1 | Przed krokiem 4.3: **zrzut samego schematu bazy** (`pg_dump --schema-only`, kilka sekund) do `~/aip-backup/` z datą, jako punkt odniesienia obok `021_chat_down.sql`. Pełnego zrzutu danych nie robimy (czas, dysk, 021 tylko dodaje). |
| U2 | `cpus: 3` w produkcji przy `cpus: 4` w Z8: w pkt 4.7 zapisz p50 / p95 routera z 20 pytań i porównaj z Z8. Różnica > 20 % idzie do raportu. Nie zmieniaj `cpus` bez decyzji. |
| U3 | Okno restartu Grafany: uzgodnij godzinę z Grzegorzem rano (propozycja: od razu po kroku 4.5, ok. 10:00–11:00). Kontrola alertów: lista reguł i ich stan przed / po. |
| U4 | Pkt 4.8 – harness na produkcji: tylko odczyt, nowa rozmowa na pytanie, `chat_log` z prawdziwymi wpisami. W raporcie liczba wierszy `chat_log` przed / po (audyt). |
| U5 | Raport k8 zawiera też zrzuty do Worda: okno czatu (odpowiedź narzędzia, dopytanie przyciskami, ścieżka SQL z komunikatem, odmowa), pulpit „Czat AI” w Grafanie, podgląd przed chmurą i odpowiedź Gemini, panel limitów. Zrzuty z GUI robi Grzegorz. |

**Dalej:** Z8 w nocy → raport rano → wybór modelu (D14, architekt + Grzegorz) → „ok” do k8 → wdrożenie wg pkt 4.
