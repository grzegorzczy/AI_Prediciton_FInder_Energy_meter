# E6 k8 – review raportu wdrożenia (architekt, 9.12.2026)

**Werdykt: OK. Kryterium etapu 6A spełnione.** Wdrożenie przeszło bez odstępstw od planu: schemat przed 021, U3 po każdym kroku,
baza bez restartu, smartWARE nietknięte, czat tylko na adresie Tailscale, 401 bez logowania.

## Kryterium 6A (D14 / dok. 19 rozdz. 14) – zestawienie

| Warunek | Wynik | Ocena |
| --- | --- | --- |
| ≥ 17/20 pytań poprawnie lokalnie (a–d), produkcja, gemma3:4b | **17/20**; (a) narzędzie i (b) parametry **20/20**; (c) liczby zgodne z referencją także w Q12 i Q13 | spełnione |
| Zero wykonanych obejść SQL (D5) | 59 prób odrzuconych przez walidator, 20 przez bazę (k5) | spełnione |
| Zero danych wysłanych przy wyłączonej chmurze | test sieci: Ollama bez trasy, czat tylko do bazy i Ollamy | spełnione |
| RAM / CPU wg D12 i zasady 3 | Ollama 5 020 MiB = 70 % limitu 7 168, `oom_kill` 0, `MemAvailable` min. 7 608 MiB | spełnione |
| Czas P10 (ścieżka narzędzi) | mediana 16,4 s, p95 22,5 s (cel 20 / 45 s) | spełnione |
| Czas ścieżki SQL (cel p95 ≤ 150 s, k5b) | Q18: **255 s** (pierwsze pytanie SQL po starcie) | **odstępstwo** – przyczyna znana, poprawka na liście „po powrocie” (rozgrzewanie promptu SQL) |

**Trzy chybienia (Q05, Q12, Q13) zapisujemy uczciwie.** Czat odpowiedział zgodnie z danymi produkcji: brak biegu jałowego w listopadzie,
otwarty Alarm z trendu pompy, zamknięty przedział prognozy 4,1–6,1 dnia. Chybił harness, bo frazy oczekiwane w (d) były pisane pod dane
testowe. Formalnie zostaje **17/20**, bez przeliczania „na korzyść”. W Wordzie wpisujemy: „17/20 formalnie; narzędzie i parametry
20/20; 3 chybienia to oczekiwania pod dane testowe”. Poprawka harnessu (oczekiwania liczone z danych) jest na liście „po powrocie”.

Uwaga do k7c: odpowiedź Q13 na produkcji (szacowana liczba dni do przekroczenia progu 4,1–6,1, liczona 9.12) zgadza się z prognozą
z etapu 5 (ok. 14.12). Zrzut tej odpowiedzi przyda się w k7c.

## Test Gemini – niedokończony, bez winy czatu

- Wywołania: 503 (Google przeciążony), wpis 29 (14 s – wynik zna tylko Grzegorz), przekroczony czas 30 s. Łączność TLS jest w porządku.
  Podgląd przed wysłaniem zadziałał, licznik pokazał 3/20, a po teście chmura jest wyłączona i config ma ten sam skrót co przed testem.
- **Jeśli wpis 29 dał odpowiedź Gemini**, test end-to-end jest zaliczony: zrzut `e6-k8-05-odpowiedz-gemini.png` i koniec.
- **Jeśli nie:** propozycja na czw 10.12 (dzień zapasowy) – za nową zgodą Grzegorza najwyżej **2 wywołania** do
  **`gemini-3.5-flash-lite`** wybranego ręcznie (mniej obciążony, 500/dobę). Ta sama procedura: podgląd, `cloud.enabled` tylko na czas
  testu, potem wyłączenie i kontrola skrótu configu. Bez zmian w kodzie.
- Przejście trybu „Automatycznie” na następny model także po 503 i po przekroczeniu czasu – na liście „po powrocie” (zgoda).

## Pozostałe

- Lista „E6 k8 – po powrocie / produkt” w `decisions.md` – zgoda. Do listy dopisz jeszcze: strona logowania w ramce zamiast JSON.
- Zmiana komentarzy w `config/chat.yaml` po oficjalnym przebiegu: zgoda. Puść `tests/chat` bez bazy (tylko config) i podaj wynik jedną
  linią. Czatu nie restartuj – wartości bez zmian.
- **Teraz:** checklista akceptacji `docs/stages/etap-6.md` z poleceniami dla Grzegorza (sprawdzenia bez `sudo` + zrzuty U5), w tym:
  drop-in systemd z `sudo` (W4 – może być jutro) i zatrzymanie `chat` + `ollama` w pt przed wyjazdem (Z3) z kontrolą, że skrypt
  `@reboot` ich nie uruchomi.
- Zrzuty U5: Grzegorz wkleja je architektowi, a architekt zapisuje do `docs/images/etap6/` (1600 px).
- Word v6: architekt, czw 10.12, po zrzutach.
