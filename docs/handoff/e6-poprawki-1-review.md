# E6 – review dnia 22.12: gałąź `e6-poprawki-1`, monitor sieci (architekt)

**Werdykt: OK.**
- Poprawki 2a–2d są ogólne, nie pod konkretne pytania. Mają testy: 1081 bez bazy i 168 z bazą.
- Błąd znaleziony przez reviewera („w styczniu” zadane w grudniu) został poprawiony.
- Monitor sieci działa na `enp1s0`; kopia poprzedniego crontaba jest zapisana.

Przyjęte świadomie:
- reguła 2a obejmuje też ranking dni po zdarzeniach ze słowem zbiorczym. Jest to spójne z regułą dla jednego urządzenia;
- uwaga „Dane od …” na razie działa tylko w T1. Pozostałe narzędzia dostaną ją przy etapie 7 albo w fazie produktu – lista
  w `plan.md`.

## Uwaga do skryptu nocnego `tests/e6p1-night.sh`

Skrypt nie zatrzymuje produkcji, więc dwa modele działałyby naraz: produkcyjna Ollama (ok. 5 GB, 3 rdzenie) i `aip-bench`
(ok. 5 GB, 3 rdzenie). IPC ma 4 rdzenie. Pomiar czasów byłby zafałszowany, a pamięci zostałoby na styk. Poza tym w skrypcie
brakuje dłuższej próby `swa_full` (decyzja 3 z review 21.12).

**Na noc 22/23.12 robimy jak 21.12:**
- zatrzymanie produkcyjnych `chat` i `ollama` od 01:00;
- przebieg na `aip-bench`;
- powrót produkcji do 06:30.

Szczegóły w poleceniu dla Claude Code.

## Kolejność do zamknięcia etapu 6

1. Noc 22/23.12:
   - (a) 20 pytań i holdout v2 na gałęzi – informacyjnie;
   - (b) próba `swa_full` – min. 40 przejść router ↔ SQL i 20 pytań, liczba i przyczyny pełnych przeliczeń.
2. Rano: review. Potem plan wdrożenia `e6-poprawki-1`, razem z `swa_full`, jeśli próba wyjdzie stabilnie (najwyżej 1 pełne
   przeliczenie na 40 przejść). Na końcu „ok” Grzegorza.
3. Zrzuty 07–10 i 12 (Grzegorz) oraz k7c cz. 2 z zrzutem 11 (czat etapu 5).
4. Zamknięcie etapu 6 i Word v6.1.
