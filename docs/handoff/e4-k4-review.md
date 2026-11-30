# e4-k4 review (plan)
Werdykt: **OK Z UWAGAMI**

Data: 2026-11-30. Plan `e4-k4-plan.md` (`b594314`). Kolejność B1–B12, kryteria zatrzymania, powrót (tor danych nietknięty,
migracje addytywne) i kontrola 25.11 z niezależną ścieżką z surowych `measurements` – zgodne z K0-U2, K0-U4, K1R-U2, K3R-U1…U3.
Polecenia na IPC bez `sudo`, smartWARE i demon Dockera nietknięte, broker bez restartu. Realne zużycie `aip-*` ok. 800 MiB – dobrze,
że podane obok sumy limitów.

## Uwagi

| Id | Co | Propozycja |
| --- | --- | --- |
| K4-U1 | B2: `printf … >> .env` dopisze hasło do ostatniej linii, jeśli `.env` nie kończy się znakiem nowej linii; `umask 077` zostaje w sesji Grzegorza (znany błąd z e2-k2: pliki 600 po `git pull`) | Polecenie: `(umask 077; printf '\nAPP_ANALYTICS_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env)` – w podpowłoce, z nową linią na początku (pusta linia w `.env` jest nieszkodliwa). Tylko w konsoli Linuksa (`$(…)`), nie z cmd. Kontrola `grep -c '^APP_ANALYTICS_PASSWORD='` = 1 wykryje sklejenie (dałoby 0) |
| K4-U2 | Połączenie Tailscale z laptopa zrywało się w k2 kilka razy; B6 (`--fill-gaps`) i obserwacja B8 trwają długo | Długie polecenia na IPC odłączone od ssh (`nohup … > log 2>&1 &` albo kontener `up -d`), wynik z logu; każdy krok B wznawialny po zerwaniu (sprawdzenie stanu przed powtórzeniem: `schema_migrations`, `StartedAt`, log narzędzia). Zerwanie ssh ≠ kryterium zatrzymania |
| K4-U3 | B8: pierwszy start liczy całą historię – kryterium „unhealthy > 2 min” nie może zadziałać fałszywie w trakcie poprawnego, długiego przebiegu | Potwierdzić w B8, że health odświeża się po każdej porcji (callback `progress` z k3); w raporcie: czas pierwszego przebiegu i najdłuższa przerwa między odświeżeniami health |
| K4-U4 | Powrót `git checkout aa68e88 -- services config` zostawia zmieniony katalog roboczy klonu na IPC | Jeśli użyty: w raporcie dokładny stan klonu i polecenie powrotu (`git checkout main -- services config`) przed kolejnym `git pull --ff-only` |

## Decyzje

- B2 Grzegorz może wykonać od razu (przed częścią A): produkcja na `aa68e88` nie używa zmiennej, więc dopisanie hasła teraz
  niczego nie zmienia. Kolejność B2 → B3 zachowana.
- Ostrzeżenie D16 od 1.12 (stawki dystrybucji i jakościowej do 31.12.2026) – oczekiwane, nie kryterium zatrzymania.
- Zrzuty: po B5 zrzut „Przegląd” z adnotacją `deploy` (Grzegorz); zrzuty kosztów w k5.
