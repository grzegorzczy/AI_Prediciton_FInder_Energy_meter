# Etap 4 – Analityka energii: decyzje do podjęcia (szkic architekta)

Data: 2026-11-29. Status: **SZKIC – czeka na decyzje Grzegorza** (sekcja na końcu). Po decyzjach Claude Code pisze
`e4-k0-plan.md` (plan etapu z listą kroków), stosując ten dokument jako wymagania. Etap 3 zakończony 29.11.2026 (`86ffdd2`).

## Co mówi plan (docs/plan.md)

- **Co powstaje:** stany off / idle / run, koszty wg taryfy, zmiany, pobór poza pracą.
- **Gotowe, gdy:** koszt jednego dnia zgadza się z ręcznym wyliczeniem (sposób sprawdzenia – sekcja „Kryterium”).
- **Architektura (bez zmian):** nowa usługa `services/analytics` (Python 3.12, kontener `aip-analytics`, `mem_limit`) czyta bazę
  i zapisuje wyniki do własnych tabel; Grafana i czat (etap 6) tylko czytają. Dane urządzeń w `config/devices.yaml`.
- **Otwarte kwestie przypisane do etapu 4:** E2-PLC1 (brak danych, decyzja 29.11), E3-O1 (walidacja configu), K6-U4
  (wolne widoki `energy_1m_calc`, `reactive_1h_calc`), rejestry Findera o podwyższonej rozdzielczości (decyzja D14).

## Zasada nadrzędna: brak danych ≠ zero ≠ postój (E2-PLC1, decyzja Grzegorza 29.11.2026)

Brakujące sekundy dzielimy na dwa rodzaje (oba są „brakiem danych”):

- `meter_error_s` – sekundy z `meter_status ≠ 0` (błąd RS485 PLC–licznik; licznik zgłosił błąd),
- `gap_s` – sekundy bez żadnej próbki: PLC offline (`link_status ≠ 0`), collector / IPC zatrzymany, symulator stoi.
  Liczniki sim nie mają `meter_status`, więc u nich jest tylko `gap_s`.

Reguły (wymagania dla planu i testów):

1. Energia i koszt tylko z obecnych próbek. Brakująca sekunda nie jest ani 0 W, ani wartością interpolowaną.
   Obok każdego kosztu: pokrycie (`coverage`) i sekundy braku z podziałem na rodzaj.
2. Stan minuty liczony z obecnych próbek; minuta z pokryciem < 50 % ma stan **`no_data`** (czwarty stan), nigdy `off`.
3. Doba z brakami: **koszt zmierzony** i osobno **szacunek z uzupełnieniem** (energia / pokrycie, tylko przy pokryciu ≥ 0,5 –
   ta sama reguła co `energy_daily_check`). Dwie liczby, nigdy jedna wymieszana.
4. Obserwacja E2-PLC1: dobowy udział `meter_error_s` dla liczników real, panel z linią **1 %** (powyżej – wracamy do przewodu).
5. Testy obowiązkowe: epizod 4 s w minucie → stan bez zmian, 56 s pokrycia, 4 s `meter_error_s`; minuta z samymi błędami →
   `no_data`, energia NULL (nie 0); PLC offline → `gap_s`, nie `meter_error_s`.
6. Etap 5 dziedziczy zasadę: błąd komunikacji ≠ anomalia maszyny.

## Decyzje

| Id | Pytanie | Propozycja architekta | Dlaczego |
| --- | --- | --- | --- |
| D1 | Źródło energii do kosztów | **Całka mocy czynnej z `energy_1m`** (`active_power_sum × poll_interval_s / 3600`) na minutę. Stan licznika (100 Wh) tylko jako kontrola dobowa (`energy_daily_check.within_resolution`). Tylko `active_power` – nigdy P = U·I | Strefy taryfy i zmiany potrzebują minut/godzin; licznik 100 Wh przy 7 W zmienia stan co ok. 14 h. Bez U·I nie ma ryzyka pomylenia liczników 1- i 3-fazowych (`devices.meta.phases`) |
| D2 | Ziarno i miejsce wyników | **Jedna tabela faktów `energy_state_1m`** (hypertable): urządzenie × minuta → stan, kategoria czasu, zmiana, strefa taryfy, pokrycie, `meter_error_s`, `gap_s`, energia Wh, cena zł/kWh, koszt zł, wersja progów i taryfy. Wszystkie KPI = `GROUP BY` na tej tabeli. Przedziały stanów (`machine_states`) jako **funkcja SQL** nad tą tabelą, nie osobna tabela (zmiana w `docs/data-model.md`) | Przerwy zaczynają się o :30, strefy w pełnych godzinach – minuta obsługuje oba. Ok. 7 200 wierszy/dobę (5 liczników) – pomijalne. Jedno źródło prawdy, proste zapytania dla Grafany, czatu i ręcznego sprawdzenia |
| D3 | Jak liczy usługa | Przyrostowo co 60 s: minuty starsze niż 2 min, ponowne przeliczenie ostatnich **2 h** (spóźnione dane), zapis idempotentny (upsert po `device_id, bucket`). Pierwszy start liczy całą historię (sim od 14.11, Finder od 23.11). CLI `recompute --from --to` po zmianie progów lub korekcie taryfy; zmiana configu nie przelicza historii sama (WARNING w logu) | 2 h pokrywa kolejkę brokera (ok. 64 min). Cena zapisana w wierszu = historia kosztów nie zmienia się po zmianie cennika, chyba że świadomie przeliczymy |
| D4 | Stany | `off` / `idle` / `run` / `no_data`. Średnia mocy z obecnych próbek minuty wobec progów urządzenia `off_below_w`, `run_above_w` (idle pomiędzy). **Najpierw bez histerezy i bez minimalnego czasu**; raport podaje liczbę zmian stanu na dobę z historii 14 dni – histereza tylko, gdy dane pokażą migotanie | Średnia minutowa wygładza cykle sekundowe (termostat pasteryzatora 60 s). Prościej i łatwiej wyjaśnić |
| D5 | Progi | Blok `analytics` przy urządzeniu w `config/devices.yaml` (`calendar: shifts \| always`, `off_below_w`, `run_above_w`, `idle_waste_after_min`). Liczniki sim: środek między poziomami mocy modelu (przykład niżej). Finder: decyzja Grzegorza (pytanie 4). Pompa P-101 poza etapem (bez `active_power`, K0-D9) | Progi sim wynikają z parametrów symulacji, więc to nie zgadywanie faktów sprzętowych; progu dla prawdziwego licznika nie zgadujemy |
| D6 | Kalendarz zakładu | Nowy plik **`config/site.yaml`** (dane zakładu, nie urządzeń): zmiany, przerwy, dni wolne, taryfy. Każda minuta dostaje kategorię `work` / `break` / `off_hours` i nazwę zmiany. Kalendarz symulatora zostaje parametrem symulacji (osobno; na demo te same godziny). Dni wolne: lista dat w configu (2026–2027), sprawdzana testem z niezależnym źródłem | W prawdziwym zakładzie nie ma symulatora, a kalendarz pracy należy do zakładu |
| D7 | Bieg jałowy i pobór poza pracą | **Bieg jałowy (strata):** `idle` w czasie `work` w ciągu dłuższym niż `idle_waste_after_min` (domyślnie 5 min); krótsze = przerwa technologiczna (pauza mieszalnika 2 min). Idle w przerwach – osobna pozycja. Urządzenia `always` (chłodnia) – idle nie jest stratą. **Pobór poza pracą:** energia i koszt w `off_hours` urządzeń `shifts`, z podziałem: `off` (czuwanie) i `idle`/`run` („zostawione po zmianie”). **Moc bazowa:** mediana mocy w `off_hours` | Oddziela normalny proces od strat i daje kwotę w zł; nie ocenia cykli sprężarki chłodni jako marnotrawstwa |
| D8 | Model taryfy | `config/site.yaml` → tabela `tariffs` (synchronizuje `analytics` przy starcie). Wersje `valid_from` / `valid_to`; starej wersji nie edytujemy, dodajemy nową. Taryfa = lista **składników**, każdy z własnym harmonogramem (sezon × typ dnia × godziny) i ceną zł/kWh netto; cena minuty = suma składników. Granice stref tylko w pełnych godzinach lokalnych (walidacja) | Składniki faktury mają różne godziny: opłata mocowa 7–22 w dni robocze niezależnie od stref dystrybucji; od 1.01.2027 jej stawka zmienia się co kwartał – model musi to unieść bez zmiany kodu |
| D9 | Co wchodzi do kosztu | **Koszt zmienny netto** (zł/kWh × kWh): bez VAT i bez opłat stałych (sieciowa stała, abonamentowa, przejściowa, moc umowna). Etykieta wszędzie: „koszt zmienny energii netto” | Firma odlicza VAT; opłat stałych nie da się przypisać do minuty i maszyny, a bieg jałowy ich nie zmienia |
| D10 | Wartości taryfy demo | C12a Tauron Dystrybucja 2026 + przykładowa cena energii (sekcja „Taryfa demo”) | Strefy i stawki dystrybucji sprawdzone w taryfie 2026; cena sprzedawcy oznaczona jako przykład |
| D11 | `data_windows` w etapie 4 | Okna `exclude_from_analytics` tylko opisują przyczynę braku danych (np. „wdrożenie”); **obecnych próbek nie usuwamy** z kosztów | Energia zużyta w czasie wdrożenia jest prawdziwa – wycięcie zaniżyłoby koszt. Wykluczenia mają znaczenie w etapie 5 (dane do nauki modelu) |
| D12 | Czas | UTC w bazie; doba, zmiany i strefy w `Europe/Warsaw` z czasem letnim (doba 23 / 25 h); minuta należy do strefy wg lokalnego czasu jej początku. Testy syntetyczne: 29.03.2026, 25.10.2026, święto w dzień roboczy (np. 11.11), zmiana wersji taryfy 1.01.2027 | Przesunięcie Polski jest pełnogodzinne, więc godziny UTC pokrywają się z lokalnymi; w danych historycznych tych dni nie ma |
| D13 | Baza, porządki, zasoby | Rola **`app_analytics`** (SELECT na pomiarach, agregatach, `devices`, `data_windows`; zapis tylko do tabel analityki – nie do `measurements`); `app_reader` SELECT na nowych tabelach. `energy_state_1m`: kompresja po 14 dniach, retencja 1 rok, dobowe podsumowanie bez limitu. **E3-O1** (walidacja głównej sekcji i nowych sekcji, `ConfigError`, usługa nie startuje z błędnym configiem) – pierwszy krok. **K6-U4:** wolne widoki → funkcje z zakresem czasu; stare widoki usuwamy w zamknięciu etapu po sprawdzeniu, że nic ich nie używa. `aip-analytics` 128 MiB (bez pandas, chyba że plan uzasadni – wtedy 192 MiB), zużycie zmierzone | Najmniejsze uprawnienia: analityka nie zepsuje danych źródłowych. Etap dokłada dużo configu – błąd ceny lub godziny strefy dałby cichy błąd kosztów |
| D14 | Rejestry Findera o podwyższonej rozdzielczości (30462–30485) | **Odłożyć** (etap 7 albo wcale) | Koszt z całki ich nie potrzebuje. Wymagałyby zmiany PLC, mapy v3 i collectora oraz dokładałyby ruchu na RS485 przy niezdiagnozowanym E2-PLC1. Przy obciążeniach rzędu kW 100 Wh to kilkadziesiąt sekund pracy |
| D15 | Grafana | Dashboard **„Koszty i stany”**: koszt dziś / wczoraj / 7 dni / miesiąc (suma, urządzenia, strefy, zmiany), oś stanów (brak danych szary, nie czerwony), bieg jałowy (h, kWh, zł), pobór poza pracą, moc bazowa, udział braku danych Findera z linią 1 %; sim z „(SYMULACJA)”; generator `grafana/generate.py`, testy paneli na `aip-test` | Kryterium etapu i obserwacja E2-PLC1 w jednym miejscu |

**Przykład progów sim (D5, środek między poziomami modelu; wartości ostateczne w planie):** pasteryzator off < 1,3 kW,
run ≥ 7,5 kW (średnia minuty w pracy ok. 12,6 kW); chłodnia off < 0,2 kW, run ≥ 5,0 kW (`always`, idle bez straty);
mieszalnik off < 0,18 kW, run ≥ 3,0 kW; pakowaczka off < 0,5 kW, run ≥ 1,8 kW.

## Taryfa demo (D10) – do akceptacji

Strefy C12a, TAURON Dystrybucja, taryfa 2026 (wyciąg dla MSP): **lato 1.04–30.09** szczyt 8–11 i 20–21; **zima 1.10–31.03**
szczyt 8–11 i 17–21; pozostałe godziny pozaszczyt. Wyciąg nie podaje osobnych reguł dla weekendów (te same godziny co dzień).

| Składnik (netto) | Szczyt | Pozaszczyt | Kiedy | Źródło |
| --- | --- | --- | --- | --- |
| Energia (sprzedawca) | 0,5000 | 0,5000 | cała doba | **przykład** – do zastąpienia ceną z umowy (rząd średniej ceny rynku konkurencyjnego 2026, ok. 502 zł/MWh) |
| Dystrybucja – składnik zmienny C12a | 0,2333 | 0,1762 | strefy C12a | taryfa TD 2026 |
| Opłata jakościowa | 0,0332 | 0,0332 | cała doba | TD, od 1.02.2026 |
| Opłata OZE | 0,0073 | 0,0073 | cała doba | 7,30 zł/MWh (2026) |
| Opłata kogeneracyjna | 0,0030 | 0,0030 | cała doba | 3,00 zł/MWh (2026) |
| Opłata mocowa | 0,2194 | 0,2194 | **dni robocze 7:00–21:59** (bez świąt) | URE 2026; 2027 kwartalnie: 0,1925 / 0,2141 / 0,1984 / 0,1950 |

Wynik dla zimowego dnia roboczego (zł/kWh): 0–7 **0,7197**; 7–8 0,9391; 8–11 **0,9962**; 11–17 0,9391; 17–21 0,9962;
21–22 0,9391; 22–24 0,7197. Sobota, niedziela, święto: szczyt 0,7768, pozaszczyt 0,7197 (bez opłaty mocowej).
Uwaga: C12a jest dla mocy umownej do 40 kW – na demo bez znaczenia; dla prawdziwego zakładu grupa i ceny wynikają z umowy.
Nie liczymy: energii biernej (kara za pojemnościową / tg φ – możliwe w etapie 7), opłat stałych, VAT.

## Kryterium „gotowe, gdy” – jak sprawdzamy

Dzień kontrolny (propozycja): **środa 25.11.2026** – zima, dzień roboczy, pełna historia sim co 1 s; Finder z dwoma wgraniami
programu PLC tego dnia i epizodami RS485 (przykład braku danych).

1. **Aplikacja:** suma kosztu z `energy_state_1m` dla doby lokalnej: `sim_pasteryzator`, Finder, cała flota.
2. **Niezależna ścieżka:** zapytanie z surowych `measurements` (bez agregatów i bez usługi) – energia na godzinę lokalną → CSV,
   24 wiersze, Wh z 3 miejscami po przecinku.
3. **Ręcznie (Grzegorz):** w arkuszu kWh × cena godziny z tabeli taryfy (`SUMA.ILOCZYNÓW`). Zgodność: różnica ≤ 0,1 %.
4. **Fizyka:** energia doby zgodna z przyrostem licznika w granicy rozdzielczości (`within_resolution`), sim i Finder.
5. **Finder:** sekundy braku (`meter_error_s`, `gap_s`) tej doby widoczne; koszt zmierzony i szacunek z uzupełnieniem osobno.

## Kroki (propozycja – Claude Code ustala ostatecznie w `e4-k0-plan.md`)

k1 config: E3-O1, `config/site.yaml`, bloki `analytics`, walidator, testy (bez bazy) → k2 migracja 015: rola, tabele, funkcje
(`machine_states`, zamienniki wolnych widoków), `reviewer` → k3 usługa `analytics` (stany, kategorie, koszt, pętla, `recompute`),
testy, przebieg na `aip-test` → k4 wdrożenie na produkcję, przeliczenie historii, pomiar RAM i czasu, kontrola dnia 25.11
(CSV dla Grzegorza) → k5 Grafana „Koszty i stany”, zrzuty → k6 zamknięcie: pełne testy, `reviewer`, `etap-4.md`,
`docs/decisions.md` (pierwsza wersja: taryfa, kalendarz, progi), Word v4 (architekt).

## Poza zakresem etapu 4

Alarmy i tabela `events` (np. „bieg jałowy > 30 min” jako ostrzeżenie – etap 5); progi drgań pompy i Isolation Forest (etap 5);
koszty pompy P-101 (bez `active_power`); raporty CSV / PDF (etap 6–7); wiele zakładów (etap 7); rejestry o podwyższonej
rozdzielczości (D14).

## Pytania do Grzegorza (propozycja domyślna w nawiasie)

1. Taryfa demo: C12a Tauron 2026 + przykładowa cena energii 0,50 zł/kWh (tak) – albo dane z prawdziwej faktury znanego
   zakładu (bez nazwy klienta w repo)?
2. Koszt = zmienny netto, bez VAT i opłat stałych (tak)?
3. Zmiany I 06–14 i II 14–22 pn–pt, sobota I 06–14, przerwy jak w symulatorze, niedziela i święta poza pracą (tak)?
   Dopisać te same święta do kalendarza symulatora – od 24.12 maszyny sim stoją w święta (tak; zmienia tylko przyszłe daty)?
4. Finder (mierzy zasilanie sterownika, ok. 7 W): dwa stany – off < 3 W, run ≥ 3 W, kalendarz `always` (tak)? Opcja: obciążenie
   testowe podłączone przez licznik, żeby pokazać bieg jałowy na prawdziwych danych (zmiana sprzętowa – tylko jeśli chcesz).
5. Bieg jałowy liczony jako strata dopiero po 5 min ciągłego idle w czasie pracy (tak)?
6. Rejestry o podwyższonej rozdzielczości – odłożyć (tak)?
7. Dzień kontrolny „gotowe, gdy”: 25.11.2026 (tak)?

## Decyzje Grzegorza

(do uzupełnienia po odpowiedziach; potem dokument projektu `15-etap4-decyzje.md`)
