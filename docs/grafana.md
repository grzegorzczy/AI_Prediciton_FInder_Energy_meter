# Grafana: ściąga dla użytkownika i opis dashboardów

Grafana pokazuje dane, które zbieramy z PLC i licznika Finder 7M.24. Działa lokalnie (bez internetu), w sieci biurowej pod adresem
**`http://192.168.0.215:3000`** (HTTP, bez szyfrowania: ruch i hasło idą jawnie po sieci lokalnej; szyfrowanie dojdzie w etapie 7).

## Jak się zalogować

1. Otwórz `http://192.168.0.215:3000` w przeglądarce na laptopie (ta sama sieć co komputer przemysłowy).
2. Użytkownik i hasło administratora to `GF_SECURITY_ADMIN_USER` i `GF_SECURITY_ADMIN_PASSWORD` z pliku `.env` (kopia na laptopie; plik nie trafia do repozytorium).
3. **Hasła nie zmieniamy w interfejsie**: źródłem jest `.env`, a wartość z `.env` działa tylko przy pierwszym utworzeniu bazy Grafany.
4. Brak dostępu anonimowego i rejestracji. Strona startowa to „Przegląd”.

## Gdzie co jest (folder „AI Predykcja”)

| Dashboard | Do czego służy | Odświeżanie |
| --- | --- | --- |
| **Przegląd** | stan PLC i licznika, moc teraz, zużycie dziś i wczoraj, moc maksymalna dziś, cos φ, pokrycie danych, wiek ostatniego odczytu, epizody błędu licznika | 30 s |
| **Licznik na żywo** | U, I, P, Q i PF jako wykresy i kafelki, tabela min/maks./średnia w oknie; S, f, THD, kąt U–I i temperatura licznika w wierszu „Jakość zasilania i diagnostyka licznika” (domyślnie zwinięty – kliknij tytuł; wielkości tylko licznika prawdziwego, E4-k6) | 5 s, domyślnie ostatnie 15 min |
| **Jakość energii** | napięcie z pasmem orientacyjnym, minuty poza pasmem, histogram napięcia, odchyłka częstotliwości, współczynnik mocy PF z serią cos φ, stosunek Q/P, THD napięcia i prądu, kąt U–I (mapa v2) | ręczne |
| **Energia i profil** | zużycie na minutę, godzinę i dobę z pokryciem, profil godzina × dzień tygodnia, porównania (doba i tydzień wcześniej), moc bazowa, kontrola z licznikiem wzorcowym; panele dobowe i profil mają własny zakres czasu (ostatnie 14 i 28 dni) | ręczne |
| **Stan i diagnostyka** | oś stanów łącza z PLC i licznika, kody błędów komunikacji, liczniki błędów, wiek danych, sekundy bez pomiaru, wiersze na minutę, temperatura i czas pracy licznika (mapa v2) | ręczne |
| **Flota**, **Pompa** | wszystkie liczniki naraz (real i SYMULACJA); stan pompy, drgania z minut pracy (etap 3); na „Pompie” od etapu 5: **linie progów** drgań i temperatury, kafelki „Stan oceny” i „Szacowana liczba dni do przekroczenia progu”, trend drgań do progu z pasem, historia szacowanej liczby dni, odchylenie od stanu zdrowego (Isolation Forest) | 30 s / 1 min |
| **Koszty i stany** (etap 4) | koszt zmienny energii netto dziś / wczoraj / 7 dób / miesiąc (doby lokalne), rozbicie na urządzenia, strefy, zmiany i składniki ceny, oś stanów maszyn (praca, bieg jałowy, strata, wyłączona, brak danych – szary), postoje w biegu jałowym, pobór poza pracą i moc bazowa, błędy licznika z linią 1 % (E2-PLC1), status cennika i kalendarza dni wolnych; wybór wielu liczników („All” = flota real + symulacja) | 1 min, domyślnie dziś |
| **Alarmy** (etap 5) | zdarzenia oceny stanu maszyn i diagnostyki danych: kafelki otwartych zdarzeń wg poziomu, tabele otwartych (maszyna / dane osobno), historia przejść poziomów, zdarzenia zamknięte, **okna danych w zakresie** (`data_windows`: rodzaj po polsku, np. „wymiana łożyska (symulacja)”, i czy wyłączone z oceny – E5-k7a) | 1 min, domyślnie 90 dni |

U góry każdego dashboardu: wybór licznika (**Licznik**; kolejne liczniki z etapu 3 pojawią się tam same), linki do pozostałych dashboardów (zachowują czas i licznik)
oraz zakres czasu. Pionowe oznaczenia na wykresach to **okna testów i przerw** (restart, zanik zasilania, testy, wdrożenia); najechanie kursorem pokazuje opis.

**Odczyt oceny stanu (E5-k7a):**
- **„Stan oceny”** podaje datę **obecnego poziomu** i w nawiasie początek zdarzenia, np. „Alarm: Trend drgań do progu od doby
  29.11.2026 (zdarzenie od doby 19.11.2026)”. Zdarzenie eskaluje w miejscu (Ostrzeżenie → Alarm), więc data otwarcia to nie
  chwila obecnego poziomu. Przy jednym przejściu – sama data, jak wcześniej.
- **„Trend drgań z minut pracy (ostatnie 90 dni)”** i **„Szacowana liczba dni … – historia”** mają własną oś czasu z danych:
  zawsze 90 dni od teraz, niezależnie od zakresu pulpitu, także po zaznaczeniu fragmentu wykresu myszą (wtedy Grafana pomija
  „czas względny” panelu – stąd zmiana).
- Panele z osią X z danych (trend 90 dni, historia liczby dni, prognoza) nie pokazują okien danych; okna widać w tabeli
  „Okna danych w zakresie” na pulpicie „Alarmy” i na wykresach czasu „Pompy” (K7aR-U3).
- **„Wiersze na minutę w bazie”** (Stan i diagnostyka) liczy surowe pomiary, więc działa tylko dla zakresów do 24 h; przy
  dłuższym pokazuje „Panel tylko dla zakresów do 24 h – wybierz krótszy zakres”.
- **Panele stanu** (osie: łącze z PLC, stan licznika, kod błędu, świeżość danych, stany maszyn; kafelki „Stan licznika”
  i „Stan PLC” na „Przeglądzie”): wartość spoza mapowania jest **czerwona** z opisem „wartość nieznana” (kod błędu licznika:
  „kod nieznany”, np. „166 kod nieznany”), nigdy w kolorze „brak błędu” (E5-k7b, K7aV-U1). Legenda osi pokazuje tylko
  wartości obecne w zakresie, więc „wartość nieznana” pojawia się w niej dopiero wtedy, gdy taka wartość wystąpi.
- **„Odchylenie od stanu zdrowego”**: pusta siatka = brak minut pracy w zakresie (postój), nie błąd.
- **„Wiek ostatniego odczytu”**: pomarańczowy od 10 s, czerwony od 60 s; brak odczytu od ponad 1 h – czerwony napis.

## Co znaczą kolory i stany

| Kolor | Stan |
| --- | --- |
| zielony | OK: PLC działa / licznik działa |
| czerwony | błąd: PLC offline, błąd komunikacji z licznikiem, **„Brak danych z PLC”** |
| pomarańczowy | licznik nie ma danych po starcie PLC lub nie ma świeżego statusu |
| fioletowy | błąd konfiguracji: zła wersja mapy rejestrów lub inny licznik niż w `config/devices.yaml` |
| szary „Brak danych” | luka w danych: collector zatrzymany, zanik zasilania, awaria zapisu |

**Poziomy zdarzeń** (pulpity „Alarmy” i „Pompa”, etap 5, D6): **Informacja** (niebieski) – odchylenie od stanu zdrowego
(Isolation Forest) przez co najmniej 60 min pracy; **Ostrzeżenie** (żółty) – drgania ≥ 1,8 mm/s (mediana 15 min pracy), temperatura
łożyska ≥ 70 °C albo górna granica szacowanej liczby dni ≤ 30; **Alarm** (pomarańczowy) – dolna granica szacowanej liczby dni
do przekroczenia progu ≤ 14; **Alarm krytyczny** (czerwony) – drgania ≥ 4,5 mm/s albo temperatura ≥ 85 °C. Progi z `config/devices.yaml`
(blok `condition`). Zdarzenia **diagnostyki danych** (PLC offline, błędy licznika, bieg jałowy w pracy, brak modelu) mają dopisek
„(dane)” i są **fioletowe** – to stan toru danych, nie maszyny. Źródło „przebieg wsteczny” – zdarzenie otwarte
z historii przy wdrożeniu oceny stanu, z datą „jakby wtedy”; „na żywo” – otwarte przez pętlę usługi. Kafelki liczby otwartych
zdarzeń: 0 – zielony, więcej – kolor poziomu (diagnostyka danych – fioletowy).

**Szacowana liczba dni do przekroczenia progu** (zasada 8) to szacunek z trendu drgań z przedziałem 80 %, nie zapowiedź uszkodzenia.
Pas na wykresie „Trend drgań do progu” pochodzi z przedziału liczby dni (dwie krzywe dochodzą do progu w dniu dolnej i górnej granicy),
nie z rozrzutu pomiarów. Oś X tego wykresu to daty od początku okna dopasowania do dnia górnej granicy (najwyżej 60 dni naprzód),
niezależnie od zakresu pulpitu. **Odchylenie od stanu zdrowego** = próg modelu − wynik Isolation Forest (0 = próg, powyżej 0 = poza progiem);
potwierdza dryf wielu cech, ale nie wyprzedza progów; postoje przerywają linię.

Pełna lista kodów i komunikatów: `docs/status-codes.md` (dashboardy biorą je z tego pliku). **„Brak danych z PLC”** pokazuje kafelek stanu licznika, gdy łącze z PLC
nie działa (`link_status` inne niż 0) albo ostatni wpis o łączu jest starszy niż 10 sekund; wtedy stan licznika jest nieznany, a nie „dobry”.

**Pokrycie** to część czasu, w której mamy pomiar mocy (liczba próbek × okres próbkowania / długość okna). 100% = bez luk. Przy pokryciu poniżej 100% energia z pomiarów
jest **dolną granicą** (luk nie wypełniamy): dlatego obok jest „szacunek pełnej doby” (energia / pokrycie, tylko gdy pokrycie ≥ 50%) oraz przyrost licznika wzorcowego.
Licznik zmienia stan co 100 Wh, więc przy obciążeniu rzędu kilku watów przyrost dobowy to 1–2 kroki i porównanie procentowe nie ma sensu: główną miarą zgodności jest kolumna
„W granicach rozdzielczości” (różnica nie większa niż jeden krok licznika), a odchyłka procentowa pojawia się dopiero przy przyroście co najmniej 5 kroków.
Bieżąca minuta, godzina i doba mają pokrycie poniżej 100% z natury (jeszcze trwają).

Wykresy nie łączą punktów przez luki: przerwa w linii oznacza brak danych, a nie zero.

**Profil godzina × dzień tygodnia** pokazuje średnią moc jako procent największej średniej mocy w profilu (100% = wartość z kafelka „Maks. średnia moc profilu” obok); wszystkie komórki mają jedną skalę
kolorów od zielonego (mało) przez żółty do czerwonego, a pusta komórka bez koloru to brak danych. **Bieżąca minuta, godzina i doba** mają na wykresach pokrycie liczone względem upłyniętej części okna i oznaczone
pomarańczowo, żeby brak końcówki nie wyglądał na awarię. **Epizody błędu licznika dziś** to liczba przejść `meter_status` z 0 na wartość ≠ 0 w bazie od północy; licznik `meter_error_count` z PLC zeruje się przy restarcie PLC,
więc nie musi się z nią zgadzać.

## Progi i stałe (zmienne dashboardu)

Progi są zmiennymi u góry dashboardów, więc zmieniasz je bez edycji zapytań (wpisz wartość w polu i naciśnij Enter). Domyślne wartości są w jednym miejscu: `grafana/generate.py` (słownik `DEFAULTS`).

| Zmienna | Domyślnie | Gdzie | Znaczenie |
| --- | --- | --- | --- |
| Napięcie znamionowe [V] | 230 | Jakość energii | środek pasma napięcia |
| Pasmo napięcia [± %] | 10 | Jakość energii | **orientacyjne** (230 V ±10% to 207–253 V); to nie jest ocena zgodności z normą |
| Częstotliwość znamionowa [Hz] | 50 | Jakość energii | punkt odniesienia odchyłki |
| Pasmo częstotliwości [± Hz] | 0,2 | Jakość energii | orientacyjne pasmo odchyłki |
| Dane uznane za stare po [s] | 10 | Przegląd, Stan i diagnostyka | próg kafelka „Brak danych”, luk na osi stanów |

**Zmiany w interfejsie nie są trwałe.** Dashboardy są plikami w repozytorium (`grafana/dashboards/*.json`, generowane przez `grafana/generate.py`). Edycja w interfejsie jest dozwolona do prób,
ale po restarcie Grafany lub zmianie pliku wraca wersja z repozytorium. Trwałą zmianę wprowadza się w `grafana/generate.py`, uruchamia `python grafana/generate.py` i commituje oba pliki.
Generator czyta `config/devices.yaml` (liczba liczników – wysokość tabeli „Liczniki floty”; skale osi pompy z modelu – E3-k8), więc
po zmianie urządzeń w configu dashboardy trzeba przegenerować (test `--check` to wyłapie). Wymaga PyYAML (`pip install pyyaml`);
bez niego uruchamiaj go w obrazie testów: `docker run --rm -v "$PWD":/repo -w /repo -u "$(id -u):$(id -g)" aip-pytest:local python grafana/generate.py`.

## Wielkości (definicje)

- **Moc czynna P [W]**: faktycznie pobierana moc; z niej liczymy energię. **Moc bierna Q [var]** i **pozorna S [VA] = U × I**. **cos φ / PF = P / S**.
- **Energia z całki mocy [Wh]** = suma mocy czynnej z obecnych próbek × okres próbkowania (1 s) / 3600.
- **Moc bazowa [W]**: 5. percentyl średniej minutowej mocy czynnej w godzinach lokalnych 00:00–05:00 w danej dobie (obciążenie tła).
- **Minuty poza pasmem**: liczba minut, w których minimum lub maksimum napięcia wyszło poza pasmo orientacyjne.
- **Epizod błędu licznika**: przejście `meter_status` z 0 na wartość inną niż 0. Brak danych z powodu awarii PLC nie jest błędem licznika.
- Doba w tabelach to doba lokalna (`Europe/Warsaw`; przy zmianie czasu ma 23 lub 25 godzin).

## Dla administratora

- Źródło danych: PostgreSQL/TimescaleDB jako rola **`app_reader`** (tylko odczyt, limit czasu zapytania 10 s, pula 5 + 2 połączenia). Zapis przez Grafanę jest niemożliwy (testowane).
- Zapytania dla długich zakresów czytają agregaty (`energy_1m`, `energy_1h`) i widoki, nie surową tabelę. Przyrost licznika w panelach minutowych liczą zapytania sami (dawny widok `energy_1m_calc` na roku danych trwał kilkanaście sekund; od E4-k6 zastąpiony funkcją `energy_1m_calc_range`, patrz `docs/data-model.md`).
- Okna testów i przerw: tabela `data_windows` (migracja `004`); nowe okno dopisuje się nową migracją.
- Kontrola paneli na produkcji: `python3 tests/grafana/prod_panels.py` (z katalogu repo na IPC) – wykonuje zapytania wszystkich
  paneli jak Grafana; wynik: liczba zapytań, błędów i ostrzeżeń „panel bez wierszy”. Panele puste z natury (np. zdarzenia
  zamknięte w zakresie, postoje, panele tylko do 24 h, agregaty godzinowe przy zakresie < 1 h) są na liście wyjątków z powodem.
- Kopie zapasowe i odtwarzanie: etap 7. Wersja obrazu i operacje: `docs/ops/jumo-ipc-setup.md`.
