# E5-k7a – review raportu (architekt)

Data: 2026-12-03. Dotyczy: `e5-k7a-report.md` (kod `e77f925`, dokumentacja `b625f68`; Grafana na produkcji od 3.12 ok. 10:05).

**Werdykt: OK – warunkowo, do zrzutów 09–11.** S1–S4, K7-U1…U6 i kod D12 [b] zgodne z planem i review. `prod_panels.py` 484 / 0 błędów / 0 ostrzeżeń; S1 przez API zgodne; `mem-anon.sh` – wszystkie kontenery `ok` (Grafana anon 35 %, baza anon + shmem 28 %); `pre-e5k5` usunięte. Testy: analytics 257 / 0, grafana 221 / 0, symulator 23 / 0, `fill-gaps-test.sh` OK (w tym `DROP TABLE` w bloku poleceń → kod 3, nic nie wykonane). Poprawki reviewera W1–W3 trafne (szczególnie W3 – minuty starego łożyska w oknie nauki).

## Decyzje
- **Świadoma różnica (IF w trwającym oknie nauki) – przyjęta.** Minuty okna nauki nie dostają wyników IF na żywo; to zgodne z sensem okna (model nie ocenia danych, na których się uczy). Zasada w runbooku: bez `condition-replay --overwrite-live` od daty wymiany.
- **`shmem` bazy liczony do zapasu (anon + shmem)** – przyjęte, dopisać do zasady pamięci w `decisions.md` jako wyjątek dla TimescaleDB.
- Pozostawione C2 i A4 – przyjęte.

## Uwagi
- **K7aR-U1 Restart bazy testowej – trzeci raz (1.12, 2.12, 3.12).** Zgodnie z review k6: przed kolejnym pełnym przebiegiem testów (k7b) – analiza `~/aip-test-db-last.log` (przyczyna: OOM w kontenerze testowym, limit `aip-test`, czy sygnał z zewnątrz) i jedno zdanie wniosku w raporcie k7b. Produkcja bez zmian, nie blokuje.
- **K7aR-U2 Wymiana łożyska dotyka produkcji → przed nią `e5-k7b-plan.md` (krótki, jak k5) i review:** kolejność (build `analytics` + `simulator` przed restartem, config, migracja `sim_reset`, restart, `sim-fill-gaps.sh`), kryteria zatrzymania, powrót (commit sprzed + build; migracja tylko dodaje okno), sprawdzenia po wymianie (zdarzenia drgań zamknięte histerezą po 60 min pracy – czyli następnego dnia rano, trend `too_few_days`, Informacja „uczenie modelu … okno do …”, energia bez dziur, `mem-anon.sh`). Plan można napisać od razu po zrzutach 12–13.
- **K7aR-U3 Zrzut 10:** jeśli panele trend nie rysują adnotacji okien – przyjmujemy (okno wymiany widać w tabeli „Okna danych w zakresie” i na wykresach czasu); zdanie w `grafana.md`.
- Reviewer zawiesił się dwa razy – podział przeglądu na części to dobre obejście; przy kolejnym zawieszeniu odnotować w raporcie, ile trwało.
