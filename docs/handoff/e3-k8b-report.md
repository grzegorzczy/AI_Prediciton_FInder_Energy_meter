# E3-k8b – raport (krótki): W3 – dashboardy etapu 2 dla liczników symulatora

Data: 2026-11-29. Podstawa: `e3-k8a-report-review.md` (K8A-D1: 7,5 mm/s zostaje; K8A-D2: W3; K8A-D3: zrzuty po W3), commit review `d02b8c0`.
Wdrożony commit: `aa68e88`. Czasy w UTC. Bez `sudo`, `.env` nieczytany, smartWARE nietknięty, do PLC nic nie pisane.

## Co i dlaczego

Symulator nie ma PLC ani rejestrów statusu i publikuje 6 metryk (S3: P, Q, U, I, PF, energia) – bez S, f, THD, kąta,
temperatury i `meter_status`. Dashboardy etapu 2 pokazywały dla nich „Brak danych z licznika”, „PLC działa”,
„Brak danych (mapa v1)” i „No data”. Rozróżnienie wyłącznie przez `devices.source` (zasada 3 – bez nazw urządzeń w kodzie).

| Dashboard | Zmiana |
| --- | --- |
| Jakość energii, Stan i diagnostyka | lista `$device` tylko `source = 'real'`; `allowCustomValue: false` – licznik sim przeniesiony linkiem („Licznik na żywo” → „Jakość”) albo z URL nie zostaje wybrany |
| Przegląd – „Stan licznika” | sim: **„Aktualne (SYMULACJA)”** (kod 102), gdy dowolna próbka urządzenia młodsza niż `stale_s`, inaczej **„Brak danych (SYMULACJA)”** (103) |
| Przegląd – „Stan PLC” | sim: **„nie dotyczy (SYMULACJA)”** (104; osobna kopia mapowania – „Stan i diagnostyka” bez zmian) |
| Przegląd – „Epizody błędu licznika dziś” | sim: „nie dotyczy (SYMULACJA)” (wartownik −1: liczba epizodów ≥ 0, więc bez kolizji z Finderem) |
| Licznik na żywo – 11 kafelków i tabela „Wartości w oknie” | wielkość spoza modelu sim: **„Nie symulowane”** (wartownik −999999 + mapowanie); warunek: urządzenie sim nadaje (próbka w dobie), a tej metryki w dobie nie ma – zatrzymany symulator daje zwykły brak danych; tabela ma dla sim nadal 11 wierszy |
| Licznik na żywo – wykresy | pusty wykres: „Brak danych (mapa v1) albo wielkość nie symulowana” – tekst `noValue` nie może zależeć od urządzenia (**jedyna zmiana widoczna dla Findera**, tylko przy pustym wykresie; dane bez zmian) |

**Finder bez zmian:** każde zmienione zapytanie = dawne zapytanie (część „real”) + gałąź sim, która dla `source = 'real'`
nie zwraca wierszy. Dowody: (1) odcisk części „real” 15 zapytań = odcisk rawSql sprzed W3 z `169bee7` (`eed24a0999c8dcf4`,
test generatora); (2) test paneli: dla obu Finderów, 15 min i 6 h, wynik nowego zapytania = wynik dawnego (bez pól czasu,
liczby do 9 cyfr znaczących); (3) odciski „Energia”, „Jakość”, „Diagnostyka” bez zmian. Na produkcji (11:39): Finder –
stan 0, PLC 0, epizody 32, S 19 VA, f 50 Hz; `sim_pasteryzator` – 102, 104, −1, S i f −999999 („Nie symulowane”), P 150 W.

## Testy i przegląd

- `tests/grafana` z `AIP_SLOW_PANELS=1` na `aip-test`: 1. przebieg 17 failed (typ wartownika w UNION – `$__timeGroupAlias`
  to `timestamptz`; strażnicy: zakaz `COALESCE` w panelach v2 i „sim_” w generatorze) → poprawione; po uwagach reviewera
  **147 passed, 1 failed** (mój test oczekiwał 104 zamiast −1 przy epizodach) → poprawka, `test_grafana_sim_panels.py`:
  **22 passed**. Poprzedni przebieg pokazał też niestabilność porównania Findera (ostatnie bity średniej) – zaokrąglenie.
- Reviewer: 1 blokująca (test `noValue` wykresów v2 – zaktualizowany do nowego tekstu), 1 ważna (mapowanie 104 na liczbie
  epizodów kolidowałoby z Finderem przy 104 epizodach – wartownik −1), 1 ważna (wartość sim spoza listy w URL –
  `allowCustomValue: false`), drobne: odcisk dawnych zapytań zamiast porównania z nowym kodem, zatrzymany symulator ≠ „Nie
  symulowane” – poprawione. Bez uwag: mapowanie wartownika przy `decimals`, kafelek świeżości (agregat + `HAVING`), zasada 3.
- **Wdrożenie:** `git pull --ff-only` → `aa68e88`, `docker restart aip-grafana` 11:37:57, `healthy` 11:38:12; pozostałe
  kontenery bez restartu, real 20 wierszy/s.

## Do sprawdzenia na zrzutach (niezweryfikowane automatycznie)

`allowCustomValue: false` w Grafanie 13: przejście z „Licznika na żywo” (wybrany licznik sim) do „Jakości energii” powinno
pokazać pierwszy licznik z listy (Finder). Test sprawdza tylko JSON.

## Zrzuty – jeden komplet (K8A-D3), `docs/images/etap3/24-…-prod-*.png`

| Nr | Dashboard, ustawienie | Co widać |
| --- | --- | --- |
| 24 | Licznik na żywo – rozwinięta lista `$device` | Finder bez dopisku, 4 liczniki „(SYMULACJA)” |
| 25 | Licznik na żywo – licznik sim (np. Pasteryzator), 15 min | U, I, P, Q, PF z wartościami; S, f, THD, kąt, temperatura „Nie symulowane”; tabela 11 wierszy |
| 26 | Przegląd – licznik sim | „Aktualne (SYMULACJA)”, PLC i epizody „nie dotyczy (SYMULACJA)” |
| 27 | Przegląd – Finder | bez zmian (stan, PLC, epizody jak dotąd) |
| 28 | Jakość energii (albo Stan i diagnostyka) – rozwinięta lista `$device`, najlepiej po przejściu linkiem z 25 | tylko Finder |
| 29 | Flota – tabela „Liczniki floty” | 5 wierszy bez paska przewijania (W1) |
| 30 | Pompa – 6 h samego postoju (np. dziś rano) | osie w skali roboczej, „Brak minut pracy w zakresie” (W2) |
| 31–32 | Widok wąski (telefon albo okno ok. 400 px) – Przegląd, Flota | układ bez poziomego przewijania |

Dalej (po przeglądzie zrzutów): pełny zestaw testów, reviewer, `etap-3.md`, raport k8.
