# E6 – praca nocna 10.12.2026 (zgoda Grzegorza 00:55) – raport

Kod jest na gałęzi `e6-po-powrocie` (od `main`), wypchnięty, **bez scalania i bez wdrażania**. Produkcja bez zmian: zero
restartów, zero `git pull` na IPC, nic w `~/ai-predykcja`. Nie było prawdziwego modelu (tylko atrapy), wywołań chmury, `.env`
ani sudo. Testy z bazą szły w aip-test, jeden przebieg naraz, z kopii gałęzi w `~/e6-noc-db`; testy bez bazy w
`aip-pytest:local --network none`, z kopii w `~/e6-noc`. Prompt i okresy nietknięte (okres „rok”, Q18, holdout – po powrocie).

| Pkt | Co | Commit |
| --- | --- | --- |
| 0 | Szkic Worda v6 w Markdown (`docs/word/v6-szkic.md`): rozdz. 4.5 (etap 5 bez k7c) i 4.6 (etap 6A), Rys. 65–81 z podpisami, liczby tylko z raportów | `05eb3e9` (main) |
| 1 | 401 w ramce: przeglądarka dostaje stronę „Zaloguj się w osobnym oknie” z linkiem do `web.chat_url` (nowa karta, bez skryptów, CSP z hashem stylu). API nadal dostaje JSON 401 | `b1f499c` |
| 2 | Rozgrzewanie promptu SQL w tle po routerze. `/api/health` jest `ready` już po routerze; SQL czeka na opis widoków (do 600 s), wynik jest odrzucany (bez bazy, bez `chat_log`). Błąd trafia tylko do logu | `aa82e49` |
| 3 | „Automatycznie”: następny model po HTTP 503 i po braku odpowiedzi w czasie (`CloudBusy`). Próba jest liczona w liczniku, ale model nie jest blokowany. Każda próba ma wiersz w `chat_log` z treścią z podglądu. Gdy żaden model nie odpowie: karta z listą prób i powodów. Tryb ręczny nie przełącza. Brak połączenia i 401/403/500/504 – bez następnego modelu | `0564b59`, po review `cddc8c1` |
| 4 | Log kontenera przy błędzie chmury: jedna linia `chmura: błąd model=… status=… czas=… s`, ze stałymi słowami statusu – nigdy treść, klucz ani `cloud_payload`. Błąd zapisu `chat_log` loguje tylko typ i SQLSTATE (komunikat CHECK bazy cytował cały wiersz z pytaniem) | `39e7103` |
| 5 | CSV po polsku: stan, typ dnia, poziom, kategoria, rodzaj, źródło i klucz grupy („dzień roboczy”, nie „workday”). Jeden słownik `chat/labels.py` dla szablonów i CSV; nazwy rodzajów zdarzeń jak na pulpicie „Alarmy” (test zgodności z `grafana/generate.py` i CHECK w 019) | `6775d18` |
| 6 | Harness, oczekiwania (d) z danych: frazy z datą są szablonami z wyniku (`{@period.from\|dt}`). Q05, Q12 i Q13 mają warunki lub szablony (brak danych → „Brak danych do rankingu”, poziom z wyniku, przedział zamknięty → „od X do Y”). Remis w rankingu ma dowolną kolejność. Na produkcji nic nie jest już pomijane | `6a47b63` |

**Reviewer (pkt 3)** nie znalazł błędów (B). Poprawione: W1 – „Przerwij” zatrzymuje przejście na następny model; W2 – model
zajęty przy wyborze narzędzia jest pomijany przy pisaniu SQL tego samego pytania (wcześniej SQL mógł znów czekać 2 × 30 s);
W3 – `model` jest w każdym błędzie chmury, więc wiersz `chat_log` mówi, kto dostał treść; W4 – dodane testy 500/504, przerwania,
przez okno ze skrótami z podglądu oraz `used_today`; C2/C3/C4/C7/C8 – opisy, licznik w komunikacie, nazwa modelu przy 503.

**Testy (IPC, atrapy):** cały `tests/chat` bez bazy: **878 passed**, 2 skipped (pomiar wydajności). Z bazą w aip-test:
`test_tools_db.py` **58 passed** (CSV z polskimi nazwami); `test_harness_db.py` **66 passed**, 3 skipped (pomiary k5/k5b z modelem) – pierwszy przebieg złapał Q13 (`op: null` w YAML = brak wartości), poprawione i dopisany test. Prawdziwego połączenia z Google nie było: timeout sprawdza test
na gnieździe 127.0.0.1, które przyjmuje połączenie i nie odpowiada.

**Do decyzji / czego nie zrobiłem:**
- 500 i 504 nie przechodzą na następny model. 504 to serwerowy odpowiednik naszego timeoutu – do decyzji (review C6).
- Zerwanie połączenia po wysłaniu (`RemoteDisconnected`) to dziś „Brak połączenia”, bez następnego modelu (review C1).
- Limit 30 s dotyczy każdej operacji na gnieździe, nie całego żądania (review C5). Dla modeli z myśleniem nie był mierzony:
  wymaga chmury, więc po powrocie.
- Pkt 2 i 3 nie były sprawdzone na prawdziwym modelu ani w chmurze. Czas pierwszego pytania SQL po starcie zmierzę przy
  wdrożeniu (k8: 255 s).
- Wdrożenie gałęzi i restart IPC – po k7c, z listy „E6 k8 – po powrocie” (7).
