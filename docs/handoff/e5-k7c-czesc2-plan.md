# E5-k7c, część 2 – wymiana łożyska i zamknięcie etapów 5 i 6 (architekt, śr 23.12.2026)

Status: „ok” Grzegorza = wklejenie polecenia. Baza: `jumo-ipc-setup.md` („Wymiana łożyska symulatora – procedura”), D12 [b].

## Review części 1 (`e5-k7c-czesc1-dane.md`) – OK
- Przekroczenie 14.12 06:44; prognozy z 29.11, 1.12 i 2.12 w przedziałach; wyprzedzenie 14 dób 6 h 44 min.
- Luka 16.12 17:18 – 20.12 23:16 zostaje luką. Nie uzupełniamy jej symulatorem: komputer był wyłączony i historia ma to pokazywać.

## Zmiana terminu: w dzień zamiast po 22:00 (zmienia K7-U2)
- „Po 22:00” było ostrożnością, nie wymogiem. Wdrożenie k5 (2.12, 10:04–10:10) w czasie pracy pompy przeszło bez skutków.
- W dzień jest szybciej: zdarzenia zamykają się po 60 min pracy pompy, więc wynik widać tego samego dnia.
- Daty są prawdziwe: `bearing_installed_at` = faktyczna chwila wymiany. Zegara ani danych nie przestawiamy.

## Wariant A – jest dostęp do IPC
Warunek startu: zrzuty 12 i 13 zrobione (po wymianie nie da się ich powtórzyć na bieżącym stanie) i początek do 14:00.

1. `main` zgodny z produkcją czatu: `git revert -m 1 926a9a1`.
2. Stan przed; tagi powrotu `aip-analytics:pre-k7c`, `aip-simulator:pre-k7c`; build obu obrazów PRZED zmianą configu.
3. `config/devices.yaml`: `bearing_installed_at` = chwila wymiany (UTC); `anomaly.train_from: "2026-12-24"`. Kontrola configu, commit.
4. Odtworzenie `simulator` i `analytics`; potem `chat` bez buildu, bo czat czyta `devices.yaml` przy starcie (T7).
5. `sim-fill-gaps.sh` na lukę restartu. Migracja 022 `sim_reset` z granicami z bazy, po 3 przebiegach na świeżej `aip-test`.
6. Po ok. 60–75 min pracy pompy: zdarzenia drgań i temperatury zamknięte (`below_hysteresis`), drgania ok. 1,1 mm/s, Informacja
   o uczeniu modelu, odpowiedź T7 o uczeniu, energia bez dziur, `mem-anon.sh`.

Zatrzymanie i powrót: analytics lub simulator nie jest healthy w 5 min, błąd walidacji configu, build chce pobierać pakiety, awaria
bazy przy migracji. Powrót: revert commita z configiem, tagi `pre-k7c` → `local`, odtworzenie trzech usług, opis w raporcie.

## Wariant B – brak dostępu do IPC albo start po 14:00
- Wymiana łożyska przechodzi na listę ulepszeń po zamknięciu. Pompa zostaje w Alarmie krytycznym (D12 [a] do czasu wymiany).
- Kryterium etapu 5 jest spełnione bez wymiany: alarm przed progiem (pkt 1 i 2), Alarm krytyczny na żywo 14.12, testy (pkt 3).
- W `etap-5.md` punkty 11, 12 i 14 mają stan „niewykonane – odłożone 23.12”, bez udawania wyniku. Zrzut 11 etapu 6: tak samo.

## Zamknięcie
Etapy 5 i 6 dostają stan „Zakończony 23.12.2026” w wariancie A po kroku 6, a w B od razu. Ulepszenia: `e6-poprawki-1`, `swa_full`, 6B, etap 7.
