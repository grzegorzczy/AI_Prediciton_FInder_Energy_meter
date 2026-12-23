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
| 5 | Zakończony 23.12.2026 (kryterium: Alarm z trendu 29.11 przed progiem 4,5 mm/s, Alarm krytyczny na żywo 14.12.2026 06:44 – wyprzedzenie 14,3 doby, obie prognozy (29.11 i 1.12) w przedziale; symulowana wymiana łożyska 23.12 (D12 [b]); checklista `docs/stages/etap-5.md`, niewykonane oznaczone; raport `docs/handoff/e5-k7c-report.md`) |
| 6 | Zakończony 23.12.2026 (6A – czat z danymi: kryterium 20/20 na produkcji 11.12, `e18b1e4`; zbiór niewidziany v2 78,6 % – odstępstwo przyjęte 22.12; poprawki `e6-poprawki-1` cofnięte z `main` 23.12; checklista `docs/stages/etap-6.md`, niewykonane oznaczone). 6B (baza wiedzy z dokumentów, RAG) – niżej, ulepszenia |
| 7 | Nie rozpoczęty |

## Ulepszenia po zamknięciu etapów 5 i 6 (decyzje Grzegorza 22.12 i 23.12.2026)

Odłożone – etapy 5 i 6 zamknięte 23.12.2026; do zrobienia przy etapie 7 albo w fazie produktu:

| Ulepszenie | Skąd | Co zrobić |
| --- | --- | --- |
| Próba `LLAMA_ARG_SWA_FULL=1` | review nocy 21.12, decyzja 3 | na `aip-bench`: min. 40 przejść router ↔ SQL i 20 pytań, liczba i przyczyny pełnych przeliczeń; produkcja tylko przy ≤ 1 pełnym przeliczeniu na 40 przejść (dziś SQL ok. 3 min po routerze) |
| Przebieg informacyjny gałęzi na `aip-bench` | review 22.12 | 20 pytań i holdout v2 przy zatrzymanych produkcyjnych `chat` i `ollama` (nie równolegle – 4 rdzenie); `tests/e6p1-night.sh` do poprawki o zatrzymanie produkcji |
| Wdrożenie poprawek 2a–2d (gałąź `e6-poprawki-1`) | `e6-wdrozenie-22-12-report.md`, decyzja 23.12 | cofnięte z produkcji 22.12 (Q13), z `main` 23.12 (revert `926a9a1`); gałąź zostaje. Najpierw kryterium Q13 dla stanu pompy po przekroczeniu progu i po wymianie łożyska, potem 20 pytań, holdout v2 i ponowne scalenie |
| Q13 – wybór narzędzia | `e5-k7c-report.md` | „Za ile dni drgania pompy przekroczą próg alarmowy?” trafia w `idle_off_hours` (0/5 na `e18b1e4` 22.12, 0/1 23.12), choć 11.12 trafiało w T7; „stan techniczny pompy” trafia poprawnie. Diagnoza promptu routera i przykładów |
| Czat: liczba otwartych zdarzeń pompy | `e5-k7c-report.md` | T4 `device_status` podaje „Otwarte zdarzenia: 2” (Informacja IF z 23.11 i uczenie modelu), T7 – „bez otwartych zdarzeń” (liczy tylko poziom oceny); ujednolicić opis |
| Uwaga „Dane od …” w pozostałych narzędziach | review `e6-poprawki-1` | dziś tylko T1 (`energy_summary`); dołożyć do T2–T11 |
| Grafana „Pompa”: przerwa w danych | Grzegorz 23.12, zrzut etapu 5 13c | panele Obroty, Temperatura łożyska, Prąd silnika i Przepływ łączą linią przerwę w danych 16.12 17:18–20.12 23:16 (IPC wyłączony); mają pokazywać lukę (np. `insertNulls` / próg przerwy w ustawieniach serii). Luka zostaje luką – danych nie uzupełniamy |
| Zdarzenie IF po wymianie łożyska | `e5-k7c-report.md` | Informacja „odchylenie od stanu zdrowego” (id 3, od 23.11, stary model) zostaje otwarta po wymianie – bez modelu nie ma oceny, więc nie ma zamknięcia. Zamykać ją przy zmianie okna nauki (powód np. `bearing_replaced`) |
| `sim-fill-gaps.sh` – koniec zakresu w przyszłości | `e5-k7c-report.md` | 23.12 narzędzie przyjęło `--to` po chwili uruchomienia i wysłało minuty z wyprzedzeniem (wartości te same, bez szkody); odrzucać albo obcinać `--to` do „teraz − 1 min” |
| Po wymianie łożyska – rzeczy na później | `docs/stages/etap-5.md` | zrzuty 15+ (stan po wymianie, okno „wymiana łożyska” na „Alarmach” i „Pompie”), zrzut 11 etapu 6 (pompa w czacie po wymianie); od 24.12 nowy trend, po 23.01.2027 nowy model IF – sprawdzić `anomaly_models` i zamknięcie zdarzenia `model_unavailable` |
| 6B – baza wiedzy z dokumentów (RAG), role | `docs/handoff/e6-decyzje.md` | kb1–kb6 wg przewodnika RAG, własne kryterium; po 6A, nie rozpoczęte |
| Etap 7 – produkt | tabela etapów wyżej | logowanie i role, kopie, instalator, wiele zakładów, prawdziwe czujniki; także K6c-U2 (epizody błędu Findera), norma pomp ISO 10816-7, potwierdzanie zdarzeń (`ack`), kod 166 w `docs/status-codes.md` |
