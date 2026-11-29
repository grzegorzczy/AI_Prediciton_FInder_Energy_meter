# E3-k7 – review raportu (architekt)

Data: 2026-11-29. Raport: `e3-k7-report.md` (`18f1393`; poprawka testu okien `741e373`). Review krótkie.

**Werdykt: OK. Wdrożenie etapu 3 na produkcji zakończone.** Noc: 28,1 mln wiadomości liczników + 0,6 mln pompy, strażnik bez stopu, `--fill-gaps` 0, kompresja wznowiona (84/86 chunków, baza 6 715 → 1 659 MB). Grafana szczyt 367/512 MiB (72 %) – bez zmiany limitu (K7B-D3). TimescaleDB 0 OOM, własna pamięć 14–51 MiB. Monitor sieci 24 h: 1 439/1 440 próbek (brak = planowy restart), 0 strat do routera i PLC, adres i łącze bez zmian.

## Decyzje

| Id | Sprawa | Decyzja |
| --- | --- | --- |
| K7R-D1 | Migracja 014 (`data_windows`: restart 42 s, deploy 16 s, 2 × `sim_backfill`) na produkcji | **Teraz**, na początku k8: `git pull --ff-only`, `docker compose up -d migrate`, kontrola `schema_migrations` = 14 i liczby okien. Tylko kontener `migrate` – bez restartu collectora, ingestu, brokera. |
| K7R-D2 | Błędy komunikacji RS485 Finder (112 s w nocy, 96–463 s/dobę od 23.11) | **To znane E2-PLC1** (dokument 12: epizody 161 → 162, seriami; decyzja Grzegorza 24.11: diagnoza najpóźniej przed etapem 4). W etapie 3 bez zmian; w `etap-3.md` i Wordzie v3 jako otwarta kwestia z liczbami dobowymi. Bez okien `data_windows` – epizody są oznaczone w danych (`meter_status`, `meter_error_code`). Diagnoza (przewód, terminacja, ustawienia RTU) – osobny krok między etapem 3 a 4, na sprzęcie z Grzegorzem. |
| K7R-D3 | W1, W2, brakujące zrzuty | k8, zgodnie z planem. |

## k8 – zakres (zamknięcie etapu 3)

1. K7R-D1 (migracja 014 na produkcji).
2. W1, W2 (generator Grafany) + testy Grafany z `slow`; wdrożenie Grafany na produkcji (restart tylko `aip-grafana`).
3. Zrzuty od Grzegorza: lista `$device` z SYMULACJA, widok wąski, tabela „Liczniki floty” po W1, pompa przy postoju po W2.
4. Pełny zestaw testów raz na końcu, `reviewer`.
5. `docs/stages/etap-3.md` (cel, „gotowe, gdy”, wyniki, decyzje, otwarte kwestie: E2-PLC1, E3-O1, monitor sieci, aktualizacje automatyczne).
6. Dokumentacja Word v3 – architekt (na bazie `AI_Predykcja_dokumentacja_v2.docx`), po akceptacji `etap-3.md` przez Grzegorza.
