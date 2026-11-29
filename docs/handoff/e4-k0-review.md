# e4-k0 review
Werdykt: **OK Z UWAGAMI**

Data: 2026-11-29. Przegląd `e4-k0-plan.md` (`bb26079`) wobec `e4-decyzje.md` (D1–D16) i `CLAUDE.md`. Model obliczeń, kroki,
progi i zasoby zgodne z decyzjami. Dobre wychwycenie 11.11 w historii pompy (święta w symulatorze dopiero od 24.12.2026).

## Uwagi (od najważniejszej)

| Id | Co | Dlaczego | Propozycja |
| --- | --- | --- | --- |
| K0-U1 (ważna) | Minuty **bez wiersza w `energy_1m`** (zanik zasilania, PLC offline – Finder wtedy nic nie publikuje, IPC / symulator zatrzymany) | Wejściem jest `energy_1m`, a agregat nie ma wiaderka, gdy nie było żadnej próbki. Bez dopełnienia minuty braku znikają: oś stanów ma dziury zamiast szarego `no_data`, `gap_s` doby jest zaniżony, czasy stanów nie sumują się do doby | Usługa tworzy **pełną siatkę minut** dla każdego licznika `enabled` od jego pierwszej próbki do `now − 2 min`; minuta bez wiersza = `no_data`, `gap_s = 60`, `coverage = 0`, energia i koszt NULL. Test: doba z przerwą 30 min → 1 440 wierszy, `gap_s` doby = 1 800 + reszta, suma czasów stanów = długość doby (także 23 / 25 h) |
| K0-U2 (ważna) | k1 zmienia `collector` i `ingest` (E3-O1) oraz config symulatora, a k4 wdraża „bez restartu collectora, ingestu, brokera” | Kod collectora i ingestu jest na liście `reviewer` (zasady oszczędzania tokenów). Bez restartu produkcja zostaje na starym kodzie i starym kalendarzu symulatora – niespójność repo z produkcją | `reviewer` w k1. W k4 świadomie: restart `collector`, `ingest`, `simulator` (krótka luka real i sim), okno `deploy` w migracji z granicami z bazy, `--fill-gaps` dla symulatora, 20 wierszy/s real po restarcie. Broker bez restartu |
| K0-U3 | Klucze składników ceny (przykład w planie: `energia`, `dystrybucja`) | Zasada: kod i nazwy po angielsku, interfejs po polsku | Klucze: `energy`, `distribution`, `quality`, `res`, `chp`, `capacity`; polska etykieta i źródło przy składniku w `site.yaml` (Grafana bierze etykietę z `tariffs`). Test: suma `price_components` = `price_zl_kwh` w każdym wierszu |
| K0-U4 | Rola `app_analytics` i pełne przeliczenie historii | Najmniejsze uprawnienia i przewidywalna pamięć (128 MiB) | Rola z `statement_timeout` i `CONNECTION LIMIT` (jak `app_reader`); `recompute` porcjami (np. doba × urządzenie na transakcję); w k4 zmierzyć `memory.peak` właśnie przy pełnym przeliczeniu |
| K0-U5 | Ostrzeżenie 30 dni (D16) obejmuje tylko stawki | Lista dni wolnych kończy się na 2027 – od 2028 opłata mocowa i kalendarz liczyłyby święta jak dni robocze bez ostrzeżenia | To samo ostrzeżenie (log + status w Grafanie) dla końca listy dni wolnych |
| K0-U6 | Moc bazowa (D7) | Dla urządzeń `always` (chłodnia, Finder) praca nocna to normalny tryb, nie „baza” | Moc bazowa urządzenia – tylko `shifts`. Moc bazowa całej floty = mediana sumy mocy wszystkich liczników w `off_hours` (z chłodnią – tak wygląda realna baza zakładu); w opisie panelu, że flota łączy real i sim |
| K0-U7 | D11 nie ma w planie | Przyczyna braku danych ma być widoczna | Wystarczą adnotacje `data_windows` na osi stanów w k5; w `energy_state_1m` bez kolumny przyczyny |
| K0-U8 | Pokrycie doby w szacunku z uzupełnieniem | Spójność z `energy_daily_check` | Pokrycie doby = sekundy z próbką / długość doby lokalnej (23 / 25 h), nie / 86 400 |

## Decyzje (odpowiedzi na „Do decyzji” – propozycje architekta, wiążące po „ok” Grzegorza)

| Id | Pytanie | Decyzja | Dlaczego |
| --- | --- | --- | --- |
| K0-D1 | `energy_daily` – tabela czy widok | **Tabela bez retencji**, liczona przez usługę (upsert doby przy każdym przebiegu dla dni, których minuty się zmieniły, i przy `recompute`). Minimum kolumn: koszt zmierzony i szacunek, pokrycie, `meter_error_s`, `gap_s`, energia i koszt wg stanu, bieg jałowy (min, kWh, zł), poza pracą (kWh, zł; off / zostawione), moc bazowa, koszt wg składnika (`jsonb`), `price_provisional`. Rozbicie na strefy i zmiany – z tabeli minutowej | Widok zniknąłby razem z minutami po roku; porównania rok do roku i panele miesięczne mają być szybkie; mediany (moc bazowa) nie składają się z sum |
| K0-D2 | Składniki ceny w wierszu | **`jsonb` + suma `price_zl_kwh`** (klucze wg K0-U3) | Nowy składnik (np. nowa opłata w 2028) bez migracji; koszt na składnik = energia × stawka |
| K0-D3 | E2-PLC1 – kiedy przewód | **Przewodu nie ruszamy.** Decyzja Grzegorza z 29.11 zastępuje K7R-D2 („przed etapem 4”): obserwacja, powrót do przewodu dopiero przy udziale błędów > 1 % doby, poza tym diagnoza w etapie 7. Do czasu panelu (k5) każdy raport kroku podaje jedną liczbę: udział `meter_error_s` Findera z ostatniej pełnej doby (jedno zapytanie) | Nie czekamy na panel, żeby widzieć trend; okablowanie biurkowe nie jest reprezentatywne. Zmianę K7R-D2 odnotować w `docs/decisions.md` (k6) |
| K0-D4 | `APP_ANALYTICS_PASSWORD` | **Tak**, przed k4, jak konto symulatora w k7b: `openssl rand -hex 24` na IPC, dopisanie do `.env` (prawa 600), kopia w `.env` na laptopie; polecenia podaje Claude Code, wykonuje Grzegorz | Zasada twarda 6; Claude Code `.env` nie czyta |

Pozostałe: progi (tabela D5) – zatwierdzone; 128 MiB i suma 2 624 MiB – OK; potwierdzenie dwóch pozycji taryfy w k1
z zatrzymaniem, gdy się nie da – OK (Grzegorz może podesłać stronę z tabelą C22a i stawką jakościową).

## Zgodność z CLAUDE.md i zasadami twardymi

- Architektura bez zmian: nowa usługa czyta bazę, zapis tylko do własnych tabel; brak zapisu do PLC i licznika (1, 2). OK.
- Limit pamięci na kontener i pomiar (3). OK. Dane urządzeń w `devices.yaml`, kalendarz i taryfy w `site.yaml` (4). OK.
- Czat i chmura – poza etapem (5, 6). Fakty sprzętowe nie zgadywane; stawki ze źródeł, dwie pozycje do potwierdzenia (7). OK.
- Nazewnictwo: „anomalia” / „przewidywanie” nie występuje (8). OK.
- Polecenia na IPC: bez `sudo`, smartWARE nietknięty; restarty w k4 tylko kontenerów `aip-` z K0-U2. OK.
