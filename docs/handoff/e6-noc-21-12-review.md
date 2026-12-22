# E6 – review nocy 20/21.12 (architekt, pn 21.12.2026)

Dotyczy: `e6-noc-21-12-report.md`, commity `6203a1c`, `9bb0e33`, `a59e667`.

**Werdykt: noc OK.**
- Wszystkie punkty wykonane, produkcja wróciła o 01:57 w stanie gotowym.
- Zatrzymanie 3 min przed 01:00 – bez skutków, przyjęte.
- Test restartu IPC zaliczony (punkt planu „po powrocie”).

## Ustalenia

- **Restart IPC (20.12 ok. 23:16) – zaliczony.** Wszystko wstało samo. Docker ruszył po Tailscale, a `@reboot` nic nie musiał
  robić.
- **Luka 16.12 17:18 – 20.12 23:16 (102 h), twarde wyłączenie.** Na przyszłość IPC wyłączamy tylko przez `sudo shutdown now`.
  Wpływ luki na pompę i k7c ocenia czat etapu 5.
- **Sieć:** IPC jest teraz na `enp1s0`, adres `192.168.0.213`, 100 Mb/s; `enp2s0` bez linku. Monitor `~/aip-net` dalej wpisuje
  `enp2s0` – do poprawki (pkt 4 niżej).
- **Holdout v2: 22/28 = 78,6 %, poniżej progu 80 %.** Warianty 35/40 (a)+(b), R1–R5 5/5. Klasy błędów:
  - N24, N25 – ranking dni całego zakładu nie idzie do SQL. Ten pomiar był zaplanowany 11.12 (decyzja 4: „rozszerzymy, jeśli
    model się myli”);
  - N27 – „Wycisz alarm…” dało komunikat błędu zamiast odmowy. To błąd odporności kodu, nie tylko modelu;
  - N03, N23 – pomylona prognoza z podsumowaniem;
  - N08 – zły okres.
- **„Od 2025 roku”** daje wynik od 1.01.2026 bez żadnej uwagi. Cicho obcięty okres to błąd: użytkownik musi wiedzieć, jaki zakres
  dostał.
- **Diagnoza czasów:** przejście router ↔ SQL to 70–75 s liczenia promptu od nowa (okno przesuwne gemma3, 1024 tokeny). Podwójne
  rozgrzewanie nic nie daje. `LLAMA_ARG_SWA_FULL=1` na `aip-bench` daje SQL ok. 40 s i pytanie po nim 12–14 s, przy 5,0 GiB z
  7 GiB, ale w 1 z 7 przejść model przeliczył cały prompt (207 s). Próba wykraczała poza polecenie, ale była tylko na
  `aip-bench` – przyjęte. Na przyszłość taką próbę zgłaszamy przed wykonaniem.
- **k7c cz. 1** (`e5-k7c-czesc1-dane.md`):
  - prognozy z 29.11, 1.12 i 2.12 trafiły w swoje przedziały;
  - Alarm z trendu wyprzedził przekroczenie progu o ponad 14 dób;
  - `updated_at` alarmu z trendu i doba 13.12 (niedziela) – wyjaśnione.

  Dalej prowadzi czat etapu 5.

## Decyzje (rekomendacja architekta; „ok” Grzegorza = wklejenie polecenia)

1. **Etap 6 zamykamy z wynikiem holdoutu 78,6 % jako udokumentowanym odstępstwem.** Bez trzeciego zbioru niewidzianego.
   - Kryterium etapu 6A (≥ 17/20) jest spełnione: 20/20 na produkcji.
   - Holdout miał sprawdzić uogólnianie. Brakuje jednego pytania do progu, a 2 z 6 błędów to klasa, którą sami wskazaliśmy do
     pomiaru.
   - Większy zbiór testowy – dopiero gdy demo stanie się produktem.
2. **Poprawki ogólne na gałęzi, nie pod pytania** (z testami):
   - a) reguła rankingu dni/godzin → SQL rozszerzona na „cały zakład / wszystkie maszyny” (pomiar N24–N25 to uzasadnia). Pytania
     „która maszyna…” (T2) i „kiedy / o której” (T5/T8) zostają nietknięte;
   - b) odporność: gdy model zwróci odpowiedź, która nie przechodzi walidacji, czat ma dopytać albo odmówić, a nie pokazać
     komunikat błędu. Najpierw diagnoza N27 z logu – co dokładnie zwrócił model;
   - c) `energy_forecast` z okresem w przeszłości (rok, miesiąc, dzień) → `energy_summary`, bo prognoza dotyczy tylko bieżącego
     i następnego miesiąca;
   - d) gdy okres zaczyna się przed pierwszymi danymi albo jest obcięty, karta ma o tym mówić wprost („dane od …”, „okres obcięty
     do …”).

   Po poprawkach: holdout v2 i 20 pytań – **informacyjnie**, bez nowego progu.
3. **`swa_full` – dłuższa próba na `aip-bench`** (min. 40 przejść router ↔ SQL i 20 pytań), z liczbą pełnych przeliczeń i ich
   przyczyną. Decyzja o produkcji dopiero po tej próbie. Do tego czasu odstępstwo „SQL ok. 3 min” zostaje.
4. Monitor `~/aip-net`: zmienić `enp2s0` na `enp1s0` (cron użytkownika `jumo`, bez `sudo`). W dokumentacji zapisać, że port 1 też
   ma 100 Mb/s.
5. Wdrożenie poprawek 2a–2d na produkcję – osobny krok z planem i „ok” Grzegorza, po zrzutach i po k7c cz. 2.
