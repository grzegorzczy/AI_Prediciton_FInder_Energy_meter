# E5-k7 – review planu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k7-plan.md` (`8accc2c`).

**Werdykt: OK Z UWAGAMI.** Zakres kompletny (S1–S4, K5R-U1, K5R-U3, miara `anon`, `etap-5.md`, D12), przyczyny S1–S4 sprawdzone w kodzie, checklista pokrywa wszystkie 3 punkty kryterium. Po „ok” Grzegorza – k7a.

## Odpowiedzi na decyzje (sekcja 11)
1. **K7-D4 – podział k7a / k7b: tak.**
2. **K7-D1 – skrypt `sim-fill-gaps.sh`: tak**, z warunkiem K7-U1.
3. **S2 / S4 – oś X z danych: tak**; wariant zapasowy (tytuł „dane z 90 dni”) dopuszczalny, decyzja po zrzucie 10.
4. **D12 – decyzja Grzegorza.** Rekomendacja architekta: **[b]**, z warunkami K7-U2…U4.
5. **S3 – ostrzeżenie, nie błąd: tak.**

## Uwagi
- **K7-U1 Skrypt nie wykonuje dowolnego SQL z wyjścia narzędzia.** Kontem administratora idą tylko linie dopasowane do wzorca `CALL refresh_continuous_aggregate('<agregat z listy>', '<ts>', '<ts>');` (lista agregatów w skrypcie); każda inna linia = błąd i kod ≠ 0, nic nie wykonane. Przypadek w `fill-gaps-test.sh`.
- **K7-U2 [b] – termin wymiany zależy od zrzutów, nie od daty.** Wymiana dopiero po zrzutach 12–13 Grzegorza (stan krytyczny trwa do wymiany, więc zrzut może być też 15–16.12). Okno: poza pracą pompy (pn–pt po 22:00), jak proponowane.
- **K7-U3 [b] – IF a D5 („ponowna nauka tylko ręcznie”).** Ręczna decyzja = zmiana `train_from` w configu przez człowieka; automatyczne rozpoczęcie nauki po zapełnieniu okna jest z tym zgodne – zapisać tak w `decisions.md`. Zdarzenie `data` „model niedostępny” przez 30 dób: komunikat z przyczyną i datą („uczenie modelu po wymianie łożyska – okno do <data>”), kolor `data` (fioletowy), nie maszyna.
- **K7-U4 [b] – adnotacja wymiany.** Okno `data_windows` z rodzajem / opisem „wymiana łożyska (symulacja)” widoczne na „Pompie” i „Alarmach” (jak `deploy`); bez wykluczania minut po wymianie z oceny – wykluczona tylko luka restartu. Zrzut po wymianie (k7b): drgania ok. 1,1 mm/s i zamknięte zdarzenie drgań z powodem histerezy.
- **K7-U5 Liczby kryterium pkt 1** w `etap-5.md`: wyprzedzenie = doba Alarmu z trendu (29.11) → chwila pierwszej mediany 15 min ≥ 4,5 mm/s w pracy; trafienie = czy ta chwila mieści się w przedziale z 29.11 (13,8–16,8 dnia) i z 1.12 (11,6–14,1). Gdy nie trafi – opis z danych, bez zmiany progów i bez ponownego przeliczania.
- **K7-U6 `mem-anon.sh`** – jeśli plik cgroup nie jest czytelny bez `sudo`, stop i polecenie dla Grzegorza (bez obejść).
