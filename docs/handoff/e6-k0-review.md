# E6 k0 – review planu etapu 6A (architekt, 5.12.2026)

Plan: `e6-k0-plan.md` (`bf1b7d9`). **Werdykt: OK Z UWAGAMI.** Granice A1–A4, K7aR-U1, kolejność k1–k8, podział `aip-test` / produkcja
i lista „po pomiarze” – zgodne z `e6-decyzje.md`. Decyzje niżej to rekomendacja architekta; wiążą po „ok” Grzegorza.

## Decyzje do pytań planu (rekomendacja)

- **Luki:** przyjąć L1, L2, L3, L4 (SQL, z rezerwą `group_by: weekday_hour`), L5, L6, L7, L8 (z uwagą U2), L10.
  **L9:** widok `chat_tariffs` w 021 – tak; **bez T12** – typ dnia (roboczy / sobota / niedziela i święto) jako dopisek w wynikach
  T1, T3, T5, T11; pytanie o cały kalendarz → odpowiedź z szablonu z odesłaniem do pulpitu „Koszty i stany”. Mniej narzędzi = łatwiej
  dla małego modelu (D3). **L7:** histogram napięcia – tylko link.
- **`REVOKE SELECT ON chat_log FROM app_reader`** – tak (treść pytań i `cloud_payload` nie są potrzebne Grafanie). Test w macierzy
  uprawnień k2: `app_reader` nie czyta `chat_log`.
- O1 / O2 – decyzja Grzegorza (O2 przed k6, O1 przed k7).

## Uwagi

- **U1 – rozmiar katalogu a trafność małego modelu.** Luki dokładają głównie parametry T8 (`agg`, `group_by`, `compare`, nowe metryki).
  W k1: domyślne wartości parametrów (model podaje tylko to, co odbiega od domyślnego), opisy parametrów krótkie, przykłady few-shot
  dla T8. W k8, poza `num_ctx`: jeśli trafność routera na rozszerzonym katalogu spadnie poniżej kryterium, rzadkie parametry
  (L6, szczegóły L8) przechodzą do ścieżki SQL – decyzja w raporcie k8, nie zmiana kryterium.
- **U2 – T9 z surowych `measurements` (L8).** Dane co 1 s w skompresowanych chunkach – 90 dni nie zmieści się w 5 s. Rozbicie na kody
  i sekundy z surowych danych: limit 31 dni; dłużej – dobowe sumy z `energy_daily` (`meter_error_s`, `gap_s`, pokrycie) bez rozbicia
  na kody. Czas zapytania w teście `perf` w k3.
- **U3 – k8, dodanie usług do produkcyjnego Compose.** W planie k8 pokazać, że start `ollama` i `chat` nie odtworzy istniejących
  kontenerów: porównanie `docker compose config` przed i po, start tylko nowych usług (`up -d --no-deps ollama chat`), po starcie
  `RestartCount` i czas startu pozostałych bez zmian; JUMO smartWARE nietknięte. Restart Grafany – osobny punkt z oknem i kontrolą.
- **U4 – k6, osadzenie (O2).** Strona czatu musi zezwalać na ramkę tylko z Grafany (`Content-Security-Policy: frame-ancestors`
  z adresem Grafany), a adres w `<iframe>` musi być osiągalny z przeglądarki użytkownika (`http://jumo-ipc:8080`), nie z sieci Dockera.
  Test na `aip-test`.
- **U5 – kolejność kroków a k7c.** Sygnał o Alarmie krytycznym może przyjść przed 14.12 – wtedy bieżący krok etapu 6 kończy się
  na najbliższej granicy (commit + raport) i etap stoi do końca k7c. k2 (3 przebiegi migracji na `aip-test`) nie zaczynać w dniu,
  w którym spodziewany jest start k7c.

Po „ok” Grzegorza: uzupełnienie rozdz. 6 po raporcie z pomiaru, potem k1.
