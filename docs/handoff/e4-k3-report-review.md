# e4-k3 report review
Werdykt: **OK**

Data: 2026-11-30. Raport `e4-k3-report.md` (`dab7e7a`, `CLAUDE.md` w `5af0d6d`). K2R-U1 (908 / 0 failed przed k3) i K2R-U2 (`flock`,
kod 75 sprawdzony na IPC) zamknięte. Usługa realizuje zasadę nadrzędną i K0-U1 (pełna siatka) z testami obowiązkowymi z D-pkt 5.
Pełny zestaw po k3: 953 passed, 0 failed. Dobre poprawki reviewera (W1 izolacja urządzeń, W2 szacunek tylko dla doby zamkniętej).

## Decyzja D7 (propozycja architekta, wiążąca po „ok” Grzegorza)

**Strata = cały ciąg biegu jałowego dłuższy niż 5 min** (8 min idle = 8 min straty) – zostaje jak w kodzie. Próg 5 min odróżnia
normalną pauzę procesu od postoju; gdy postój go przekroczy, maszyna przez cały ten czas pracowała na pusto. Tak samo liczy się
postoje w OEE: postój dłuższy niż granica mikroprzestoju wchodzi do strat w całości, nie „minus próg”. Opis w panelu i w
`docs/decisions.md`: „bieg jałowy w czasie pracy trwający dłużej niż 5 min – liczony w całości”.

## Uwagi na k4

| Id | Co | Propozycja |
| --- | --- | --- |
| K3R-U1 | `recompute` przez `docker compose run --rm` działa obok pętli usługi – dwa procesy mogą jednocześnie pisać te same minuty i doby | Blokada w bazie (`pg_advisory_lock`) wokół porcji doba × urządzenie, wspólna dla pętli i CLI; test: dwa przebiegi na tej samej dobie = wynik jak po jednym |
| K3R-U2 | Budżet sumy limitów 2 688 MiB bez zapasu | Akceptowane na etap 4 (strażnik w teście, nie fizyczny RAM – 16 GB). Każdy nowy kontener (etap 5: model, etap 6: Ollama) = nowa decyzja o budżecie z pomiarami. W k4 podać realne zużycie stosu (`docker stats` / `memory.current`) obok sumy limitów |
| K3R-U3 | k4 zmienia produkcję (hasło, `:?`, migracja 015, restart collector / ingest / simulator, przeliczenie historii) | Krótki **`e4-k4-plan.md`** przed wykonaniem (jak `e3-k7-plan`): kolejność, polecenia dla Grzegorza (`.env`), kryteria zatrzymania (np. real < 18 wierszy/s > 60 s po restarcie, `analytics` unhealthy, `memory.peak` > 90 % limitu), okno `deploy`, `--fill-gaps` sim, pomiar startu symulatora (K1R-U2), kontrola 25.11 (CSV), zrzuty dla Grzegorza |

## Liczby

E2-PLC1: 29.11 – 0,417 % doby (< 1 %). Pełny zestaw: 908 → 953 passed, 0 failed (ok. 40 min). Przebieg na historii sim:
energia = całka `energy_1m` (rel. 1e-9).
