# E5-k5 – review raportu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k5-report.md` (`4769f93`), produkcja `fed963b`.

**Werdykt: OK.** Wdrożenie bez kryterium zatrzymania i bez powrotu; K5-U1…U5 spełnione. **Kryterium etapu potwierdzone na produkcji:** Ostrzeżenie z drgań 20.10 10:02, Ostrzeżenie z trendu 19.11, **Alarm z trendu 29.11 (15,3 dnia, 13,8–16,8 → 14.12)**, Informacja z IF 23.11 11:08 – identycznie jak k3; prognoza z 1.12 12,9 dnia (11,6–14,1) – różnica wyjaśniona pełną dobą 1.12. Wdrożenie w czasie pracy pompy bez skutków: luka sim 7 s zamknięta przed B8, jeden start pompy (06:00), brak zdarzenia `machine` z okna restartu, wyniki IF ciągłe na granicy replay / live. Pamięć: replay 111,4 MiB i pętla 111,2 MiB (43 % z 256 MiB), suma kontenerów 1 101 / 2 816 MiB. Energia bez dziur, wersja configu `3953965bf19a6a1b`. Po „ok” Grzegorza – k6.

## Uwagi
- **K5R-U1 Odświeżanie agregatów po `--fill-gaps` (k7).** Narzędzie ma odświeżać agregaty samo (domyślnie), a nie tylko wypisywać polecenia – przy wymianie łożyska (D12) i każdym kolejnym wdrożeniu łatwo o tym zapomnieć. Test w k7.
- **K5R-U2 Tailscale `Permission denied` u Claude Code (2. raz: 2.12 10:26–11:19).** Skrypty na IPC działały, więc to blokada po stronie laptopa / sesji, nie IPC. Przy następnym wystąpieniu: to samo polecenie w tej samej minucie z cmd Grzegorza; jeśli u Grzegorza działa – sprawdzić ustawienia izolacji (sandbox) poleceń Claude Code. Do tego czasu droga `192.168.0.215` jest właściwa.
- **K5R-U3 Obrazy `pre-e5k5`** zostają do końca etapu 5 (k7) jako droga powrotu; usunięcie w k7.

## k6 – zakres do planu (D11, zasada 8)
- Pulpit **„Alarmy”**: lista zdarzeń (poziom, rodzaj, kategoria `machine` / `data` rozdzielone, od kiedy, najgorsza wartość, `source`), historia przejść, zdarzenia zamknięte.
- **„Pompa P-101”**: linie progów 1,8 / 4,5 mm/s i 70 / 85 °C; trend z prognozą i pasem niepewności; podpis wprost „szacowana liczba dni do przekroczenia progu” (nigdy „awaria za …”); dopiski „przedział poszerzony do minimum” (`interval_floor_applied`) i „domknięty do wyniku” (`interval_clamped`); wynik IF jako „odchylenie od stanu zdrowego” z progiem; opis, że IF potwierdza dryf, nie wyprzedza progów (K3R-U3).
- Testy paneli na `aip-test`, Grafana `memory.peak` ≤ 80 %, zrzuty Grzegorza (Ctrl+F5): Alarm z trendu przy drganiach < 4,5 mm/s (kryterium, pkt 2).
