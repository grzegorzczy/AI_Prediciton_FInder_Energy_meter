# E6 – raport pracy nocnej 11.12.2026 (Claude Code)

Czas: 01:20–02:05 (praca na IPC zakończona 02:02). **Granice dotrzymane:** produkcja bez zmian (`~/ai-predykcja` na `be9aaf2`,
zero restartów, `aip-chat` i `aip-ollama` nadal `Exited (0)`), bez modelu językowego i chmury, bez `.env`, `sudo` i nowych
pakietów; `aip-test` – 5 krótkich przebiegów, po jednym naraz; pliku `AI_Predykcja_dokumentacja_v6.docx` nie otwierałem,
nie zmieniałem i nie commitowałem. Katalogi robocze na IPC (`~/e6-noc*`) usunięte.

| # | Zadanie | Wynik | Commit |
| --- | --- | --- | --- |
| 1 | Decyzje 5xx / przekroczenie czasu / zerwane połączenie | zrobione wcześniej (10→11.12), testy na atrapie HTTP | `25af297` (gałąź) |
| 2 | `docs/instrukcja-czatu.md` | logowanie, T1–T11 i SQL z przykładami, ograniczenia, karta odpowiedzi, czasy, chmura, ratunek, start po przerwie | `02df7e6` (main) |
| 3 | `README.md` | sprzęt, architektura z czatem, układ repo, etapy 0–6, uruchomienie | `ea867bb` (main) |
| 4 | `docs/stages/etap-6.md` | kontrola bez modelu 11.12 (pkt 1, 3, 5, 6, 8, 9, 15, 16), otwarte punkty z nazwami zrzutów 04–10 i testem Gemini | `0fa0c6b` (main) |
| 5a | Okres „rok” | `this_year`, `last_year`, `year RRRR` w słowniku, katalogu i `periods`; T1 i dobowy CSV dla roku bieżącego z danych dobowych | `d4fd5ef`, `ddd9ea9` (gałąź) |
| 5b | Ranking dni / godzin jednego urządzenia → SQL | `intents.time_ranking` + router; `chat_log`: `routed_from = "time_ranking"` | `8ea2d24`, `ddd9ea9` (gałąź) |
| 6 | Plan po powrocie | `docs/handoff/e6-po-powrocie-plan.md` – **tylko plan, stop na review** | `655820d` (main) |

## Testy (stan końcowy gałęzi `e6-po-powrocie`, `ddd9ea9`)

- Bez bazy i bez sieci (`aip-pytest:local --network none`): **1000 passed, 2 skipped** (pomiary wydajności); było 896.
- Z bazą na `aip-test` (harness na atrapie, okno, SQL, narzędzia): **160 passed, 3 skipped**, 6,5 min.
- Kontrola produkcji (pkt 9 checklisty, repo `be9aaf2`): 815 passed, 2 skipped.

## Decyzje, które podjąłem (do potwierdzenia w review)

1. **Rok bieżący w T1** liczę z `energy_daily` do ostatniej pełnej doby (bez dzisiejszej); zakres na karcie pokazuje faktyczny
   koniec, pod odpowiedzią jest uwaga. Narzędzia na danych minutowych (T2, T3, T5, T8) przy roku dopytują o krótszy okres.
2. „W ostatnim roku”, „cały rok”, „w skali roku”, „od / do … roku”, „w I połowie 2026” – niejednoznaczne, kod nie rozstrzyga.
   Sama liczba po przyimku („w 2026”) jest rokiem tylko na końcu pytania albo przed słowem łączącym i dla ostatnich 10 lat.
3. Reguła rankingu działa tylko dla **jednego** urządzenia nazwanego w pytaniu i tylko gdy model wybrał narzędzie; nie rusza
   pytań o chwilę maksimum („o której”, „którego dnia”, „kiedy”) ani okresów z liczbą („3 dni temu”, „ostatnie 7 dni”).
4. Test zgodności z migawką pomiaru (`tests/bench/tools_catalog.json`) dopuszcza trzy nowe rodzaje okresu na końcu listy;
   migawki nie zmieniałem.

## Review (agent reviewer, pkt 5)

Trzy usterki średniej wagi i trzy mniejsze – wszystkie poprawione w `ddd9ea9`, każda z testem: liczby 2000–2099 brane za rok
(„z 2000 W do 2500 W”); „od 2025 roku” rozstrzygane jako cały rok; reguła rankingu zabierała pytania T8 / T5 („w którym
dniu… najwyższą”, „3 dni temu”, „Najpierw najnowsze”); „top 3 dni” bez „naj…” nie działało; przy wyłączonej ścieżce SQL
reguła odbierała odpowiedź narzędzia; dobowy CSV za „ten rok” kończył się „okres za długi”. Bez uwag: granice roku, zasada 5
(chmura) i zasada 8.

## Ważne dla architekta

- **Zmiany 5a i 5b wymagają nowego zbioru niewidzianego.** 5a dodaje 3 linie do stałego prefiksu promptu (zamrożony
  `03c80b2` przestaje obowiązywać na gałęzi), 5b zmienia wynik Q18 i wariantów. Wynik 17/20 z 9.12 dotyczy wersji k8.
  Nic z gałęzi nie było sprawdzane na prawdziwym modelu.
- Przy pytaniu przekierowanym regułą 5b w trybie chmury idą dwa wysłania (wybór narzędzia + SQL) – jak przy SQL wybranym
  przez model; każde ma wiersz `chat_log`.
- Uwaga reviewera bez zmiany w kodzie: model może podać `year` z pełną datą („2026-01-01”) – skończy się komunikatem
  o niepoprawnym okresie, chyba że pytanie zawiera rozpoznane wyrażenie roku (wtedy rozstrzyga kod).
- Na IPC w `~/ai-predykcja` leżą nieśledzone `.env.bak-20261207` i `.env.save` (nie dotykałem) – do decyzji Grzegorza.
- Otwarte w etapie 6: zrzuty 04–10, test Gemini (pkt 14), pkt 12–13 – wszystko wymaga działającego czatu.

Następny krok: review architekta dla `e6-po-powrocie-plan.md` (6 pytań na końcu planu). Niczego nie wdrażam.
