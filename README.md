# Lokalna platforma monitoringu energii i wykrywania anomalii

Platforma brzegowa (edge) dla zakładów produkcyjnych: zbiera dane z PLC, pokazuje
dashboardy na żywo, liczy koszty energii i bieg jałowy, wykrywa anomalie, szacuje
liczbę dni do przekroczenia progu, odpowiada na pytania w czacie AI po polsku.
Działa w całości lokalnie, bez internetu. Model w chmurze to opcja, domyślnie wyłączona.

Najpierw demo na biurku, potem produkt.

## Sprzęt demo

- Komputer przemysłowy C4350Z-HD (`jumo-ipc`): i5-10210U, 16 GB RAM (2x8 GB DDR4), dysk NVMe 1 TB, Ubuntu, bez GPU;
  na tym samym komputerze działa JUMO smartWARE (wspólny budżet pamięci)
- PLC JUMO variTRON 300 (CODESYS V3.5) – master Modbus RTU i serwer Modbus TCP (port 502)
- Licznik energii Finder 7M.24.8.230.0210 (RS485, Modbus RTU), podłączony do PLC
- Czujniki drgań i temperatury łożysk: na razie symulowane

## Architektura

```
Finder 7M.24 --RTU/RS485--> variTRON 300 --Modbus TCP:502--> collector
                                                               |
symulator (4 liczniki + pompa P-101) ---------------------> MQTT (Mosquitto)
                                                               |
                                                            ingest
                                                               |
                                                          TimescaleDB
                                                               |
                    +----------------+----------------+--------+
                    |                |                |
                 Grafana         analytics          chat <--> Ollama (model lokalny)
              (10 pulpitów)   (stany, koszty,    (okno czatu,
                               anomalie, trend)   narzędzia T1–T11, SQL, CSV)
```

- Komputer nigdy nie zapisuje niczego do PLC ani do licznika – tylko czyta.
- Temat MQTT: `zaklad/linia/urzadzenie/metryka`, ładunek JSON `{ts, value, unit, source}`; `source` to `real` albo `sim`.
- Każda usługa działa w osobnym kontenerze z limitem pamięci (`docker-compose.yml`).
- Czat łączy się z bazą kontami tylko do odczytu, z limitem czasu zapytania; zapisuje wyłącznie dziennik `chat_log`
  i pliki CSV. Model lokalny (Ollama, `gemma3:4b`) nie ma dostępu do internetu. Model w chmurze (Gemini) jest za wspólnym
  interfejsem i domyślnie wyłączony (`cloud.enabled: false`).
- Czat nasłuchuje tylko na adresie Tailscale komputera (`http://jumo-ipc:8080`); Grafana na porcie 3000.

## Struktura repozytorium

| Katalog | Zawartość |
| --- | --- |
| `plc/` | eksport kodu ST z CODESYS (`src/`), dokumentacja licznika (`docs/`) |
| `services/` | usługi w Pythonie 3.12: `collector`, `ingest`, `simulator`, `analytics`, `chat` |
| `grafana/` | pulpity i provisioning jako pliki; pulpity generuje `grafana/generate.py` |
| `db/migrations/` | migracje SQL TimescaleDB (001–021) |
| `config/` | `devices.yaml` – jedyne miejsce z danymi urządzeń; `site.yaml` – zakład, zmiany, taryfa; `chat.yaml` – czat; `mosquitto/` |
| `docs/` | plan etapów, model danych, mapa Modbus, decyzje, checklisty etapów, `handoff/` (plany, raporty i review kroków), `ops/` (skrypty i instrukcje dla IPC), `word/` (szkice dokumentacji) |
| `tests/` | testy pytest (bez sprzętu), pytania testowe czatu (`chat_questions.yaml`), skrypty uruchamiające testy na IPC |
| `.claude/agents/` | agenci Claude Code: data-platform, analytics, ai-chat, dashboards, reviewer |
| `docker-compose*.yml` | produkcja (`docker-compose.yml`) oraz osobne projekty do testów (`test`), pomiarów (`bench`, `perf`) i harnessu |

## Dokumenty

- [`CLAUDE.md`](CLAUDE.md) – zasady pracy i zasady twarde
- [`docs/plan.md`](docs/plan.md) – etapy 0–7 z kryteriami „gotowe, gdy” i bieżącym stanem
- [`docs/workflow.md`](docs/workflow.md) – współpraca z architektem (plan → review → kod → raport)
- [`docs/data-model.md`](docs/data-model.md) – schemat bazy
- [`docs/modbus-map.md`](docs/modbus-map.md) – kontrakt PLC ↔ collector
- [`docs/status-codes.md`](docs/status-codes.md) – kody stanu
- [`docs/decisions.md`](docs/decisions.md) – decyzje: taryfa, zmiany, progi, czat, chmura
- [`docs/grafana.md`](docs/grafana.md) – pulpity
- [`docs/chat.md`](docs/chat.md) – czat: okno, API, osadzenie w Grafanie, instrukcja ratunkowa
- [`docs/instrukcja-czatu.md`](docs/instrukcja-czatu.md) – instrukcja czatu dla użytkownika demo
- [`docs/ops/jumo-ipc-setup.md`](docs/ops/jumo-ipc-setup.md) – ustawienia komputera przemysłowego
- [`plc/docs/finder-7M24-modbus.md`](plc/docs/finder-7M24-modbus.md) – rejestry licznika
- `docs/stages/etap-N.md` – checklisty akceptacji etapów 1–6

## Stan (11.12.2026)

Źródło: [`docs/plan.md`](docs/plan.md) i checklisty `docs/stages/`.

| Etap | Stan |
| --- | --- |
| 0. Przygotowanie | zakończony |
| 1. PLC | zakończony 23.11.2026 (`mbpoll` pokazał 240,4 V) |
| 2. Kręgosłup danych | zakończony 26.11.2026 |
| 3. Symulator | zakończony 29.11.2026 |
| 4. Analityka energii | zakończony 2.12.2026 (koszt 25.11 = 504,3412 zł, trzy niezależne przeliczenia) |
| 5. Anomalie i alarmy | w toku – wdrożony 2.12.2026, Alarm z trendu pojawił się przed progiem 4,5 mm/s (przebieg wsteczny); **czeka k7c** (ok. 14–16.12): Alarm krytyczny na żywo, liczby kryterium, wymiana łożyska |
| 6. Czat AI | w toku – czat na produkcji od 9.12.2026, kryterium **17/20** na modelu lokalnym `gemma3:4b`; zostają zrzuty ekranu i test odpowiedzi Gemini (`docs/stages/etap-6.md`). Poprawki po wdrożeniu są na gałęzi `e6-po-powrocie` (niescalona, niewdrożona) |
| 7. Produkt | nie rozpoczęty |

Od 11.12.2026 czat i model lokalny są zatrzymane na czas wyjazdu (`docker compose stop chat ollama`); zbieranie danych,
analityka i Grafana działają.

## Uruchomienie

Na komputerze z Ubuntu i Dockerem, w katalogu repozytorium:

```bash
cp .env.example .env        # uzupełnij hasła; .env nie trafia do repozytorium
docker compose up -d
docker compose ps           # usługi w stanie Up (healthy)
```

- Grafana: `http://<adres komputera>:3000`. Czat: `http://jumo-ipc:8080` z komputera w sieci Tailscale (logowanie HTTP Basic,
  konto w `.env`); po starcie model rozgrzewa się ok. 3–4 min.
- Model lokalny musi być w wolumenie Ollamy `aip_ollama_prod`; na IPC skopiowano go bez internetu z wolumenu pomiarowego
  skryptem `docs/ops/copy-ollama-model.sh gemma3:4b`.
- Adres PLC i lista urządzeń: `config/devices.yaml`.
- Zatrzymanie i start samego czatu: `docker compose stop chat ollama` / `docker compose start ollama chat`.

Testy (osobny projekt Compose `aip-test`, dane w pamięci, produkcja nietknięta; jeden przebieg naraz):

```bash
sh tests/run-tests.sh                       # całość
sh tests/run-tests.sh tests/chat -q         # wybrane testy
```
