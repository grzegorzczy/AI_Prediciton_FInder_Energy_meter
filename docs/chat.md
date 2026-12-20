# Czat AI – okno, API, osadzenie w Grafanie (etap 6, k6)

Usługa `chat` odpowiada po polsku na pytania o energię, koszty, stany maszyn, zdarzenia, pompę i jakość danych.
Liczby zawsze pochodzą z bazy: narzędzie T1–T11 (SQL napisany przez nas, pewność **wysoka**) albo sprawdzone zapytanie
modelu do widoków `chat_*` (ścieżka SQL, pewność **średnia**). Model lokalny (Ollama) tylko wybiera narzędzie i parametry.
Czat niczego nie zapisuje poza dziennikiem `chat_log` (rola `app_chat_log`) i plikami CSV w swoim wolumenie; do PLC nie ma
żadnej drogi.

Kod: `services/chat/src/chat/` – `app.py` (HTTP), `service.py` (sesje, zadania, karta odpowiedzi), `csvstore.py`,
`links.py` („Otwórz w Grafanie”), `dbconn.py` (połączenia), `static/` (strona bez frameworka i bez CDN).

## Okno (D10)

| Część | Co pokazuje |
| --- | --- |
| Nagłówek | nazwa zakładu (`web.plant_name`), stan modelu (rozgrzewanie / gotowy / niedostępny), chmura (wyłączona – domyślnie), wiek danych („dane sprzed 12 s”), „Nowa rozmowa” |
| Rozmowa | karty odpowiedzi: tekst, tabela do 20 wierszy (reszta w CSV), zakres czasu, pewność, źródło (real / SYMULACJA), model i czas odpowiedzi, „Pokaż zapytanie” (narzędzie z parametrami albo SQL), przyciski dopytania, „Pobierz CSV”, „Otwórz w Grafanie” |
| Dół | licznik sekund i etap („Wybieram narzędzie…”, „Liczę…”, „Piszę zapytanie do bazy – to potrwa ok. 2 min.”, „Kończę poprzednie liczenie – pytanie czeka w kolejce…”) z przyciskiem „Przerwij”; przykładowe pytania (`suggestions` z `config/chat.yaml`); pole pytania i „Zapytaj” |
| Chmura | tylko przy `cloud.enabled: true`: przełącznik, wybór „Automatycznie” albo model (`cloud_choice.choices()`), panel „Limity chmury dziś” (`panel_rows()`), podgląd treści przed wysłaniem (D9) |

* Przy niepewnym urządzeniu albo okresie czat dopytuje przyciskami; przycisk kończy wywołanie bez modelu.
* Historia rozmowy żyje tylko w bieżącej karcie przeglądarki (identyfikator w `sessionStorage`); trwały ślad – `chat_log`.
* „Przerwij” kończy czekanie w oknie: odpowiedź nie jest pokazywana, wymiana nie zostaje w wątku rozmowy, a wpis
  `chat_log` dostaje dopisek „przerwane w oknie”. Zapytanie do Ollamy kończy się w tle (Ollama liczy jedno pytanie naraz).
  Pytanie przerwane, zanim przyszła jego kolej (czekało na poprzednie pytanie tej karty albo na model lokalny zajęty pytaniem
  innej karty – etap „Kończę poprzednie liczenie…”), nie trafia ani do modelu, ani do bazy; w `chat_log` zostaje wpis ze statusem `error` i powodem „przerwane przed wykonaniem” – każde pytanie ma wiersz.
  Tak samo wpis minimalny (status `error`, „błąd wewnętrzny usługi: …”) zostaje po nieoczekiwanym wyjątku w usłudze.
* „Nowa rozmowa” nie czeka na liczone pytanie: wątek czyści się, gdy to pytanie się skończy, a następne zaczyna bez historii.
* W pamięci najwyżej 200 rozmów (kart); nowa wypiera najdawniej używaną, która akurat nic nie liczy.
* Rozgrzewanie: po starcie usługa zadaje modelowi jedno pytanie z pełnym prefiksem. Do końca okno pokazuje
  „Model się uruchamia (ok. 3–4 min).” (`render.WARMING_UP`) i nie przyjmuje pytań. Po 10 min bez odpowiedzi stan
  „niedostępny” – pytania wolno zadawać, rozgrzewanie ponawia się w tle.
  Po „gotowy” – w tle, bez blokowania okna – jedno pytanie ścieżką SQL (prompt SQL), wynik odrzucony, bez bazy i `chat_log`;
  w logu usługi „prompt SQL rozgrzany po N s”. Pytanie zadane w tym czasie czeka z etapem „Kończę poprzednie liczenie…”.

## Logowanie i nagłówki

* HTTP Basic, jedno konto: `CHAT_BASIC_USER` i `CHAT_BASIC_PASSWORD` w `.env` (zasada 6). Bez nich usługa nie startuje.
  Bez logowania odpowiada tylko `/api/health` (healthcheck kontenera, sam stan modelu). Przeglądarka bez logowania (GET,
  `Accept: text/html`) dostaje 401 jako krótką stronę „Zaloguj się w osobnym oknie” z linkiem do `web.chat_url`; wywołania
  API – JSON `{"detail": "Wymagane logowanie."}`.
* `Content-Security-Policy`: wszystko tylko z własnego hosta (`'self'`), bez skryptów i stylów w treści strony,
  `frame-ancestors <web.grafana_url>` – stronę wolno osadzić w ramce wyłącznie w tej Grafanie (U4).
* Strona nie ma żadnych odwołań zewnętrznych (test: brak `http(s)://` w `static/`); działa bez internetu.
* Tekst odpowiedzi trafia na stronę wyłącznie jako tekst (`textContent`), nigdy jako HTML.

## API (dla strony; JSON)

| Metoda | Ścieżka | Opis |
| --- | --- | --- |
| GET | `/api/health` | `{"status": "ok", "model": "warming/ready/unavailable"}` – bez logowania |
| GET | `/api/status` | nagłówek okna: zakład, model, chmura, wiek danych, przykładowe pytania |
| POST | `/api/ask` | `{session_id, question, use_cloud, preview_id}` → `202 {job_id}`; 503 w czasie rozgrzewania; `use_cloud: true` tylko z `preview_id` (niżej) |
| GET | `/api/jobs/{id}?session_id=` | `running` (etap, sekundy) / `done` (karta) / `cancelled` |
| POST | `/api/jobs/{id}/cancel` | „Przerwij” |
| POST | `/api/clarify` | `{session_id, choice_id}` – przycisk dopytania; nieaktualny przycisk → 410 |
| POST | `/api/new` | „Nowa rozmowa” |
| POST | `/api/cloud/preview` | `{session_id, question, cloud_choice}` → treść, która pójdzie do chmury, model i `preview_id` (tylko przy włączonej chmurze) |
| GET | `/api/csv/{token}` | plik CSV; nieznany → 404, po terminie → 410 „plik wygasł” |

Najwyżej 4 pytania liczone naraz (wszystkie karty); dwa pytania tej samej karty liczą się po kolei. Model lokalny liczy
jedno pytanie naraz (`OLLAMA_NUM_PARALLEL=1`, review k5b) – pytanie innej karty czeka i pokazuje „Kończę poprzednie
liczenie…”.

**Do chmury tylko treść z podglądu (review k6 U5):** `/api/cloud/preview` zapisuje w rozmowie podgląd: pytanie, chwilę
„teraz”, wybór modelu i skrót SHA-256 wysyłanych bajtów (`cloud.payload_digest`) – dla wybranego modelu albo, w trybie
„Automatycznie”, dla każdego modelu z listy (treść różni się między nimi tylko poziomem myślenia). `/api/ask` z
`use_cloud: true` przyjmuje tylko `preview_id` tej rozmowy, dla tego samego pytania, najwyżej 5 min po podglądzie,
jednorazowo; treść liczy od nowa z bieżącej historii i porównuje skróty. Inaczej 409 – nic nie wychodzi i nic nie jest
liczone w limicie. Pytanie liczy się z „teraz” i wyborem modelu z podglądu (pole `cloud_choice` żądania nie ma znaczenia).
Druga linia: dostawca Gemini z okna sprawdza skrót jeszcze raz tuż przed wysłaniem (`check_payload`) – gdy historia
zmieniła się, kiedy pytanie czekało w kolejce, karta pokazuje błąd i nic nie wychodzi. Podgląd obejmuje wybór narzędzia;
gdy pytanie trafi do ścieżki SQL, do chmury idzie jeszcze opis widoków `chat_*` (bez danych) – mówi o tym notatka podglądu,
a każde wysłanie ma wiersz w `chat_log`.

**„Automatycznie” – następny model (lista „E6 k8 – po powrocie” (3)):** to samo pytanie idzie do następnego modelu z listy
po HTTP 429 (model pomijany do odnowienia limitu), po HTTP 5xx, po braku odpowiedzi w limicie czasu klienta (30 s na
operację gniazda, `cloud.py`, `DEFAULT_TIMEOUT_S`) i po połączeniu zerwanym po wysłaniu (decyzja 10.12, `decisions.md`).
Po 5xx, braku odpowiedzi i zerwaniu próba jest policzona w liczniku (żądanie
wyszło), ale model nie jest blokowany – pomijają go tylko dalsze kroki tego samego pytania (pisanie SQL), następne pytanie
znów zaczyna od pierwszego. „Przerwij” zatrzymuje przejście na następny model. Treść wyboru narzędzia dla każdego modelu
jest w podglądzie (skróty dla całej listy), każda próba ma wiersz w `chat_log` z modelem. Gdy żaden model nie odpowie –
karta z listą prób i powodów. Nie da się połączyć przed wysłaniem (sieć) albo błąd żądania lub klucza (400, 401, 403, 404,
inne 4xx, 3xx) – bez następnego modelu. Wybrany konkretny model nigdy nie przełącza.

**Log kontenera przy błędzie chmury (lista „po powrocie” (4)):** jedna linia na każde żądanie, które wyszło i skończyło się
błędem – `chmura: błąd model=… status=… czas=… s` (status: kod HTTP, „brak odpowiedzi w czasie”, „brak połączenia”,
„odpowiedź nieczytelna” itd. – stałe słowa z `cloud.LOG_STATUS`). Bez treści pytania i odpowiedzi, klucza i `cloud_payload`
(ta jest w `chat_log`). Błąd zapisu `chat_log` – tylko typ wyjątku i SQLSTATE (komunikat CHECK bazy cytuje cały wiersz).

## Konfiguracja `web` w `config/chat.yaml`

| Klucz | Znaczenie |
| --- | --- |
| `plant_name` | nazwa zakładu w nagłówku okna (**do potwierdzenia**) |
| `port` | port usługi w kontenerze (8080, D10); test pilnuje, że to ten sam port co w `CMD` Dockerfile i w `chat_url` |
| `grafana_url` | adres Grafany **z przeglądarki użytkownika** – trafia do `frame-ancestors` i do linków „Otwórz w Grafanie” |
| `chat_url` | adres czatu z przeglądarki – trafia do `<iframe>` pulpitu „Czat AI” i linku „Czat AI (osobne okno)” |
| `state_dir` | wolumen usługi: `csv/` (pliki do pobrania), `chat.lock` (jeden proces), licznik limitów chmury (k7) |
| `profiles.aip_test` | te same adresy dla aip-test (porty 13000 i 18080); wybór: `CHAT_WEB_PROFILE=aip_test` |

Adresy to tylko `http(s)://host[:port]` – bez ścieżki i bez danych logowania. Nigdy nazwa usługi Dockera (`chat`,
`grafana`): przeglądarka na laptopie jej nie rozwiąże.

## Jeden proces (decyzja 7.12)

Licznik limitów chmury i rozmowy żyją w pamięci procesu, więc usługa działa w **jednym** procesie:
`python -m chat.app --host 0.0.0.0 --port 8080 --workers 1` (Dockerfile). Inna liczba workerów:
`main` kończy się kodem 2 przed startem serwera; start innym poleceniem (`uvicorn --workers N`, `WEB_CONCURRENCY`) zatrzymuje
sprawdzenie przy starcie aplikacji; drugi proces na tym samym wolumenie zatrzymuje blokada `chat.lock`.

## Pliki CSV (D8)

* Raport T10 („Przygotuj raport CSV …”) i pełna tabela odpowiedzi („reszta w CSV”, gdy więcej niż 20 wierszy).
  Tabela odpowiedzi powstaje z surowych wierszy wyniku (narzędzia albo zapytania SQL), nie z komórek na ekranie: liczby
  bez jednostek i bez separatora tysięcy, jednostka w nagłówku kolumny („Energia [kWh]”).
* Format: separator `;`, przecinek dziesiętny, daty `dd.mm.rrrr`, czas lokalny, UTF-8 z BOM (Excel).
* Tekst zaczynający się od `=`, `+`, `-`, `@`, tabulatora albo CR dostaje na początku apostrof – arkusz pokaże go jako
  tekst i nie wykona formuły. Liczb to nie dotyczy (`-1,5` zostaje liczbą).
* Plik leży w `state_dir/csv/` pod losową nazwą (token), ważny 7 dni (`limits.csv_valid_days`); po terminie pobranie zwraca
  „plik wygasł”, a sprzątanie (przy starcie i przy każdym zapisie) usuwa plik.

## „Otwórz w Grafanie”

Link do pulpitu z tabeli rozdz. 4 planu k0 (`links.dashboard_for`): uid pulpitu, zakres odpowiedzi (`from`/`to` w ms;
„teraz” – ostatnia godzina) i urządzenie w zmiennej pulpitu, jeśli lista pulpitu je zawiera (pulpity „Jakość energii”
i „Stan i diagnostyka” – tylko licznik prawdziwy). Ścieżka SQL, dopytanie i odmowa – bez linku. Test pilnuje, że uid
i nazwy zmiennych istnieją w `grafana/dashboards/*.json`.

## Osadzenie w Grafanie (O2, U4)

* Pulpit „Czat AI” (`uid aip-czat`): notatka i panel tekstowy HTML z `<iframe src="<chat_url>/">`; w nagłówku każdego
  pulpitu linki „Czat AI” (pulpit z ramką) i „Czat AI (osobne okno)”. Generator: `grafana/generate.py`.
* Panel HTML z `<iframe>` wymaga w Grafanie `GF_PANELS_DISABLE_SANITIZE_HTML=true` – od k8 (9.12) w produkcyjnej usłudze
  `grafana` i w `grafana-chat` (aip-test). Pulpity projektu są z repo (generator); tworzyć i edytować pulpity może tylko
  konto administratora (bez rejestracji i bez dostępu anonimowego), więc HTML w panelach wstawia tylko ono.
* **Od k8 jeden zestaw pulpitów:** `CHAT_IN_PRODUCTION = True` w `grafana/generate.py` – pulpit „Czat AI” i linki w
  `grafana/dashboards/` (adresy produkcji z `web.grafana_url` / `web.chat_url`); katalog `grafana/dashboards-chat/` usunięty
  (review k6 U10). Grafana na aip-test czyta ten sam zestaw, więc jej ramka wskazuje czat produkcji.
* Logowanie w ramce: przeglądarka może nie pokazać okna logowania HTTP Basic w ramce z innego portu. Wtedy ramka pokazuje
  stronę z przyciskiem „Zaloguj się w osobnym oknie” – zalogować się tam i odświeżyć pulpit – przeglądarka pamięta logowanie do końca sesji.
  Notatka na pulpicie mówi to samo.
* Jeśli osadzenie nie działa w Grafanie 13.0.2, zostaje sam link w nagłówku (plan k0).
* **Jeden adres Grafany (review k6 U9):** `frame-ancestors` dopuszcza tylko adres z `web.grafana_url`
  (`http://jumo-ipc:3000`). Grafana otwarta innym adresem – np. `http://192.168.0.213:3000` w sieci stanowiska albo
  `http://100.102.169.119:3000` – nie pokaże czatu w ramce (przeglądarka zablokuje ramkę); link „Czat AI (osobne okno)”
  działa zawsze. Drugi adres można dopisać dopiero, gdy będzie potrzebny (decyzja przy k8).

## Nasłuch tylko na adresie Tailscale – także w produkcji (review k5b/k6, 8.12)

* Usługa czatu nasłuchuje tylko na adresie Tailscale IPC (`100.102.169.119`, nazwa `jumo-ipc`) – na aip-test (razem
  z testową Grafaną) i w produkcji od k8. Produkcyjna Grafana zostaje na swoich adresach. Z sieci stanowiska
  (`192.168.0.x`) i zakładu czatu nie widać. To świadoma decyzja:
  czat ma dostęp do danych zakładu i do chmury (gdy włączona), a jedyne logowanie to HTTP Basic po zwykłym HTTP – Tailscale
  daje szyfrowanie i listę urządzeń.
* **Świadome ograniczenie:** Grafana otwarta przez `http://192.168.0.213:3000` (sieć stanowiska) nie pokaże czatu w ramce –
  ramka wskazuje `jumo-ipc`, a `frame-ancestors` dopuszcza tylko `web.grafana_url`. Czat w ramce i „w osobnym oknie” działa
  z komputera w sieci Tailscale, przez adres `jumo-ipc`.
* Port przypięty do adresu, którego nie ma (Tailscale nie wstał przed Dockerem), nie da się otworzyć – kontener nie
  wystartuje, a restart policy **nie ponawia** takiego startu (sprawdzone 8.12 na Dockerze 25.0.4: stan `created`, 0 restartów).
  Ochrona: drop-in systemd „Docker po Tailscale” (`docs/ops/jumo-ipc-setup.md`, wpisuje Grzegorz) i siatka bez sudo –
  `docs/ops/chat-reboot-start.sh` z crontaba (`@reboot`).

## Czat nie wstał (po restarcie IPC) – instrukcja ratunkowa (k8)

1. Z laptopa w sieci Tailscale: `ssh jumo@jumo-ipc`, potem `docker ps -a --filter name=aip-chat`.
2. `Up … (healthy)` – czat działa; problem jest po stronie przeglądarki albo Tailscale (`tailscale status` na laptopie).
3. `Created` albo `Exited (…)` – sprawdź przyczynę: `docker inspect -f '{{.State.Error}}' aip-chat`. Tekst z
   „cannot assign requested address” = start nie powiódł się przez port (adres Tailscale jeszcze nie istniał; kod wyjścia
   w `docker ps` bywa stary, np. 137 – sprawdzone 9.12). Sprawdź `ip -4 addr | grep 100.102.169.119` (adres jest) i uruchom:
   `cd ~/ai-predykcja && docker compose up -d --no-deps chat`
   Po ok. 3–4 min (rozgrzewanie modelu) `curl -s http://100.102.169.119:8080/api/health` pokazuje `"model": "ready"`.
4. `Exited` z pustym `State.Error` – czat został zatrzymany celowo (`docker compose stop chat`, np. na czas wyjazdu) – nie
   uruchamiaj bez decyzji.
5. Ślad siatki z crontaba: `~/aip-chat-reboot.log`.

Model lokalny (`aip-ollama`) startuje niezależnie od Tailscale (bez portów). Zatrzymanie czatu i modelu na wyjazd:
`docker compose stop chat ollama` (pozostałe usługi bez zmian).

## T11 – szacunek zużycia do końca miesiąca (jak liczymy)

* Część już zmierzona w bieżącym miesiącu to szacunek z uzupełnieniem luk za cały okres: energia i koszt zmierzone od 1. dnia
  podzielone przez pokrycie okresu danymi (gdy pokrycie wynosi co najmniej 50 %), tak samo jak w T1.
* Przedział to suma 10. i 90. percentyla dób danego typu dnia; gdy odstająca doba przesuwa średnią poza te percentyle,
  przedział domykamy do średniej, bo inaczej szacunek leżałby poza własnym przedziałem niepewności.

## Okres „rok” (E6 po powrocie)

* Rodzaje okresu: `this_year` („w tym roku”, „od początku roku” – od 1 stycznia do teraz), `last_year` („w zeszłym / poprzednim /
  ubiegłym roku”), `year` z datą `RRRR` („w 2026”, „w 2025 roku”, „za rok 2026”). Rok w dacie albo przy miesiącu („w listopadzie
  2026 roku”) nie jest osobnym okresem. „Rok temu”, „w ciągu roku”, „rocznie” – niejednoznaczne, kod nie
  rozstrzyga; tak samo „od / do / po / przed … roku” i „w I połowie 2026”. Sama liczba po przyimku („w 2026”) jest rokiem tylko
  na końcu pytania albo przed słowem łączącym i tylko dla ostatnich 10 lat – „z 2024 pomiarów”, „za 2000 zł” to nie rok.
* Rok mieści się w limicie danych dobowych (366 dni): T1 (energia i koszt, także raport CSV dobowy), T6, T9. Narzędzia na danych
  minutowych (limit 92 dni: T2, T3, T5, T8) dopytują o krótszy okres.
* T1 i dobowy raport CSV dla roku bieżącego liczą z `energy_daily` **do ostatniej pełnej doby** (bez dzisiejszej); zakres na karcie pokazuje faktyczny
  koniec, a pod odpowiedzią jest uwaga. Porównanie z poprzednim okresem: do tego samego dnia rok wcześniej.
* **„W ostatnim roku”, „przez ostatni rok”, „ostatnie 12 miesięcy”** (decyzja 11.12) = `last_n_days` 365: T1 liczy 365 pełnych dób
  z `energy_daily` do ostatniej północy (tak samo każde „ostatnie N dni” dłuższe niż 92 dni, do 366). Pod odpowiedzią uwaga
  „bez dzisiejszej doby” oraz – gdy danych jest mniej – „Dane w bazie obejmują X z 365 dób tego okresu (od …)”.
* **„Cały rok”** bez innego okresu w pytaniu → dopytanie przyciskami: „w tym roku (od 1 stycznia)”, „w zeszłym roku”, „ostatnie
  365 dni”. **„W skali roku”** → „w tym roku (od 1 stycznia)”, „ostatnie 365 dni” – czat nie przelicza wyniku na rok. Dopytuje
  kod (`period_words.year_question`), także gdy model sam wybrał okres – tylko w narzędziach, które liczą rok (T1 bez podziału
  na godziny, T6, T9, CSV dobowy); pozostałe (limit 92 dni) dopytują o krótszy okres jak dotąd. Gdy brakuje też urządzenia –
  najpierw przyciski urządzeń, potem przyciski roku. „W całym 2026 roku”, „cały zeszły rok” mają okres. „W ostatnim roku
  kalendarzowym / obrotowym”, „od ostatniego roku” – niejednoznaczne. Porównanie „ostatnich N dni” z poprzednim okresem: tyle
  samo dób kalendarzowych wcześniej (zmiana czasu nie psuje wyrównania do dób).
* **1 stycznia** (i do 92. dnia roku) „w tym roku” idzie danymi minutowymi od północy 1 stycznia do teraz; 1 stycznia pod
  odpowiedzią jest uwaga „Rok zaczął się dziś – wynik obejmuje tylko dzisiejszą dobę…”.
* Zmiana dodaje trzy linie do stałego prefiksu promptu – wynik 17/20 i pomiary trafności wymagają nowego zbioru niewidzianego.

## Ranking dni / godzin jednego urządzenia → ścieżka SQL (E6 po powrocie)

* Pytanie o ranking dni albo godzin („Które 3 dni listopada miały najwyższy koszt energii pakowaczki?”, „Który dzień był
  najdroższy…”, „W których godzinach chłodnia zużywa najwięcej?”) nie ma narzędzia: T2 porównuje urządzenia, T1 daje tabelę bez
  wyboru. Model wybierał dla Q18 raz SQL, raz `energy_summary` (Z8). Teraz rozstrzyga kod (`intents.time_ranking`): gdy pytanie
  nazywa **dokładnie jedno** urządzenie, a model wybrał narzędzie – pytanie idzie na ścieżkę SQL (pewność „średnia”, zapytanie
  pod odpowiedzią). W `chat_log`: `tool_args.routed_from = "time_ranking"` i urządzenie (obok dotychczasowego `"ranking"`).
* Bez zmiany: model sam wybrał SQL, dopytanie albo odmowę; pytanie o wszystkie urządzenia, o kilka albo bez urządzenia; pytanie
  o chwilę maksimum („o której godzinie… najwyższa”, „którego dnia…”, „w którym dniu…”, „kiedy…” – T8 / T5); tabela „dzień po
  dniu” bez stopnia najwyższego; okres z liczbą („3 dni temu”, „ostatnie 7 dni”); wyłączona ścieżka SQL (zostaje wybór modelu).
* Reguła nie zmienia promptu, ale zmienia wynik pytań testowych (Q18 i warianty) – ocena trafności wymaga nowego zbioru
  niewidzianego.

## Test na aip-test (k6)

`tests/run-chat-k6.sh` (blokada `aip-test`, profil compose `chat`): baza z migracjami i danymi testowymi
(`tests/chat/tooldata.py`), usługa `chat` z atrapą modelu (`CHAT_LLM=fake`, scenariusz `tests/chat/fake_script.yaml`,
zegar danych `CHAT_FROZEN_NOW`), Grafana z pulpitem „Czat AI”. Adresy z laptopa: czat `http://jumo-ipc:18080`,
Grafana `http://jumo-ipc:13000`. Hasła testowe skrypt losuje przy każdym uruchomieniu i wypisuje na ekran; po Ctrl+C
sprząta wszystko (`down -v`).

Porty 18080 i 13000 są otwarte **tylko na adresie Tailscale** IPC (`100.102.169.119` – na ten adres wskazuje `jumo-ipc`),
nie w sieci stanowiska ani zakładu (`docker-compose.test.yml`: `${AIP_TEST_BIND:-100.102.169.119}:18080:8080`). Inny
adres: zmienna `AIP_TEST_BIND` przy uruchomieniu skryptu.

Testy: `tests/chat/test_app.py` (bez bazy), `tests/grafana/test_chat_dashboard.py` (bez Grafany),
`tests/chat/test_app_db.py` (**z bazą** – `tests/run-tests.sh` na aip-test).

## T7 przy przekroczonym progu i po wymianie łożyska (E6 krok 1a)

* **Próg przekroczony:** gdy otwarte jest zdarzenie `vibration` o poziomie Alarm krytyczny, T7 pisze „Próg 4,5 mm/s został
  przekroczony … – alarm krytyczny drgań jest nadal otwarty; najwyższa mediana 15 min pracy …” i nie podaje liczby dni – także
  wtedy, gdy ostatni wiersz `trend_daily` (z końca poprzedniej doby) ma jeszcze status `ok`, a zdarzenie `trend` jest jeszcze
  otwarte (zamyka je obliczenie dobowe) – to zdarzenie nie trafia wtedy do uwag. Chwila = przejście w poziom krytyczny z
  `details.transitions`. Trend z liczbą dni < 0,05 (zdanie i tabela dób) – „przy progu”, nie szacunek.
* **Uczenie modelu po wymianie łożyska:** gdy otwarte jest zdarzenie `model_unavailable` z `reason: window_open`, T7 pisze
  „Trwa uczenie modelu odchylenia od stanu zdrowego po wymianie łożyska – do …; ocena odchylenia od …”. Oceny modelu i wiersze
  trendu sprzed pierwszej doby okna nauki dotyczą poprzedniego łożyska: ocen nie pokazuje, a w tabeli dób wpisuje „poprzednie
  łożysko”. Nowy trend: „liczony od nowa od …”.
  Otwarte zdarzenie `anomaly` starego modelu (analityka w oknie nauki go nie zamyka) też jest pomijane. Gdy po wymianie Alarm
  krytyczny drgań jest jeszcze otwarty (zamyka go 60 min pracy w normie), odpowiedź podaje oba zdania.
* Granica „poprzednie łożysko” = `train_from` z okna nauki; zakłada, że `train_from` = pierwsza pełna doba po montażu (jak
  `trend_from`) – inaczej doby między nimi dostaną tę etykietę.

## „Wszystkie maszyny”, a model bez urządzenia (test Gemini 11.12)

* Gemini na „Ile energii zużyły wczoraj wszystkie maszyny i ile to kosztowało?” nie podał urządzenia – czat dopytał o urządzenie.
  Teraz kod (`router._collective_device`): pytanie nie wymienia żadnego urządzenia, a ma alias „wszystkie” albo słowo zbiorcze
  (te same reguły co przy `all` od modelu) → `device: all`, także gdy model zgadł jedno niewymienione urządzenie. Pytanie
  z nazwanym urządzeniem albo bez słowa zbiorczego – dopytanie jak dotąd.

## Zmiana `config/chat.yaml` na produkcji – `--force-recreate` (test Gemini 11.12)

* `config/chat.yaml` jest **zamontowany** do kontenera, a usługa czyta go tylko przy starcie. `docker compose up -d --no-deps chat`
  po zmianie samego pliku **nie odtwarza** kontenera (compose nie widzi różnicy – wypisuje „Running”), więc czat działa dalej ze
  starym configiem (np. chmura nadal włączona). Po każdej zmianie pliku:
  `docker compose up -d --no-deps --force-recreate chat`, potem `/api/health` → `ready` i kontrola skrótu pliku.
* Zmienne z `.env` (np. `GEMINI_API_KEY`) wchodzą do kontenera przy jego **tworzeniu** – po zmianie `.env` też odtworzenie
  (zwykły `up -d` je wykryje, bo zmienia się środowisko w configu compose).
