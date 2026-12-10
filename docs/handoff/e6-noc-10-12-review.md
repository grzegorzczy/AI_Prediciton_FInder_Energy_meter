# E6 – review pracy nocnej 10.12 (`e6-noc-10-12-report.md`, gałąź `e6-po-powrocie`) – architekt, 10.12.2026

**Werdykt: OK.** Granice nocy dotrzymane: produkcja bez zmian, bez prawdziwego modelu, bez chmury, `.env` i `sudo`. Zadania 0–6 są zrobione,
a reviewer przejrzał pkt 3. Bardzo dobre znalezisko w pkt 4: komunikat bazy przy błędzie zapisu `chat_log` cytował cały wiersz z pytaniem.
Gałąź zostaje **niescalona i niewdrożona** do powrotu. Wdrożenie razem z restartem IPC po k7c, z pomiarem pkt 2 i 3 na prawdziwym modelu.

## Decyzje do pytań z raportu

1. **HTTP 500 i 504 – przechodzą na następny model**, tak jak 503 i przekroczenie czasu (błędy serwera Google). **400, 401, 403, 404 – nie**:
   to błąd naszego żądania albo klucza i inny model go nie naprawi. Komunikat po polsku, zapis w `chat_log`.
2. **Zerwane połączenie po wysłaniu – też przechodzi na następny model.** Treść jest ta sama i dostawca ten sam, więc zgoda z podglądu
   obejmuje próbę (jak przy 429). Każda próba ma osobny wiersz `chat_log`.
3. **Limit 30 s dla modeli z myśleniem** – pomiar po powrocie, przy najbliższym teście chmury (za zgodą Grzegorza). Do tego czasu bez zmian.
4. **Pkt 2 i 3 na prawdziwym modelu** – przy wdrożeniu gałęzi po k7c. Zgoda.

Punkty 1–2 na tej samej gałęzi, z testami na atrapie HTTP. Wpis w `docs/decisions.md`.

## Dalej (czw 10.12)

Word v6 – architekt, ze szkicu `docs/word/v6-szkic.md` i zrzutów od Grzegorza. Pt 11.12 – pkt 17 checklisty (zatrzymanie `chat` + `ollama`,
kontrola skryptu `@reboot`).
