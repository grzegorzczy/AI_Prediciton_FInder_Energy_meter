# E5-k6 – plan: Grafana – pulpit „Alarmy” i ocena stanu na „Pompa”

Data: 2026-12-02. Podstawa:
- `e5-k5-report-review.md` (zakres k6: D11, zasada 8, K3R-U3);
- `e5-decyzje.md` D11, `e5-k0-plan.md` (wiersz k6);
- stan po k5: `events` (5 zdarzeń, 3 otwarte), `trend_daily` (88 dób), `anomaly_scores` (ok. 63 tys. minut), produkcja `fed963b`.

**Cel:** kryterium etapu widoczne na ekranie – Alarm z trendu przy drganiach poniżej 4,5 mm/s, z szacowaną liczbą dni i przedziałem.
Grafana **tylko czyta** wyniki usługi `analytics` (konto `app_reader`) – bez Grafana Alerting (D8), bez nowych tabel, bez migracji.

## 1. Nowy pulpit „Alarmy” (`aip-alarmy`)

Źródło: `events` (+ `devices` do nazwy z dopiskiem SYMULACJA). Domyślny zakres 30 dni, odświeżanie 1 min.

| Panel | Zawartość |
| --- | --- |
| Kafelki – otwarte zdarzenia | 4 kafelki według poziomu: **Alarm krytyczny** (czerwony), **Alarm** (pomarańczowy), **Ostrzeżenie** (żółty), **Informacja** (niebieski); liczba tylko kategorii `machine`. Piąty kafelek: otwarte zdarzenia **diagnostyki danych** (`data`, szary/fioletowy – inny kolor niż maszyna) |
| Otwarte – maszyna | tabela: urządzenie, poziom (tekst PL + kolor), rodzaj (PL: drgania, temperatura łożyska, trend do progu, odchylenie od stanu zdrowego), od kiedy, czas trwania, najgorsza wartość z jednostką, próg, komunikat, źródło („na żywo” / „przebieg wsteczny”) |
| Otwarte – diagnostyka danych | to samo dla `data` (PLC offline, błędy licznika, bieg jałowy, model niedostępny) – osobno, bo to tor danych, nie maszyna (D10) |
| Historia przejść | `details.transitions` rozwinięte (`jsonb_array_elements`): zdarzenie, chwila, poziom, wartość – widać np. trend: Ostrzeżenie 19.11 → Alarm 29.11 |
| Zamknięte w zakresie | zdarzenia zamknięte w zakresie pulpitu: od – do, czas trwania, najgorszy poziom i wartość, powód zamknięcia (`details.close_reason`, gdy jest) |
| Opis | panel tekstowy: znaczenie poziomów (D6), „szacowana liczba dni do przekroczenia progu” (nigdy „awaria za …”), IF potwierdza dryf, nie wyprzedza progów (K3R-U3); „przebieg wsteczny” = zdarzenie otwarte przy wdrożeniu z historii („jakby wtedy”, K0-review pkt 7) |

Zdarzenia otwarte – zawsze, niezależnie od zakresu; zamknięte i przejścia – w zakresie (`[od, do)`, jak w etapie 4).

## 2. „Pompa” – ocena stanu (D11)

| Zmiana | Szczegóły |
| --- | --- |
| **Linie progów** | drgania 1,8 / 4,5 mm/s, temperatura 70 / 85 °C – z `config/devices.yaml` (`condition`) przez generator (progi Grafany w trybie linii przerywanej, kolor żółty / czerwony); test: zmiana progu w configu zmienia pulpit. Norma w opisie panelu (`condition.norm`) |
| **Kafelek „Stan oceny”** | najwyższy poziom otwartego zdarzenia `machine` pompy (tekst + kolor) i od kiedy |
| **Kafelek „Szacowana liczba dni do przekroczenia progu 4,5 mm/s”** | z ostatniej doby `trend_daily`: „12,9 (od 11,6 do 14,1)” i data „ok. 14.12 (13.12–15.12)”; dopiski: „przedział poszerzony do minimum” (`interval_floor_applied`), „przedział domknięty do wyniku” (`interval_clamped`); przy `status ≠ ok` – powód zamiast liczby („brak trendu: …”) |
| **Wykres „Trend drgań do progu”** | punkty: mediana dobowa (`day_median`, tylko doby pracy); linia: dopasowanie (`fitted`); **prognoza** od ostatniej doby do progu 4,5 mm/s z **pasem 80 %**: dwie krzywe wykładnicze z dopasowania kończące się na progu w dniu dolnej i górnej granicy, wypełnienie między nimi (ten sam model co `trend.py`: ln liniowo); progi 1,8 / 4,5 jako linie. Oś: 14 dób wstecz + do dnia górnej granicy |
| **Wykres „Szacowana liczba dni – historia”** | `days_to_target` z pasem `days_lower`–`days_upper` dla każdej doby, linie 30 dni (Ostrzeżenie) i 14 dni (Alarm) – widać, kiedy przedział przeciął progi (19.11, 29.11) |
| **Wykres „Odchylenie od stanu zdrowego (Isolation Forest)”** | wynik minutowy z `anomaly_scores` w kroku wykresu i próg modelu; słupki dobowe: odsetek minut poza progiem. Opis: „IF potwierdza dryf, nie wyprzedza progów; nie ekstrapoluje zmiany jednej cechy” (K3R-U3, sekcja 7 raportu k4) |
| Opis pulpitu | usunięte „bez prognozy – etap 5”; nazwa pozostaje „Pompa” (urządzenie ze zmiennej, w tytułach paneli `$pump` → „Pompa P-101”) |

Istniejące panele „Pompy” zostają bez zmian treści (tylko progi na drganiach i temperaturze).

## 3. Pliki

| Plik | Zmiana |
| --- | --- |
| `grafana/generate.py` | `alarms()`, rozszerzenie `pump()`, link „Alarmy” w nawigacji (9 linków), słowniki poziomów i rodzajów (PL) w jednym miejscu |
| `grafana/dashboards/alarmy.json` (nowy), `pompa.json` + pozostałe 7 (tylko link nawigacji) | wynik generatora (`--check` w testach) |
| `tests/grafana/test_grafana_alarms.py` (nowy) | sekcja 4 |
| `tests/grafana/test_grafana_generator.py`, `test_grafana_provisioning.py`, `test_grafana_panels.py` | lista pulpitów (+ `aip-alarmy`), 9 linków |
| `docs/grafana.md` | opis „Alarmy” i nowych paneli „Pompy”, znaczenie poziomów, zasada 8 |

Bez zmian: usługi, config, schemat bazy, `docker-compose.yml` (Grafana 512 MiB).

## 4. Testy (`aip-test`)

**Generator (bez bazy):**
- progi na pulpicie = `condition` z configu (podmiana configu w teście → inne linie);
- zasada 8: w JSON wszystkich pulpitów brak „awari”, „przewid”, „failure”, „predict”; jest „szacowana liczba dni do przekroczenia progu” i „odchylenie od stanu zdrowego”;
- „Alarmy” czyta tylko `events` / `devices`, „Pompa” – dodatkowo `trend_daily`, `anomaly_scores`, `pump_1m_calc`; żadnego `measurements`;
- kategorie `machine` i `data` w osobnych panelach; mapowanie każdej wartości `severity` i `kind` z CHECK migracji 019 (test czyta listy z migracji – nowy rodzaj bez tłumaczenia = błąd testu).

**Panele przez API Grafany (konto `app_reader`):** dane testowe wpisane SQL-em do `events`, `trend_daily`, `anomaly_scores`, `anomaly_models`:
- zdarzenia: otwarte i zamknięte, `machine` i `data`, `live` i `replay`, każdy poziom; przejścia (trend: Ostrzeżenie → Alarm); zamknięte przed zakresem nie wchodzą, otwarte sprzed zakresu wchodzą;
- trend: doba z `interval_floor_applied`, doba z `interval_clamped`, doba z `days_upper` = NULL (górna granica bez końca, W1 review k3 – kafelek „ponad …” i pas bez nieskończoności), doba `status ≠ ok` z powodem; prognoza kończy się na progu w dniu dolnej / górnej granicy (± 1 h);
- IF: wynik i próg w kroku wykresu, odsetek dobowy = ręczne przeliczenie;
- każde zapytanie < 1 s (jak „Koszty i stany”); zakresy 24 h, 7 d, 30 d, 90 d.

Potem `tests/grafana` w całości (generator `--check`, provisioning) i reviewer (Grafana + testy).

## 5. Wdrożenie i sprawdzenie na produkcji

Bez restartu kontenerów: `git pull --ff-only` na IPC; pulpity z `./grafana/dashboards` (montowane tylko do odczytu) Grafana wczytuje sama co 30 s.
1. `prod_panels.py` – każdy panel wszystkich pulpitów na produkcji (15 min, 6 h, 24 h, 7 d), 0 błędów, czasy;
2. odczyt paneli „Alarmy” i „Pompa” vs baza: 3 otwarte zdarzenia (drgania – Ostrzeżenie, trend – Alarm, IF – Informacja), 2 zamknięte `plc_offline`, kafelek dni = ostatnia doba `trend_daily`;
3. `memory.peak` Grafany po zrzutach Grzegorza (limit 512 MiB, szczyt etapu 4 – 373 MiB; kryterium ≤ 80 %).

**Zrzuty Grzegorza** (`docs/images/etap5/`, po Ctrl+F5):
- „Alarmy”, 30 dni – całość (kafelki, otwarte maszyna / dane, historia przejść);
- „Pompa”, 7 dni – kafelki „Stan oceny” i „Szacowana liczba dni”, drgania z liniami progów (**Alarm z trendu przy drganiach < 4,5 mm/s – kryterium, pkt 2**);
- „Pompa” – „Trend drgań do progu” z pasem i „Szacowana liczba dni – historia”;
- „Pompa”, 90 dni – „Odchylenie od stanu zdrowego”.

## 6. Pytania do review

1. **Wynik IF na wykresie:** surowy `score` jest ujemny i „niżej = dalej od stanu zdrowego” – nieintuicyjne. Propozycja: rysować **odchylenie = próg − wynik** (0 = próg, powyżej 0 = poza progiem), z opisem; surowe liczby zostają w tabeli bazy. Alternatywa: surowy wynik z odwróconą osią.
2. **Pas prognozy:** bootstrap daje przedział **liczby dni**, nie krzywej. Propozycja z sekcji 2: dwie krzywe od ostatniego dopasowania do progu w dniu dolnej i górnej granicy. Uczciwie opisane w panelu („pas z przedziału dni, nie z rozrzutu pomiarów”).
3. **Zakres „Alarmów”:** domyślnie 30 dni (otwarte zawsze). Czy chcesz 90 dni, żeby od razu było widać Ostrzeżenie z drgań od 20.10 w historii przejść? (otwarte i tak są na górze).

Czekam na review i „ok”.
