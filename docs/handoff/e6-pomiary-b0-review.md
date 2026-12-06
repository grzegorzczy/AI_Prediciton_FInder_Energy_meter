# E6 – review raportu B0 (architekt, 6.12.2026)

Raport `e6-pomiary-b0.md` (`f522d81`). **Werdykt: OK – noc pomiaru w niedzielę 6.12 od 22:00 poleceniem z rozdz. 8 raportu.**
Pobieranie przy wysyconym łączu bez wpływu na `link_status` (odstęp ≤ 1,01 s, zero przerw > 2 s), produkcja bez restartów
i segfaultów, wszystkie modele pobrane, próg S4 = 90 °C zgodnie z U5, W3 = rdzenie 1–3.

## Decyzje

- **Turbo wyłączone (`no_turbo = 1`, maks. 1,6 GHz):** na noc **bez zmian**. Pomiar odzwierciedla obecną konfigurację IPC i jest
  ostrożny – co działa przy 1,6 GHz, przy turbo będzie szybsze. Włączenie turbo to osobna decyzja sprzętowa Grzegorza (temperatura
  w obudowie przy pracy 24/7, ustawienie BIOS) – nie w etapie 6 bez sprawdzenia; po ewentualnej zmianie powtórka kluczowych faz
  w rezerwie. Odczyt `no_turbo` i komunikatów jądra – tylko do raportu.
- **smartWARE `https://127.0.0.1/`** – tak.

## Uwagi do raportu z nocy

- **N4 – pamięć prefiksu a inne prompty.** Zimny prefiks routera kosztował 138 s (2 wątki, 1,6 GHz), ciepły 15,6 s. Przy
  `OLLAMA_NUM_PARALLEL=1` prompt ścieżki SQL albo dokumentów może wypchnąć prefiks routera z pamięci. W raporcie z nocy: czas
  pierwszego pytania routera po fazie SQL / wątku / dokumentów (np. pierwsze pytanie fazy C) – ciepły czy zimny. Wynik trafia do
  rozdz. 6 planu k0 jako wymaganie dla k4 (wspólny prefiks promptów routera i SQL albo rozgrzewanie, `keep_alive` stały,
  ewentualnie `NUM_PARALLEL` 2 – koszt RAM).
- **N5 – rozmiar prefiksu.** Luki L1–L10 wydłużą prefiks o ok. 10–15 %, więc zimny start też. Raport podaje tokeny prefiksu i czas
  zimnego startu na model przy 4 wątkach – podstawa decyzji o rozgrzewaniu modelu przy starcie usługi `chat` (k4 / k8).
- **N6 – RAM:** Ollama 0.40.21 trzyma wagi w `anon` (`file_mapped` 4 MiB) – w kryterium D12 liczy się praktycznie `anon`; zostawić
  `anon + file_mapped` (bez zmiany decyzji).
- **N7 – dostęp:** jeśli o 21:45 nazwa `jumo-ipc` nie działa przez Tailscale, a laptop jest w sieci stanowiska – droga zapasowa
  `ssh jumo@192.168.0.215` (dokument 00).
- Obserwacja poza etapem 6: `meter_status ≠ 0` w oknie 22:06–22:52 UTC = 4,3 % (doby 25.11–1.12: 0,35–0,57 %). Bez związku
  z pobieraniem (w odniesieniu 2,0 %); do obserwacji E2-PLC1 w k7c – udział całej doby 5.12 i 6.12 w raporcie z nocy, jedno zdanie.
