# Czat AI – instrukcja dla użytkownika demo

Czat odpowiada po polsku na pytania o dane z zakładu: energię i koszty, stany maszyn, zdarzenia, pompę P-101 i jakość danych.
Działa lokalnie na komputerze przemysłowym, bez internetu. Liczby w odpowiedziach zawsze pochodzą z bazy danych – model
językowy tylko wybiera, co policzyć. Czat **tylko czyta**: niczego nie steruje i niczego nie potwierdza.

Stan na 11.12.2026: produkcja ma wersję z 9.12 (k8). Poprawki z gałęzi `e6-po-powrocie` nie są jeszcze wdrożone – tam,
gdzie coś zmieniają, jest to zaznaczone.

## 1. Jak się dostać

- Czat jest widoczny tylko z komputera w sieci Tailscale. Adres: `http://jumo-ipc:8080` (osobne okno) albo pulpit
  „Czat AI” w Grafanie `http://jumo-ipc:3000` (link „Czat AI” w nagłówku każdego pulpitu).
- Logowanie: jedno konto (nazwa i hasło). Dane logowania dostajesz od Grzegorza – nie ma ich w tym pliku ani w repozytorium.
- **Czat w ramce Grafany pokazuje `{"detail":"Wymagane logowanie."}`:** kliknij w nagłówku pulpitu „Czat AI (osobne okno)”,
  zaloguj się tam i odśwież pulpit. Przeglądarka pamięta logowanie do końca sesji.
- Grafanę trzeba otworzyć adresem `http://jumo-ipc:3000`. Otwarta innym adresem (np. `192.168.0.215:3000`) nie pokaże
  czatu w ramce; link „Czat AI (osobne okno)” działa zawsze.

## 2. O co można pytać

Maszyny w demo: licznik Finder (dane rzeczywiste) oraz symulowane – pasteryzator, chłodnia, mieszalnik, pakowaczka i pompa
P-101. Można pisać potocznie („ile żarła pakowaczka wczoraj”).

| Narzędzie | Co liczy | Przykładowe pytanie |
| --- | --- | --- |
| T1 energia i koszt | zużycie i koszt urządzenia albo wszystkich, także porównanie okresów i podział na doby / godziny | „Ile energii zużył wczoraj pasteryzator?”, „Porównaj zużycie mieszalnika w tym tygodniu z poprzednim.” |
| T2 ranking | które maszyny zużyły albo kosztowały najwięcej | „Która maszyna zużyła najwięcej energii w ostatnich 7 dniach?” |
| T3 bieg jałowy i poza pracą | bieg jałowy w czasie zmiany, pobór poza godzinami pracy | „Ile minut pakowaczka była wczoraj na biegu jałowym w czasie zmiany i ile to kosztowało?” |
| T4 stan teraz | praca / bieg jałowy / postój / brak danych, moc, wiek odczytu | „Jaki jest teraz stan wszystkich maszyn?” |
| T5 przedziały stanów | kiedy maszyna pracowała, pierwszy start, ostatni koniec | „O której wczoraj pasteryzator zaczął i skończył pracę?” |
| T6 zdarzenia | alarmy otwarte teraz albo w okresie | „Jakie alarmy są teraz otwarte?”, „Pokaż zdarzenia pompy P-101 z ostatnich 30 dni.” |
| T7 pompa | poziom oceny, drgania, temperatura łożyska, szacowana liczba dni do przekroczenia progu | „Jaki jest stan techniczny pompy P-101?”, „Za ile dni drgania pompy przekroczą próg alarmowy?” |
| T8 wielkości mierzone | min / średnia / maks, wartość teraz, tabela godzinowa lub dobowa | „Jakie było najniższe napięcie na liczniku Finder w ostatnich 24 godzinach?” |
| T9 jakość danych | przerwy w danych, błędy licznika, PLC offline | „Czy wczoraj były przerwy w danych z PLC albo błędy licznika?” |
| T10 raport CSV | plik do pobrania | „Przygotuj raport CSV zużycia i kosztów wszystkich maszyn za listopad, dzień po dniu.” |
| T11 szacunek zużycia | zużycie i koszt do końca tego miesiąca albo na przyszły miesiąc, z przedziałem | „Ile energii zużyjemy do końca tego miesiąca?” |
| Ścieżka SQL | pytania, do których nie pasuje żadne narzędzie; zapytanie pisze model, sprawdza je walidator | „Które 3 dni listopada miały najwyższy koszt energii pakowaczki?” |

Gdy pytanie nie mówi, o którą maszynę albo okres chodzi („Ile prądu zużyła maszyna w zeszłym tygodniu?”), czat dopyta
przyciskami. Można też pytać dalej w tym samym wątku („A przedwczoraj?”). „Nowa rozmowa” czyści wątek.

Prognoza dla pompy to zawsze „szacowana liczba dni (kalendarzowych) do przekroczenia progu” z przedziałem niepewności.
Czat nie przewiduje awarii.

## 3. Czego czat nie umie

- **Polecenia:** „Potwierdź alarm pompy.” → „Czat tylko odczytuje dane – nie wykonuje poleceń (sterowanie, potwierdzanie
  alarmów).”
- **Tematy spoza zakładu:** „Jaka będzie jutro pogoda we Wrocławiu?” → odmowa i trzy przykładowe pytania.
- **Przyszłość** poza dwoma szacunkami: zużycie do końca miesiąca / na przyszły miesiąc (T11) i liczba dni do progu drgań (T7).
- **Okres „rok”** („w skali roku”, „w 2026”): wersja na produkcji go nie zna – model wziął wtedy bieżący miesiąc bez
  komunikatu. Sprawdź zakres dat na karcie. Dopisanie okresu jest na liście „po powrocie”.
- **Długie okresy:** dane minutowe do 92 dni, dobowe do 366 dni, tabela godzinowa w CSV do 31 dni. Przy dłuższym okresie czat
  dopyta o krótszy.
- Pompa P-101 nie ma pomiaru energii – pytanie o jej zużycie kończy się jasną odpowiedzią, że takiego pomiaru nie ma.

## 4. Jak czytać kartę odpowiedzi

| Element | Znaczenie |
| --- | --- |
| Tekst i tabela | odpowiedź; tabela ma do 20 wierszy, reszta jest w pliku CSV |
| Zakres | zawsze w datach, np. „od 1.12.2026 00:00 do 2.12.2026 00:00” – sprawdź, czy to okres, o który pytasz |
| Pewność | **wysoka** – wynik narzędzia T1–T11 (zapytania napisane i przetestowane przez nas); **średnia** – ścieżka SQL (zapytanie napisał model) |
| Źródło | „dane rzeczywiste” (licznik Finder), „(SYMULACJA)” albo oba – tak samo jak w Grafanie |
| Model i czas | który model odpowiadał (lokalnie `gemma3:4b`) i ile trwała odpowiedź |
| „Pokaż zapytanie” | narzędzie z parametrami albo treść SQL – do sprawdzenia, co dokładnie policzono |
| „Pobierz CSV” | raport T10 albo pełna tabela odpowiedzi; separator `;`, przecinek dziesiętny, daty `dd.mm.rrrr`, otwiera się w Excelu; plik ważny 7 dni |
| „Otwórz w Grafanie” | pulpit z tym samym zakresem czasu i urządzeniem (ścieżka SQL, dopytanie i odmowa nie mają linku) |
| Uwagi pod odpowiedzią | np. niepełne pokrycie pomiarem (brak danych to nie zero), stawki tymczasowe, przy SQL: „sprawdź, czy liczy to, o co pytasz” |

Nagłówek okna pokazuje stan modelu (rozgrzewanie / gotowy / niedostępny), stan chmury i wiek danych („dane sprzed 12 s”).

## 5. Ile to trwa

- Zwykłe pytanie (narzędzie): zwykle 10–20 s. Pomiar na produkcji 9.12: mediana 16,4 s, 95 % pytań do 22,5 s.
- Po starcie usługi model się rozgrzewa ok. 3–4 min – okno pokazuje „Model się uruchamia (ok. 3–4 min).” i nie przyjmuje pytań.
- Ścieżka SQL: ok. 2–4 min (9.12: pierwsze pytanie SQL po starcie 255 s; pomiar wcześniejszy 187 s). Okno pokazuje
  „Piszę zapytanie do bazy – to potrwa ok. 2 min.”.
- Model liczy jedno pytanie naraz. Pytanie z innej karty czeka („Kończę poprzednie liczenie – pytanie czeka w kolejce…”).
- „Przerwij” kończy czekanie; odpowiedź nie jest pokazywana.

## 6. Chmura (Gemini)

- **Domyślnie wyłączona** (`cloud.enabled: false` w `config/chat.yaml`); okno nie ma wtedy przełącznika. Włącza ją tylko
  Grzegorz.
- Po włączeniu: przełącznik chmury, wybór „Automatycznie” albo konkretny model, panel „Limity chmury dziś”.
- Przed każdym wysłaniem czat pokazuje **podgląd dokładnej treści**, która wyjdzie z komputera: pytanie, opis narzędzi
  z listą urządzeń i historię rozmowy w postaci pytanie / wywołanie. Wyniki i liczby z bazy do chmury nie idą.
  Podgląd jest ważny 5 min i na jedno pytanie.
- Limity darmowego konta (zapytań na minutę / na dobę): Gemini 3.8 Flash 5 / 20, Gemini 3.5 Flash-Lite 15 / 500,
  Gemini 3.1 Flash-Lite 15 / 500. Dobowy limit odnawia się o północy czasu pacyficznego (9:00 w Polsce).
- Każde użycie chmury jest zapisane w dzienniku `chat_log`. Błąd chmury nigdy nie przełącza po cichu na model lokalny.

## 7. Gdy czat nie działa

1. Okno pokazuje „Model się uruchamia” – poczekaj 3–4 min.
2. Strona się nie otwiera – sprawdź Tailscale na swoim komputerze (`tailscale status`).
3. Dalej nic: z komputera w sieci Tailscale `ssh jumo@jumo-ipc`, potem `docker ps -a --filter name=aip-chat`.
   - `Up … (healthy)` – czat działa; problem jest po stronie przeglądarki albo Tailscale.
   - `Created` albo `Exited` i `docker inspect -f '{{.State.Error}}' aip-chat` pokazuje „cannot assign requested address” –
     czat nie wstał, bo adres Tailscale pojawił się za późno. Uruchom:
     `cd ~/ai-predykcja && docker compose up -d --no-deps chat`.
   - `Exited` z pustym błędem – czat został **zatrzymany celowo** (np. na czas wyjazdu). Nie uruchamiaj bez decyzji Grzegorza.
4. Pełna instrukcja ratunkowa: `docs/chat.md`, rozdział „Czat nie wstał”. Ślad automatycznego startu po restarcie
   komputera: `~/aip-chat-reboot.log`.

## 8. Uruchomienie po przerwie

Od 11.12.2026 (00:52) czat i model są zatrzymane na czas wyjazdu (`aip-chat`, `aip-ollama` w stanie `exited`); reszta
platformy działa. Ramka „Czat AI” w Grafanie pokazuje wtedy błąd połączenia – to oczekiwane. Start, na sygnał Grzegorza:

```bash
ssh jumo@jumo-ipc
cd ~/ai-predykcja
docker compose start ollama chat
curl -s http://100.102.169.119:8080/api/health     # po ok. 3–4 min: "model": "ready"
```

Zatrzymanie na dłuższą przerwę: `docker compose stop chat ollama` (pozostałe usługi bez zmian; zwalnia ok. 5 GiB pamięci).
