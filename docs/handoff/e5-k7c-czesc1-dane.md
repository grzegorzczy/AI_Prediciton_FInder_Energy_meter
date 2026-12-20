# E5 k7c, część 1 – dane pompy P-101 (tylko odczyt, noc 20/21.12.2026)

Autor: Claude Code. Do review w czacie etapu 5. Źródło: baza produkcji, konto `app_reader` (SELECT), stan na 20.12 ok. 23:45.
Bez zmian w configu i usługach; wymiany łożyska **nie** wykonano.

## 1. Liczby kryterium pkt 1 (K7-U5)

**Przekroczenie progu:** pierwsza mediana 15 min pracy ≥ 4,5 mm/s – **14.12.2026 06:44** (przejście zdarzenia nr 1 na Alarm
krytyczny, wartość 4,51 mm/s). Dalej rośnie: 4,77 mm/s (15.12), maks. 4,94 mm/s (16.12 16:13).

Konwencja liczenia (`analytics/trend.py`, `fit_trend`): liczba dni jest liczona od doby `asof` (x = 0), kalendarzowo. Podaję obie
odległości przekroczenia od doby prognozy: od jej początku (00:00) i od chwili obliczenia (koniec doby).

| Prognoza (doba, z której policzono) | Szacowana liczba dni (przedział 80 %) | Rzeczywista odległość: od 00:00 / od końca doby | Trafienie |
| --- | --- | --- | --- |
| **29.11** (Alarm z trendu) | 15,3 (13,8–16,8) | **15,3 / 14,3** | tak – obie w przedziale |
| **1.12** (K7-U5) | 12,9 (11,6–14,1) | **13,3 / 12,3** | tak – obie w przedziale |
| 2.12 (polecenie z 20.12) | 11,7 (10,5–12,8) | 12,3 / 11,3 | tak – obie w przedziale |

- **Wyprzedzenie:** Alarm z trendu (doba 29.11, obliczenie 30.11 00:00) → przekroczenie 14.12 06:44 = **14 dób 6 h 44 min**.
  Wcześniej Ostrzeżenie z trendu od doby 19.11 (otwarcie 20.11 00:00) – 24,3 doby przed przekroczeniem.
- Drgania w chwili Alarmu z trendu: mediana doby 28.11 = 3,34 mm/s, 30.11 = 3,49 mm/s (< 4,5).
- Prognoza punktowa z 29.11 (15,3 dnia od 00:00 → 14.12 ok. 07:12) różni się od faktu o ok. 0,02 doby. To dane symulatora
  z liniowym wzrostem logarytmu drgań – zgodność jest oczekiwana i nie świadczy o trafności na prawdziwej maszynie.

## 2. Zdarzenia pompy od 1.12

| Nr | Rodzaj | Poziom | Otwarte | Ostatnia zmiana | Zamknięte | Najgorsza wartość / próg |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | drgania | **Alarm krytyczny** (od 14.12 06:44; Ostrzeżenie od 20.10 10:02) | 20.10 10:02 | 16.12 16:13 | otwarte | 4,94 / 4,5 mm/s |
| 2 | trend | Alarm (Ostrzeżenie od 20.11, Alarm od 30.11 00:00) | 20.11 00:00 | 15.12 00:00 | **14.12 06:44** | 0,0 / 14 dni |
| 3 | odchylenie od stanu zdrowego (IF) | Informacja | 23.11 11:08 | 16.12 17:18 | otwarte | −0,71 / −0,64 |
| 6 | temperatura łożyska | Ostrzeżenie | 14.12 12:55 | 16.12 15:07 | otwarte | 71,39 / 70 °C |

**Alarm z trendu nr 2 – `updated_at` 15.12 00:00 po zamknięciu 14.12 06:44 – to zachowanie zgodne z projektem, nie błąd.**
- Zdarzenie trendu zmienia się tylko przy obliczeniu dobowym (`events.track_trend`).
- Doba 14.12 policzona 15.12 00:00 ma status `target_reached`, a drgania są wtedy w Alarmie krytycznym od 06:44.
- `_close` wpisuje więc `closed_at` = chwila Alarmu krytycznego (14.12 06:44) i `updated_at` = chwila obliczenia (15.12 00:00).
  W `details`: `close_reason: threshold_exceeded`, `close_confirmed_at: 2026-12-14T23:00:00Z` (= 15.12 00:00).
- Konsekwencja dla odczytu: od 06:44 do północy 14.12 zdarzenie było w bazie jeszcze otwarte (Alarm z trendu „0,0 dnia” obok
  Alarmu krytycznego). Czat ten przypadek obsługuje (krok 1a etapu 6, `6c74f2c`).

**Doba 13.12 z 0 minut do oceny – to niedziela; pompa w symulatorze nie pracuje w niedziele.**
- To samo widać 29.11 i 6.12 (niedziele, 0 min); soboty mają 450 min, dni robocze 930 min.
- Trend liczy się mimo to z 14 ostatnich dób pracy (`window_days` 14, status `ok`), więc doba 13.12 ma prognozę 0,0 (0,0–1,0)
  bez własnej mediany.

## 3. Luka w danych – wyłączenie IPC

- **Brak pomiarów od 16.12 17:18 do 20.12 23:16** (102 h; `real` i `sim` jednakowo).
- W dzienniku systemu ostatni wpis 16.12 17:18:06, brak wpisu o zamknięciu systemu – wyłączenie raczej twarde.
- Start 20.12 23:16:03.
- `trend_daily` ma po starcie wiersze 17–19.12 z 0 minut (`target_reached`). `analytics` policzył zaległe doby, ale nie miał
  danych z tych dni.
- Zdarzenia 1, 3 i 6 zostały otwarte. Ostatnie zmiany sprzed luki: 16.12 16:13, 17:18, 15:07.
- Symulator nie uzupełniał luki (`sim-fill-gaps.sh` nie był uruchamiany).

**Do uwzględnienia w k7c cz. 1:**
- luka 17–20.12 w panelach i liczbach pompy;
- do decyzji: czy uzupełnić ją symulatorem przed wymianą łożyska, czy zostawić jako przerwę w danych;
- przy wymianie: `train_from` = pierwsza pełna doba po montażu – doby z luką nie mogą wejść do okna uczenia.
