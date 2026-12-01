# E5-k5 – review planu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k5-plan.md` (`8a8b4b9`).

**Werdykt: OK Z UWAGAMI.** Kolejność bezpieczna (budowa przed restartem, kopie obrazów, collector / ingest / broker / baza / Grafana bez restartu, smartWARE nietknięty, bez `sudo`, bez zapisu do PLC). Kryteria zatrzymania i powrót kompletne. Po „ok” Grzegorza – wykonanie w oknie 2.12 od 22:15 (albo kolejny wieczór).

## Uwagi
- **K5-U1 Okno między `git pull` (B3) a restartem (B5/B9).** Od `git pull` config na dysku ma nowe bloki, a działają stare `analytics` i `simulator`. Gdyby któryś z nich zrestartował się sam (polityka restartu, OOM), wpadnie w `ConfigError`. Dlatego:
  - błąd budowania w B3 → **natychmiast** `git checkout d9b7971` (nie tylko „stop”), potem raport;
  - B3 → B9 bez przerw na czekanie; jeśli coś wymaga przerwy dłuższej niż ok. 15 min – najpierw powrót do `d9b7971`.
- **K5-U2 Limit pamięci w B8.** Sprawdź, czy `docker compose run` nakłada `mem_limit` usługi: obok `memory.peak` wypisz `cat /sys/fs/cgroup/memory.max` (oczekiwane 268435456). Jeśli limitu nie ma – `memory.peak` i tak raportuj, ale kryterium 80 % licz względem 256 MiB i dopisz to w raporcie.
- **K5-U3 Energia w czasie B7–B9.** Podaj w raporcie ostatnią minutę `energy_state_1m` przed B7 i potwierdzenie, że po B9 minuty z przerwy są policzone (brak dziur w `energy_state_1m` dla 5 liczników).
- **K5-U4 `plc_offline` z historii.** Lista zdarzeń obok okien `data_windows` – każde zdarzenie powinno mieć znane okno; zdarzenie bez okna = do wyjaśnienia w raporcie (nie stop).
- **K5-U5 Sesja Claude Code w oknie.** Przed 22:15 sprawdź kontekst sesji (skróć po raporcie k4, jeśli > 70 %) i dostęp `ssh jumo@jumo-ipc`; przy `Permission denied` – sieć stanowiska `192.168.0.215`, jak w k1.
