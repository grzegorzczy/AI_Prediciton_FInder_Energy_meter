# Plan etapów 0–7

Źródło: dokument projektu `02-plan-i-prompty.md` (13.11.2026). Jeden etap naraz.
Etap jest skończony dopiero, gdy spełnione jest kryterium „gotowe, gdy” i Grzegorz
przeszedł checklistę `docs/stages/etap-N.md` na sprzęcie.

| Etap | Co powstaje | Gotowe, gdy | Gdzie |
| --- | --- | --- | --- |
| 0. Przygotowanie | Repo, Docker na Ubuntu, stałe IP, SSH | `docker run hello-world` działa, komputer pinguje PLC | Czat + Claude Code |
| 1. PLC | Odczyt licznika po RTU, serwer Modbus TCP, mapa rejestrów TCP | `mbpoll` z komputera pokazuje ok. 230 V | Czat (MCP CODESYS) |
| 2. Kręgosłup danych | Mosquitto, TimescaleDB, Grafana, collector, ingest, dashboard na żywo | Wykresy odświeżają się na żywo; po restarcie wszystko wstaje samo | Claude Code |
| 3. Symulator | 4 wirtualne liczniki, pompa P-101 z degradacją łożyska | Flota 5 urządzeń ze źródłem real/sim; rosnące wibracje pompy | Claude Code |
| 4. Analityka energii | Stany off/idle/run, koszty, zmiany, pobór poza pracą | Koszt jednego dnia zgadza się z ręcznym wyliczeniem | Czat (decyzje) + Claude Code |
| 5. Anomalie i alarmy | Progi, Isolation Forest, trend do progu, alarmy | Alarm pojawia się przed czerwonym progiem na danych symulatora | Czat (decyzje) + Claude Code |
| 6. Czat AI | Ollama, narzędzia, zabezpieczony SQL, CSV, przełącznik chmury | Co najmniej 17 z 20 pytań testowych poprawnie lokalnie | Czat (pytania) + Claude Code |
| 7. Produkt | Logowanie, kopie, instalator, wiele zakładów, prawdziwe czujniki | Czysta instalacja na drugim komputerze w mniej niż godzinę | Oba |

## Zależności między etapami

- Etap 2 potrzebuje `docs/modbus-map.md` z etapu 1. Do tego czasu collector testujemy
  na lokalnym serwerze Modbus z pymodbus.
- Etapy 4 i 5 potrzebują `docs/decisions.md` (taryfa, zmiany, progi) z czatu
  „Decyzje – analityka i progi”.
- Etap 6 potrzebuje `tests/chat_questions.yaml` z czatu „Pytania testowe do czatu AI”.

## Stan

| Etap | Stan |
| --- | --- |
| 0 | Zakończony |
| 1 | Zakończony 23.11.2026 (kryterium: `mbpoll` pokazał 240,4 V) |
| 2 | Zakończony 26.11.2026 (checklista `docs/stages/etap-2.md` zaakceptowana przez Grzegorza) |
| 3 | Zakończony 29.11.2026 (checklista `docs/stages/etap-3.md` zaakceptowana przez Grzegorza) |
| 4 | Zakończony 2.12.2026 (kryterium: koszt 25.11 = 504,3412 zł – trzy przeliczenia: aplikacja vs CSV, architekt, pulpit; checklista `docs/stages/etap-4.md` zaakceptowana przez Grzegorza) |
| 5 | W toku – zamknięcie (k7): k0–k6c zakończone (wdrożenie 2.12.2026, przebieg wsteczny: Alarm z trendu 29.11 przed progiem 4,5 mm/s); k7a – poprawki S1–S4, `sim-fill-gaps.sh`, pamięć `anon`, szkic `docs/stages/etap-5.md`; k7b (3.12) – zamknięcie bez wyniku na żywo: kod 166 i „wartość nieznana” w panelach stanu, checklista poza punktami na żywo; k7c (ok. 14–16.12) – Alarm krytyczny na żywo, liczby kryterium, wymiana łożyska (D12 [b]), uzupełnienie Worda |
| 6 | W toku – zamknięcie: k8 (9.12.2026) czat na produkcji, kryterium **17/20** (gemma3:4b, review k8 OK); 11.12 wdrożona wersja `e18b1e4` (okresy roku, stany pompy) – **20/20**, test Gemini OK, nowy zbiór niewidziany (próg ≥ 80 %); restart IPC 20.12 – czat wstał sam; checklista `docs/stages/etap-6.md` (W4, `@reboot`, test Gemini, zrzuty, Z3 w pt 11.12). Równolegle z k7c etapu 5 (wyjątek, decyzja Grzegorza 3.12.2026) |
| 7 | Nie rozpoczęty |

## Ulepszenia po zamknięciu etapu 6 (decyzja Grzegorza 22.12.2026)

Odłożone – projekt kończymy 22.12; do zrobienia przy etapie 7 albo w fazie produktu:

| Ulepszenie | Skąd | Co zrobić |
| --- | --- | --- |
| Próba `LLAMA_ARG_SWA_FULL=1` | review nocy 21.12, decyzja 3 | na `aip-bench`: min. 40 przejść router ↔ SQL i 20 pytań, liczba i przyczyny pełnych przeliczeń; produkcja tylko przy ≤ 1 pełnym przeliczeniu na 40 przejść (dziś SQL ok. 3 min po routerze) |
| Przebieg informacyjny gałęzi na `aip-bench` | review 22.12 | 20 pytań i holdout v2 przy zatrzymanych produkcyjnych `chat` i `ollama` (nie równolegle – 4 rdzenie); `tests/e6p1-night.sh` do poprawki o zatrzymanie produkcji |
| Wdrożenie poprawek 2a–2d | `e6-wdrozenie-22-12-report.md` | cofnięte 22.12 (Q13); najpierw kryterium Q13 dla stanu pompy po przekroczeniu progu, potem ponowny pomiar |
| Uwaga „Dane od …” w pozostałych narzędziach | review `e6-poprawki-1` | dziś tylko T1 (`energy_summary`); dołożyć do T2–T11 |
