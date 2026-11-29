# Etap 4 – Analityka energii: decyzje (architekt + Grzegorz)

Data: 2026-11-29. Status: **DECYZJE PRZYJĘTE** (odpowiedzi Grzegorza 29.11.2026 18:33 – sekcja na końcu). Zastępuje
`e4-decyzje-szkic.md`. Claude Code pisze na tej podstawie `e4-k0-plan.md` (plan etapu z listą kroków). Dokument projektu:
`15-etap4-decyzje.md`. Etap 3 zakończony 29.11.2026 (`86ffdd2`).

## Co mówi plan (docs/plan.md)

- **Co powstaje:** stany off / idle / run, koszty wg taryfy, zmiany, pobór poza pracą.
- **Gotowe, gdy:** koszt jednego dnia zgadza się z ręcznym wyliczeniem (sekcja „Kryterium”).
- **Architektura (bez zmian):** nowa usługa `services/analytics` (Python 3.12, kontener `aip-analytics`, `mem_limit`) czyta bazę
  i zapisuje wyniki do własnych tabel; Grafana i czat (etap 6) tylko czytają. Dane urządzeń w `config/devices.yaml`.
- **Otwarte kwestie przypisane do etapu 4:** E2-PLC1 (brak danych), E3-O1 (walidacja configu), K6-U4 (wolne widoki
  `energy_1m_calc`, `reactive_1h_calc`), rejestry Findera o podwyższonej rozdzielczości (D14: odłożone).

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

| Id | Temat | Decyzja | Dlaczego |
| --- | --- | --- | --- |
| D1 | Źródło energii do kosztów | **Całka mocy czynnej z `energy_1m`** (`active_power_sum × poll_interval_s / 3600`) na minutę. Stan licznika (100 Wh) tylko jako kontrola dobowa (`energy_daily_check.within_resolution`). Tylko `active_power` – nigdy P = U·I | Strefy taryfy i zmiany potrzebują minut/godzin; licznik 100 Wh przy 7 W zmienia stan co ok. 14 h. Bez U·I nie ma ryzyka pomylenia liczników 1- i 3-fazowych (`devices.meta.phases`) |
| D2 | Ziarno i miejsce wyników | **Jedna tabela faktów `energy_state_1m`** (hypertable): urządzenie × minuta → stan, kategoria czasu, zmiana, strefa taryfy, pokrycie, `meter_error_s`, `gap_s`, energia Wh, cena zł/kWh (suma i składniki albo odnośnik do wersji), flaga `price_provisional`, koszt zł, wersja progów i taryfy. Wszystkie KPI = `GROUP BY` na tej tabeli. Przedziały stanów (`machine_states`) jako **funkcja SQL** nad tą tabelą, nie osobna tabela (zmiana w `docs/data-model.md`) | Przerwy zaczynają się o :30, strefy w pełnych godzinach – minuta obsługuje oba. Ok. 7 200 wierszy/dobę (5 liczników) – pomijalne. Jedno źródło prawdy, proste zapytania dla Grafany, czatu i ręcznego sprawdzenia |
| D3 | Jak liczy usługa | Przyrostowo co 60 s: minuty starsze niż 2 min, ponowne przeliczenie ostatnich **2 h** (spóźnione dane), zapis idempotentny (upsert po `device_id, bucket`). Pierwszy start liczy całą historię (sim od 14.11, Finder od 23.11). CLI `recompute --from --to` po zmianie progów lub stawek; zmiana configu nie przelicza historii sama (WARNING w logu) | 2 h pokrywa kolejkę brokera (ok. 64 min). Cena zapisana w wierszu = historia kosztów nie zmienia się po zmianie cennika, chyba że świadomie przeliczymy |
| D4 | Stany | `off` / `idle` / `run` / `no_data`. Średnia mocy z obecnych próbek minuty wobec progów urządzenia `off_below_w`, `run_above_w` (idle pomiędzy). **Najpierw bez histerezy i bez minimalnego czasu**; raport podaje liczbę zmian stanu na dobę z historii 14 dni – histereza tylko, gdy dane pokażą migotanie | Średnia minutowa wygładza cykle sekundowe (termostat pasteryzatora 60 s). Prościej i łatwiej wyjaśnić |
| D5 | Progi | Blok `analytics` przy urządzeniu w `config/devices.yaml` (`calendar: shifts \| always`, `off_below_w`, `run_above_w`, `idle_waste_after_min`) – **każde urządzenie, także Finder, ustawiane tak samo jak w prawdziwym zakładzie**; zmiana = edycja configu + restart `analytics` (+ `recompute` dla historii). Liczniki sim: środek między poziomami mocy modelu (przykład niżej). **Finder:** `calendar: always`, `off_below_w: 3`, `run_above_w: 3` (bez pasma idle). Pompa P-101 poza etapem (bez `active_power`, K0-D9) | Progi sim wynikają z parametrów symulacji (nie zgadujemy faktów sprzętowych). Finder mierzy zasilanie sterownika (ok. 7 W, stale włączony) – nie ma tu biegu jałowego; przy prawdziwej maszynie (etap 7) wpisujemy jej progi |
| D6 | Kalendarz zakładu | Nowy plik **`config/site.yaml`** (dane zakładu, nie urządzeń): zmiany I 06–14 i II 14–22 pn–pt, sobota I 06–14; przerwy 10:00/15 min, 13:30/30 min, 18:00/15 min; niedziela i dni ustawowo wolne = poza pracą; taryfy (D8, D10). Każda minuta: `work` / `break` / `off_hours` + nazwa zmiany. Dni wolne 2026–2027 jako lista dat, sprawdzana testem z niezależnym źródłem. **Te same dni wolne dopisujemy do kalendarza symulatora** (zmienia tylko daty przyszłe, od 24.12.2026; historia bez zmian). Kalendarz symulatora zostaje osobnym parametrem symulacji | W prawdziwym zakładzie nie ma symulatora, a kalendarz pracy należy do zakładu. Wspólne święta = maszyny sim nie pracują w Boże Narodzenie |
| D7 | Bieg jałowy i pobór poza pracą | **Bieg jałowy** = maszyna włączona (silniki, grzanie, sterowanie), ale nie produkuje: pusta taśma, pakowaczka czeka na produkt, mieszalnik kręci między wsadami. **Strata:** `idle` w czasie `work` w ciągu dłuższym niż `idle_waste_after_min` (5 min, ustawiane na maszynę); krótsze = przerwa technologiczna (pauza mieszalnika 2 min). Idle w przerwach – osobna pozycja. Urządzenia `always` (chłodnia) – idle nie jest stratą. **Pobór poza pracą:** energia i koszt w `off_hours` urządzeń `shifts`, z podziałem `off` (czuwanie) i `idle`/`run` („zostawione po zmianie”). **Moc bazowa:** mediana mocy w `off_hours` | Oddziela normalny proces od strat i daje kwotę w zł. Granica 5 min nie wynika z normy – to ustawienie zakładu (jak granica mikroprzestoju w OEE) |
| D8 | Model taryfy | Taryfa = lista **składników** (energia, dystrybucja zmienna, jakościowa, OZE, kogeneracyjna, mocowa), każdy z własnym harmonogramem (miesiące × typ dnia × godziny) i **własnymi wersjami stawek** (`valid_from`, opcjonalnie `valid_to`, flaga `provisional`, źródło). Cena minuty = suma składników. Granice stref tylko w pełnych godzinach lokalnych (walidacja). Typ dnia: roboczy (pn–pt bez świąt) / sobota / niedziela-święto. Tabela `tariffs` = odbicie configu (synchronizuje `analytics` przy starcie); starych wersji nie edytujemy – dopisujemy nowe | Prawdziwe stawki zmieniają się w różnych terminach: jakościowa od 1.02.2026, mocowa co kwartał od 2027, strefy C22a różne w różnych miesiącach – model musi to unieść bez zmiany kodu |
| D9 | Co wchodzi do kosztu | **Koszt zmienny netto** (zł/kWh × kWh): bez VAT i bez opłat stałych (opłata handlowa, składnik stały stawki sieciowej, abonamentowa, przejściowa). Etykieta wszędzie: „koszt zmienny energii netto” | Firma odlicza VAT; opłat stałych nie da się przypisać do minuty i maszyny, a bieg jałowy ich nie zmienia |
| D10 | Stawki | **Rzeczywiste stawki 2026** dla zakładu we Wrocławiu (TAURON) – sekcja „Taryfa 2026” | Decyzja Grzegorza: realne stawki |
| D11 | `data_windows` w etapie 4 | Okna `exclude_from_analytics` tylko opisują przyczynę braku danych (np. „wdrożenie”); **obecnych próbek nie usuwamy** z kosztów | Energia zużyta w czasie wdrożenia jest prawdziwa. Wykluczenia mają znaczenie w etapie 5 (dane do nauki modelu) |
| D12 | Czas | UTC w bazie; doba, zmiany i strefy w `Europe/Warsaw` z czasem letnim (doba 23 / 25 h); minuta należy do strefy wg lokalnego czasu jej początku. Testy syntetyczne: 29.03.2026, 25.10.2026, święto w dzień roboczy (11.11), zmiany stawek (1.02.2026, 1.01.2027, 1.04.2027) | Przesunięcie Polski jest pełnogodzinne, więc godziny UTC pokrywają się z lokalnymi; w danych historycznych tych dni nie ma |
| D13 | Baza, porządki, zasoby | Rola **`app_analytics`** (SELECT na pomiarach, agregatach, `devices`, `data_windows`; zapis tylko do tabel analityki – nie do `measurements`); `app_reader` SELECT na nowych tabelach. `energy_state_1m`: kompresja po 14 dniach, retencja 1 rok, dobowe podsumowanie bez limitu. **E3-O1** (walidacja głównej sekcji `devices.yaml` i nowych sekcji, `ConfigError`, usługa nie startuje z błędnym configiem) – pierwszy krok. **K6-U4:** wolne widoki → funkcje z zakresem czasu; stare widoki usuwamy w zamknięciu etapu po sprawdzeniu, że nic ich nie używa. `aip-analytics` 128 MiB (bez pandas, chyba że plan uzasadni – wtedy 192 MiB), zużycie zmierzone | Najmniejsze uprawnienia: analityka nie zepsuje danych źródłowych. Błąd ceny lub godziny strefy w configu dałby cichy błąd kosztów |
| D14 | Rejestry Findera o podwyższonej rozdzielczości (30462–30485) | **Odłożone** (etap 7 albo wcale) | Koszt z całki ich nie potrzebuje; zmiana PLC, mapy v3 i collectora oraz więcej ruchu na RS485 przy niezdiagnozowanym E2-PLC1 |
| D15 | Grafana | Dashboard **„Koszty i stany”**: koszt dziś / wczoraj / 7 dni / miesiąc (suma, urządzenia, strefy, zmiany, składniki), oś stanów (brak danych szary, nie czerwony), bieg jałowy (h, kWh, zł), pobór poza pracą, moc bazowa, udział braku danych Findera z linią 1 %, **status cennika** („stawki tymczasowe od …”); sim z „(SYMULACJA)”; generator `grafana/generate.py`, testy paneli na `aip-test` | Kryterium etapu, obserwacja E2-PLC1 i aktualność stawek w jednym miejscu |
| D16 | Kolejne lata (2027+) | Aplikacja działa bez internetu, więc **nowych stawek sama nie pobierze**, ale **przełącza się na nie sama w dniu `valid_from`**. Stawki znane dziś na 2027 wpisujemy od razu (sekcja „2027”). Gdy dla składnika brak stawki na dany dzień: ostatnia znana stawka z flagą `provisional`, WARNING w logu i komunikat w Grafanie; ostrzeżenie **30 dni** przed końcem znanych stawek. Po wpisaniu prawdziwych stawek – `recompute` za okres tymczasowy. Aktualizacja raz w roku (grudzień) przez commit `config/site.yaml` | Koszt nie znika 1 stycznia, a liczby oparte na niepotwierdzonych stawkach są wyraźnie oznaczone |

**Przykład progów sim (D5, środek między poziomami modelu; wartości ostateczne w planie):** pasteryzator off < 1,3 kW,
run ≥ 7,5 kW (średnia minuty w pracy ok. 12,6 kW); chłodnia off < 0,2 kW, run ≥ 5,0 kW (`always`, idle bez straty);
mieszalnik off < 0,18 kW, run ≥ 3,0 kW; pakowaczka off < 0,5 kW, run ≥ 1,8 kW.

## Taryfa 2026 (D10) – rzeczywiste stawki, Wrocław = TAURON

**Grupa C22a** (sieć nN, moc umowna > 40 kW, dwie strefy). Liczniki sim mają razem 40,5 kW mocy znamionowej, z pompą 51,5 kW –
zakład tej wielkości nie mieści się w grupach C1x (do 40 kW). Inna grupa (C21, C23) = zmiana configu.

Strefy C22a, TAURON Dystrybucja 2026 (zmienne miesięcznie; taryfa nie podaje osobnych reguł dla sobót, niedziel i świąt –
te same godziny każdego dnia):

| Miesiące | Szczyt | Pozaszczyt |
| --- | --- | --- |
| I, II, XI, XII | 8–11, 16–21 | pozostałe godziny |
| III, X | 8–11, 18–21 | pozostałe godziny |
| IV, IX | 8–11, 19–21 | pozostałe godziny |
| V–VIII | 8–11, 20–21 | pozostałe godziny |

Składniki 2026 (zł/kWh netto):

| Składnik | Szczyt | Pozaszczyt | Kiedy | Źródło |
| --- | --- | --- | --- | --- |
| Energia (sprzedawca) | 0,6935 | 0,6268 | strefy C22a | TAURON Sprzedaż, cennik „Bezpieczny Powrót – Eko Prąd plus GSC – 4 lata – dla Firm” (EE_MSPc GSC B Eko TS_O4), ceny stałe 01.07.2025–30.09.2029; strefa 1 = szczyt (wyższa cena) |
| Dystrybucja – składnik zmienny stawki sieciowej | 0,2758 | 0,1968 | strefy C22a | taryfa TD 2026, rozdz. 7; kolejność stref jak przy C12a (0,2333 szczyt / 0,1762 pozaszczyt, potwierdzone w wyciągu) |
| Opłata jakościowa | 0,0331 (1.01–31.01), **0,0332 od 1.02.2026** | jak obok | cała doba | TD pkt 7.4; zmiana od 1.02 wraz z taryfą OSP (wartość 0,0332 potwierdzona w wyciągu dla grup C1x) |
| Opłata OZE | 0,0073 | 0,0073 | cała doba | TD pkt 7.5 (7,30 zł/MWh) |
| Opłata kogeneracyjna | 0,0030 | 0,0030 | cała doba | TD pkt 7.6 (3,00 zł/MWh) |
| Opłata mocowa | 0,2194 | 0,2194 | **dni robocze 7:00–21:59** (pn–pt bez świąt) | TD pkt 7.7.1; godziny wg Informacji Prezesa URE nr 57/2025 |

**Do potwierdzenia przy wpisywaniu (k1, Claude Code w tekście taryfy):** przypisanie stref 0,2758 / 0,1968 w tabeli C22a
i stawka jakościowa C22a od 1.02.2026.

Ceny godzinowe w listopadowy dzień roboczy (dzień kontrolny 25.11.2026), zł/kWh: 0–7 **0,8671**; 7–8 1,0865; 8–11 **1,2322**;
11–16 1,0865; 16–21 1,2322; 21–22 1,0865; 22–24 0,8671. Sobota, niedziela, święto: szczyt 1,0128, pozaszczyt 0,8671
(bez opłaty mocowej). Poza kosztem zmiennym (D9): opłata handlowa 75 zł/mies., składnik stały stawki sieciowej
17,52 zł/kW/mies., VAT. Nie liczymy energii biernej (możliwe w etapie 7).

## 2027 (D16) – co już wiadomo (stan 29.11.2026)

| Składnik | 2027 | Status |
| --- | --- | --- |
| Opłata mocowa | I kw. 0,1925, II kw. 0,2141, III kw. 0,1984, IV kw. 0,1950 zł/kWh; godziny bez zmian (dni robocze 7–22) | ogłoszone przez URE (Informacje 50/2026 i 51/2026) |
| Opłata OZE | 6,40 zł/MWh | ogłoszone przez URE |
| Opłata kogeneracyjna | 3,83 zł/MWh | projekt rozporządzenia – `provisional` |
| Energia (sprzedawca) | bez zmian (cennik do 30.09.2029) | znane |
| Dystrybucja zmienna, strefy C22a, jakościowa | nieznane – URE zatwierdza taryfy zwykle w grudniu | do wpisania; do tego czasu stawki 2026 z flagą `provisional` |

## Kryterium „gotowe, gdy” – jak sprawdzamy

Dzień kontrolny: **środa 25.11.2026** (decyzja Grzegorza) – listopad, dzień roboczy, pełna historia sim co 1 s; Finder z dwoma
wgraniami programu PLC tego dnia i epizodami RS485 (przykład braku danych).

1. **Aplikacja:** suma kosztu z `energy_state_1m` dla doby lokalnej: `sim_pasteryzator`, Finder, cała flota.
2. **Niezależna ścieżka:** zapytanie z surowych `measurements` (bez agregatów i bez usługi) – energia na godzinę lokalną → CSV,
   24 wiersze, Wh z 3 miejscami po przecinku.
3. **Ręcznie (Grzegorz):** w arkuszu kWh × cena godziny z tabeli wyżej (`SUMA.ILOCZYNÓW`). Zgodność: różnica ≤ 0,1 %.
4. **Fizyka:** energia doby zgodna z przyrostem licznika w granicy rozdzielczości (`within_resolution`), sim i Finder.
5. **Finder:** sekundy braku (`meter_error_s`, `gap_s`) tej doby widoczne; koszt zmierzony i szacunek z uzupełnieniem osobno.

## Kroki (propozycja – Claude Code ustala ostatecznie w `e4-k0-plan.md`)

k1 config: E3-O1, `config/site.yaml` (kalendarz, dni wolne, taryfa 2026 + znane 2027), bloki `analytics`, święta w kalendarzu
symulatora, walidator, testy (bez bazy) → k2 migracja 015: rola, tabele, funkcje (`machine_states`, zamienniki wolnych
widoków), `reviewer` → k3 usługa `analytics` (stany, kategorie, koszt, stawki tymczasowe, pętla, `recompute`), testy, przebieg
na `aip-test` → k4 wdrożenie na produkcję, przeliczenie historii, pomiar RAM i czasu, kontrola dnia 25.11 (CSV dla Grzegorza)
→ k5 Grafana „Koszty i stany”, zrzuty → k6 zamknięcie: pełne testy, `reviewer`, `etap-4.md`, `docs/decisions.md` (pierwsza
wersja: taryfa, kalendarz, progi, procedura corocznej aktualizacji stawek), Word v4 (architekt).

## Poza zakresem etapu 4

Alarmy i tabela `events` (np. „bieg jałowy > 30 min” jako ostrzeżenie – etap 5); progi drgań pompy i Isolation Forest (etap 5);
koszty pompy P-101 (bez `active_power`); energia bierna; raporty CSV / PDF (etap 6–7); wiele zakładów (etap 7);
automatyczne pobieranie stawek z internetu (sprzeczne z pracą offline); rejestry o podwyższonej rozdzielczości (D14).

## Decyzje Grzegorza (29.11.2026, 18:33)

1. **Stawki rzeczywiste 2026**, a w 2027 aplikacja ma się dostosować → D10 (C22a TAURON, stawki ze źródeł), D16 (wersje stawek,
   przełączenie w dniu `valid_from`, znane stawki 2027 wpisane od razu, brakujące jako tymczasowe z ostrzeżeniem).
2. **Koszt zmienny netto** (bez VAT i opłat stałych) – tak, jak rozlicza się firma.
3. **Zmiany i przerwy jak w propozycji; święta poza pracą; te same święta w kalendarzu symulatora.**
4. **Finder ustawiany jak prawdziwe urządzenie** (progi w configu, do zmiany) → D5: `always`, off < 3 W, run ≥ 3 W.
   Obciążenia testowego nie podłączamy.
5. **Bieg jałowy jako strata po 5 min** ciągłego idle w czasie pracy (ustawiane na maszynę) → D7.
6. **Rejestry o podwyższonej rozdzielczości odłożone** → D14.
7. **Dzień kontrolny 25.11.2026.**
