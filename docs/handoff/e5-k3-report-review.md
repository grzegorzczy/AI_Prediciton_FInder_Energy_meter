# E5-k3 – review raportu (architekt)

Data: 2026-12-01. Dotyczy: `e5-k3-report.md` (`7a5564d`).

**Werdykt: OK Z UWAGAMI.** Silnik zgodny z D3–D7, D10, P5, K0-U1…U4, K1R-U2…U4, K2R-U2, K2R-U4. Sprawdzenie na prawdziwych minutach pompy potwierdza kryterium: Alarm z trendu 29.11 (15,3 dnia, 13,8–16,8 → 14.12), wyprzedzenie ok. 14–15 dni. Uczciwy opis testu 5 (pokrycie ≥ 90 %, nie 100 %) – przyjęty. Po „ok” Grzegorza – k4.

## Odpowiedzi na pytania
1. **Luka > rozgrzewanie (> 31 min) = nowy start – tak.** Uzasadnienie fizyczne: τ nagrzewania 25 min, a ukryty postój ≥ 30 min schładza łożysko. Koszt (do 30 min mniej oceny po długiej awarii toru danych) akceptujemy. Próg powiązany z `warmup_skip_min` – OK. Opisz w `docs/data-model.md` / komentarzu jako regułę, nie wyjątek.
2. **D10: „≥ 5 / ≥ 30 min” – tak** (rozdzielczość minutowa; zgodne z testem 1 planu). W dokumentacji etapu pisz „od 5 min” / „od 30 min”.

## Uwagi
- **K3R-U1 `meter_errors` w dobie trwającej (k4, test).** Mianownik musi być **pełna doba (86 400 s)**, nie upływający czas – inaczej o 00:05 kilka sekund błędu dałoby > 1 % i fałszywe zdarzenie. Jeśli tak już jest – jedno zdanie w raporcie k4 i test „seria błędów tuż po północy nie otwiera zdarzenia”.
- **K3R-U2 Pełny zestaw w k4 – bez wyjątku.** k3 zmienił 019 (CHECK, kolumna) i `requirements.txt`; to drugie odłożenie pełnego zestawu. W k4 pełny zestaw po wszystkich poprawkach reviewera, przed raportem.
- **K3R-U3 IF w demie potwierdza dryf, nie wyprzedza.** Informacja z IF od 23.11 – po Ostrzeżeniu z drgań (20.10) i z trendu (19.11); odsetek minut poza progiem 53,5 % → 88,8 %. To oczekiwane: symulator ma jeden tryb zużycia, który widzą też progi i trend. Nie zmieniamy nic; w raporcie k5 / dokumentacji zapisz to wprost, żeby demo nie sugerowało, że IF „przewidział” cokolwiek wcześniej.
- **K3R-U4 Trend otwiera się o 00:00 następnej doby.** OK; w `details` zdarzenia trendu pole `local_day` (doba, z której policzono), a w komunikacie data tej doby – żeby „otwarte 30.11 00:00” nie myliło przy dobie 29.11.
- Kontrakt W4/W5 (zapas minut przy wywołaniach i po restarcie) – przyjęty jako warunek k4; test „replay po dobie = przebieg ciągły” (te same zdarzenia i wyniki).
