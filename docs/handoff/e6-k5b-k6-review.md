# E6 – review raportów k5b i k6 (architekt, 8.12.2026)

## k5b – czas ścieżki SQL (`e6-k5b-report.md`): **OK, decyzja: zostaje stan k5**

Rzetelny pomiar, z kodem wydania zamiast domysłów. Wyjaśnia, dlaczego (b) nie działa: wybór slotu po najdłuższym wspólnym początku,
SWA w gemma3 i punkt kontrolny `ub`.

1. **(b) odrzucone** – zero zysku, +390 MiB. Rozdzielenie slotów kończy się OOM.
2. **(d) `num_batch 256` – nie przed zamrożeniem.** Skraca SQL do ok. 72 s, ale Q18 (pytanie z kryterium) trafia na ścieżkę SQL
   tylko w 1 z 3 rund, wobec 3 z 3 przy `ub 1024`. Stabilność wyboru ścieżki ważniejsza niż 50 s. (d) razem z (a) trafiają na listę
   „po powrocie / produkt” (powtórka Z6, ewentualnie nowsza Ollama).
3. **Stan k5 zostaje (`num_batch` domyślne): SQL na ciepło ok. 125 s.** Cel ścieżki SQL zmieniam na **p95 ≤ 150 s** (zmierzone
   p95 + 20 %). Komunikat w oknie: „Piszę zapytanie do bazy – to potrwa ok. 2 min”. Cel P10 dla ścieżki narzędzi bez zmian.
   Wpis w `docs/decisions.md` i `config/chat.yaml` (`response_time_target`).
4. **`LLAMA_ARG_CACHE_RAM` – tak, do planu k8, z krótkim pomiarem w śr przed Z8 na `aip-bench`.** Start 1 536 MiB (jeden stan
   ≤ 982 MiB z zapasem). Sprawdź, czy zmienna dochodzi do `llama-server` (argumenty procesu albo log startu), czy SQL na ciepło dalej
   ok. 125 s i jaki jest szczyt RAM.
5. **Nowe: `mem_limit` Ollamy do przeliczenia.** Szczyt `anon + file_mapped` w stanie k5 to 5 718 MiB. Przy 6 144 MiB z nocy pomiaru
   to 93 %, a kryterium (zasada 3) to ≤ 80 %. Wzór D12: 5 718 × 1,25 → **7 168 MiB** (`mem_limit` = `memswap_limit`) dla gemma3:4b. Jeśli
   Z8 wybierze inny model – przelicz z jego szczytu. `MemAvailable` hosta pod obciążeniem w k5b: min. 6 479 MiB (warunek ≥ 3 GiB
   spełniony). Liczbę potwierdzamy pomiarem z punktu 4 (z `CACHE_RAM`).

## k6 – okno czatu (`e6-k6-report.md`, gałąź agenta): **OK – scalenie do `main`**

Bezpieczeństwo strony zgodne z D10 i U4: HTTP Basic, CSP `'self'`, `frame-ancestors` tylko Grafana, bez zasobów zewnętrznych i bez
`innerHTML`. Do tego jeden proces z `flock`, CSV z ochroną przed formułami, obraz bez `pymodbus` i 53 MiB RAM. Uwagi reviewera poprawione.
Scal teraz – nie zmienia produkcji, a Z8 ma iść na pełnym `main`.

Odpowiedzi na pytania 1–4 z raportu:

1. **`grafana/dashboards-chat/` do k8 – zgoda.** Warunki: pliki tylko z generatora (`--check` w testach), a w k8 jeden zestaw (flaga
   `CHAT_IN_PRODUCTION`) i usunięcie katalogu.
2. **„Zakład 1” i porty 13000 / 18080** – decyzja Grzegorza. Od architekta: porty testowe w porządku, a nazwa zakładu w configu jest
   właściwym miejscem.
3. **HTTP Basic w ramce** – rozstrzygnie zrzut. Jeśli ramka nie działa, zostaje link (plan k6).
4. **Ograniczenia:**
   - **U5 (`use_cloud` bez podglądu) zamknąć przed czwartkowym testem chmury.** D9 wymaga podglądu treści. API przyjmuje
     `use_cloud` tylko z identyfikatorem podglądu, którego skrót zgadza się z `cloud_payload` wysyłanym naprawdę. Test: zmieniona treść
     albo brak podglądu → 409, bez wysłania.
   - **Nasłuch tylko na adresie Tailscale – zostawiamy także w produkcji.** HTTP Basic idzie wtedy przez szyfrowany tunel, a nie
     otwartym tekstem w LAN. Ograniczenie „Grafana przez `192.168.0.215` nie pokaże ramki” wpisujemy do `docs/chat.md` jako świadomą
     decyzję.
   - Tłumaczenie wartości słownikowych w CSV (`workday` → „dzień roboczy”) – jeśli zostanie czas w k8, inaczej po powrocie.
   - „Przerwij” bez zatrzymania Ollamy – zgoda. Okno ma pokazać „kończę poprzednie liczenie”, jeśli następne pytanie czeka.

## Dalej (śr 9.12)

1. Scalenie k6.
2. U5 – podgląd przed chmurą.
3. Pomiar `CACHE_RAM` (pkt 4–5).
4. Plan k8.
5. **Zamrożenie promptu o 18:00** (commit w raporcie).
6. Zbiór niewidziany (architekt).
7. Z8 w nocy.

Zrzut osadzenia robi Grzegorz w środę w dzień, **po uzgodnieniu z Claude Code**, bo `aip-test` obsługuje jeden przebieg naraz. Nie w czasie Z8.
