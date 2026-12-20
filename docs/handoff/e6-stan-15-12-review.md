# E6 – review stanu po weekendzie (wt 15.12.2026, architekt)

## Ustalenia

- **Noc 11/12.12 się nie odbyła.** Zaplanowane zadanie w sesji Claude Code ruszyło o 20:01, ale zostało pominięte. W efekcie:
  - nie było Z3: czat i Ollama działały cały weekend;
  - nie było przebiegu na `aip-bench`: brak wyniku holdoutu v2, wariantów i diagnozy czasów;
  - nie powstał raport.

  Szkody nie ma:
  - restartów nie było, `oom` = false;
  - `MemAvailable` 7,75 GB;
  - smartWARE działa;
  - zdarzenie na żywo etapu 5 zapisało się normalnie (Alarm krytyczny 14.12 06:44).
- **Lekcja:** pracy na noc nie zlecamy przez zaplanowane zadanie w sesji. Zlecamy ją bezpośrednim poleceniem przed wyjściem,
  a rano najpierw sprawdzamy, czy raport istnieje.
- Produkcja `e18b1e4`, chmura wyłączona. Stare kopie `.env` są usunięte.
- **Pompa:** Alarm krytyczny drgań otwarty od 14.12 06:44 (maks. 4,77 mm/s przy progu 4,5). Ostrzeżenie temperatury od 14.12
  (70,53 °C przy progu 70). Prognoza z etapu 5 (ok. 13–14.12) trafiła; liczby trafienia policzy k7c. Do sprawdzenia w k7c:
  - Alarm z trendu (nr 2) zamknięty 14.12 06:44, ale ma `updated_at` 15.12 00:00;
  - doba 13.12 ma 0 minut do oceny.
- Zrzutu 10 w pierwotnej formie („liczba dni do progu”) nie da się już zrobić. Nowy zrzut 10 pokazuje stan pompy w czacie po
  przekroczeniu progu, czyli stan (a) z kroku 1a.

## Decyzje (architekt; Grzegorz potwierdza poleceniem)

1. Dokumenty niezacommitowane z 11.12 (`chat.md`, `decisions.md`, `plan.md`, `etap-6.md`, `e6-po-powrocie-plan-v3.md`) poprawić
   na stan faktyczny i zacommitować:
   - nie było zatrzymania na wyjazd;
   - czat działa od 11.12;
   - nie było nocy 11/12.12.
2. **Holdout v2 robimy na produkcji, dziś w dzień.** Przebieg harnessem, tylko (a)+(b). Plik `tests/chat_holdout2.yaml` bez
   zmian (SHA-256 `5f51726e…`). Dodatkowo warianty P7 i R1–R5 oraz 3 pytania o rok ręcznie. Wpisy do `chat_log` są
   dopuszczalne (jak w k8).
   - Powód: Z3 było potrzebne tylko na wyjazd. Produkcja ma ten sam kod i prompt (`e18b1e4`).
   - Przebieg na `aip-bench` wymagałby zatrzymania produkcji, a teraz czat jest potrzebny do zrzutów i k7c.
3. Najpierw zrzuty Grzegorza (07, 08, 09, 10-nowy, 12), potem holdout. Czat obsługuje pytania po kolei, więc harness
   blokowałby okno czatu.
4. **Diagnoza rozgrzewania (router ↔ SQL) – osobno, na `aip-bench`,** gdy produkcyjny model może stać kilka godzin.
   Termin ustalimy po holdoucie. Do tego czasu odstępstwo „SQL ok. 3 min” zostaje.
5. **k7c etapu 5 – po holdoucie,** w czacie etapu 5. W k7c: zrzut 11 (czat po wymianie łożyska) i warunek
   `train_from` = pierwsza pełna doba po montażu.
