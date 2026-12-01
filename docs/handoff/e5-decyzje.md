# Etap 5 – Anomalie i alarmy: decyzje (architekt + Grzegorz)

Data: 2026-12-01. Status: **DECYZJE PRZYJĘTE** (Grzegorz 1.12.2026 13:19: wszystkie 6 pytań – „tak”). Zastępuje `e5-decyzje-szkic.md`. Dokument projektu: `17-etap5-decyzje.md`. Etap 4 zaakceptowany 1.12.2026 (zostają
tylko: pełna doba postojów 1.12, zrzut 08c, Word v4 – nie blokują). Claude Code pisze `e5-k0-plan.md` po raporcie `e5-pomiary-wstepne.md` (pomiary danych pompy, scikit-learn, próbny trend).

## Co mówi plan (docs/plan.md)

- **Co powstaje:** progi, Isolation Forest, trend do progu, alarmy.
- **Gotowe, gdy:** alarm pojawia się **przed czerwonym progiem** na danych symulatora.
- **Zasada twarda 8:** nie „przewidywanie awarii”. Prognoza = **„szacowana liczba dni do przekroczenia progu”** z przedziałem
  niepewności. Isolation Forest = „odchylenie od stanu zdrowego”, nie diagnoza.
- **Dziedziczone z etapu 4:** brak danych ≠ zero ≠ postój; **błąd komunikacji ≠ anomalia maszyny** (E2-PLC1). Minuty bez pracy
  pompy i niepełne minuty nie wchodzą do oceny.
- Tabele z modelu danych: `anomaly_scores`, `events`.

## Fakty o pompie P-101 (model symulatora, `devices.yaml`)

11 kW, 2950 obr/min, 40 m³/h; łożysko zamontowane 4.09.2026 22:00 UTC (x = 0), degradacja 120 dni: drgania 1,1 → 7,0 mm/s
(krzywa wykładnicza, wahanie ±3 %, okres 6 h), temperatura łożyska 52 → 78 °C. Pompa pracuje tylko na zmianach (6–22 pn–pt,
6–14 sob). Przeliczenie z modelu (bez wahania):

| Wielkość | Wartość / data |
| --- | --- |
| dziś 1.12 (x = 0,73) | drgania ok. **3,5 mm/s**, łożysko ok. 63 °C |
| 1,8 mm/s przekroczone | ok. 22.10.2026 |
| 2,8 mm/s przekroczone | ok. 18.11.2026 |
| **4,5 mm/s** | **ok. 12–13.12.2026** (pierwsze przekroczenie w pracy: sob. 12.12 albo pon. 14.12) |
| 7,0 mm/s (koniec modelu) | ok. 3.01.2027 |
| łożysko 70 / 75 °C | ok. 20.12 / 29.12; 80 °C – nigdy (maks. modelu 78 °C) |

## Decyzje

| Id | Temat | Propozycja architekta | Dlaczego |
| --- | --- | --- | --- |
| D1 | Progi drgań (norma, klasa) | **ISO 10816-1 (obecnie ISO 20816-1), klasa I – maszyny do ok. 15 kW:** granice stref A/B 0,71, **B/C 1,8 (żółty – ostrzeżenie)**, **C/D 4,5 mm/s RMS (czerwony – alarm krytyczny)**. Wartości w `config/site.yaml`/`devices.yaml` przy urządzeniu (nie w kodzie) z polem `norma` | Pompa 11 kW < 15 kW, więc ISO 10816-3 (powyżej 15 kW) nie pasuje. Norma pomp ISO 10816-7 ma własne kategorie, ale jej tabel nie mamy potwierdzonych (norma płatna) – do sprawdzenia w etapie 7 dla prawdziwej pompy. Klasa I daje czytelne demo: pompa jest dziś w strefie C, czerwony ok. 12–13.12 |
| D2 | Progi temperatury łożyska | **Ostrzeżenie 70 °C, alarm 85 °C** (praktyka dla łożysk tocznych; dla prawdziwej maszyny – z DTR producenta) | Temperatura jest wskaźnikiem pomocniczym (późniejszym niż drgania); w modelu 70 °C ok. 20.12 – pokaże drugi sygnał po drganiach |
| D3 | Wejście do oceny | **Minuty pracy z `pump_1m`** (wszystkie próbki obrotów > 0), z pominięciem pierwszych 30 min po starcie (rozgrzewanie, τ 25 min); średnia minutowa. Minuty z brakiem danych nie wchodzą | Wartości z rozruchu i stygnięcia to nie stan łożyska; zgodność z E2-PLC1 |
| D4 | Trend do progu | Dobowa **mediana drgań** z minut pracy, okno **ostatnie 14 dób pracy**; model **liniowy na logarytmie** (wzrost wykładniczy – zgodny z typowym zużyciem łożyska); wynik: **„szacowana liczba dni do przekroczenia 4,5 mm/s: N (od A do B)”** – przedział 80 % z rozrzutu reszt (bootstrap). Brak wyniku („brak trendu”), gdy nachylenie ≤ 0, mniej niż 7 dób danych albo słabe dopasowanie | Wymóg zasady 8 (przedział niepewności); mediana dobowa tłumi wahanie 6 h; bez wyniku zamiast zmyślonej liczby |
| D5 | Isolation Forest | Cechy na minutę pracy: drgania, temperatura łożyska, prąd silnika, przepływ, obroty. **Nauka na okresie zdrowym: pierwsze 30 dób po montażu łożyska (5.09–4.10, drgania ≤ ok. 1,5 mm/s)**. Próg wyniku = kwantyl 99,5 % wyników z okresu nauki. Model zapisany z wersją i zakresem danych; ponowna nauka tylko ręcznie (po wymianie łożyska + 30 dób) | Okres bez wątpliwości „zdrowy”; nauka tylko na danych pompy; IF wykrywa „inaczej niż zwykle”, a próg i trend mówią „jak źle” – trzy niezależne sygnały |
| D6 | Poziomy zdarzeń | **Informacja** – IF poza progiem przez ≥ 60 min pracy; **Ostrzeżenie** – drgania ≥ 1,8 mm/s (mediana 15 min pracy) albo temp. ≥ 70 °C albo „dni do 4,5 mm/s” ≤ 30 (górna granica przedziału); **Alarm** – „dni do 4,5 mm/s” ≤ 14 (dolna granica przedziału, pesymistycznie); **Alarm krytyczny** – drgania ≥ 4,5 mm/s (mediana 15 min) albo temp. ≥ 85 °C | Kryterium etapu: alarm z trendu musi wyprzedzić przekroczenie czerwonego progu; mediana 15 min zamiast pojedynczej minuty – bez fałszywych alarmów z wahania |
| D7 | Cykl życia zdarzenia | Tabela `events`: otwarcie, aktualizacja (najgorsza wartość), zamknięcie z histerezą (wartość < 90 % progu przez 60 min pracy), bez duplikatów (jedno otwarte zdarzenie na urządzenie × rodzaj); potwierdzenie (`ack`) – etap 6/7 (Grafana tylko czyta) | Prosto i bez migotania; potwierdzanie wymaga zapisu – czat/UI później |
| D8 | Gdzie liczy | **Usługa `analytics`** (rozszerzenie, nie nowy kontener): ocena co 5 min, trend raz na dobę i po starcie; `anomaly_scores` (minuta × urządzenie), `events`. **Grafana Alerting nie** – brak kanału offline i podwójna logika | Jedno miejsce definicji i testów (jak etap 4); zasada pracy offline |
| D9 | Zasoby | `scikit-learn` w obrazie `analytics`; **limit 128 → 256 MiB** po pomiarze (import + nauka na ok. 30 tys. minut); suma limitów 2 688 → 2 816 MiB – decyzja Grzegorza po pomiarze | Budżet bez zapasu (K3R-U2) – każdy wzrost osobną decyzją |
| D10 | Zdarzenia poza pompą (diagnostyka) | Osobna kategoria **„diagnostyka danych”**, nie anomalia maszyny: PLC offline > 5 min, udział błędów licznika > 1 % doby (E2-PLC1), bieg jałowy > 30 min w czasie pracy (informacja) | Rozdział: stan maszyny ≠ stan toru danych |
| D11 | Grafana | Pulpit **„Alarmy”** (otwarte i zamknięte zdarzenia, poziom, wartość, próg, czas trwania); na „Pompa P-101” – **linie progów 1,8 / 4,5 mm/s i 70 / 85 °C** (K6-D1 z etapu 3 czekał na klasę), wykres trendu z prognozą i pasem niepewności, wynik IF. Etykiety: „szacowana liczba dni do przekroczenia progu”, „odchylenie od stanu zdrowego” | Kryterium etapu widoczne na jednym ekranie |
| D12 | Po przekroczeniu 4,5 mm/s (ok. 12–14.12) | Do decyzji później: zostawić stan krytyczny albo zasymulować **wymianę łożyska** (`bearing_installed_at` + okno `sim_reset`) – nowy cykl 120 dób | Demo zawsze aktualne; tryb przyspieszony `sim_pump_demo` do pokazów niezależnie |

## Kryterium „gotowe, gdy” – jak sprawdzamy

1. **Przebieg wsteczny (historia od 5.09):** ocena dzień po dniu „jakby wtedy” → data pierwszego Ostrzeżenia, pierwszego Alarmu
   z trendu i przekroczenia 4,5 mm/s (z modelu: ok. 12–14.12). Warunek: **Alarm (D6) wcześniej niż przekroczenie**, z liczbą dni
   wyprzedzenia; prognoza z dnia Alarmu porównana z faktyczną datą przekroczenia (czy mieści się w przedziale).
2. **Na żywo:** po wdrożeniu (ok. 5.12) Alarm z trendu aktywny, drgania < 4,5 mm/s; zrzut. Przekroczenie ok. 12–14.12 – Alarm
   krytyczny; zrzut.
3. Testy syntetyczne: brak danych / błąd komunikacji nie tworzy anomalii; brak trendu przy płaskich danych; histereza zamykania.

## Decyzje Grzegorza (1.12.2026, 13:19)

1. **Progi drgań: ISO 10816-1 (ISO 20816-1) klasa I – ostrzeżenie 1,8, alarm krytyczny 4,5 mm/s RMS** (D1). Ostrzeżenie świeci od wdrożenia; czerwony ok. 12–14.12.
2. **Temperatura łożyska: ostrzeżenie 70 °C, alarm krytyczny 85 °C** (D2).
3. **Isolation Forest uczony na pierwszych 30 dobach po montażu łożyska (5.09–4.10)** (D5).
4. **Alarm z trendu ≤ 14 dni (dolna granica przedziału), ostrzeżenie ≤ 30 dni (górna granica)** (D6).
5. **Diagnostyka danych w etapie 5:** PLC offline > 5 min, błędy licznika > 1 % doby, bieg jałowy > 30 min (D10).
6. **Po przekroczeniu 4,5 mm/s – decyzja później** (D12).

Pozostałe propozycje (D3, D4, D7, D8, D9 – limit 256 MiB po pomiarze, decyzja Grzegorza z liczbami, D11) – przyjęte razem ze szkicem.
