# E6 k6 – okno czatu, CSV, pulpit „Czat AI” (raport, 8.12.2026)

**Stan:** kod na gałęzi `worktree-agent-ae93f4fc5e4210015` (`669502e` + poprawki review `e6266bc`, na bazie `996a449`), **niescalony**
(Z7: scalenie po review). Zbudowany równolegle z k5b przez agenta w osobnym worktree, bez bazy. Testy na `aip-test`, `reviewer`
i ten raport zrobiłem ja. Brakuje zrzutu osadzenia w Grafanie 13.0.2 (Grzegorz, śr 9.12).

## Co powstało

- **`chat/app.py` (FastAPI) + `service.py`.** Pytanie to zadanie w tle z licznikiem sekund i etapem („Wybieram narzędzie…”,
  `SQL_WAIT`), potem karta: tekst, tabela ≤ 20 wierszy, zakres, pewność, źródło, model, czas i „Pokaż zapytanie”.
  - Dopytanie przyciskami (nieaktualny przycisk → 410). „Przerwij” odrzuca wynik, przywraca wątek i dopisuje notkę do `chat_log`.
  - W czasie rozgrzewania strona zwraca 503 z istniejącym tekstem „Model się uruchamia (ok. 3–4 min)”.
- **Bezpieczeństwo strony.** HTTP Basic (`CHAT_BASIC_USER` / `CHAT_BASIC_PASSWORD` z `.env`, `compare_digest`); bez logowania
  działa tylko `/api/health`.
  - CSP tylko `'self'` i `frame-ancestors` = adres Grafany z configu (U4). Do tego `nosniff`, `no-referrer`, `no-store`.
  - Strona bez odwołań zewnętrznych i bez `innerHTML`.
- **Jeden proces** (decyzja 7.12): `--workers 1` w `CMD`, odmowa startu przy innym, kontrola `WEB_CONCURRENCY`, blokada `flock`.
- **CSV (T10 i pełna tabela > 20 wierszy).** `;`, przecinek dziesiętny, `dd.mm.rrrr`, jednostka w nagłówku, plik ważny 7 dni
  (po terminie 410, nieznany token 404). Tekst zaczynający się od `= + - @` dostaje apostrof (ochrona przed formułami).
- **Pulpit „Czat AI”** (panel tekstowy + `<iframe src="http://jumo-ipc:18080/">`) i link „Czat AI” w nagłówku pulpitów.
  „Otwórz w Grafanie” prowadzi do uid i zmiennych sprawdzonych testem z pulpitami w repo.
- **Config i dokumentacja.** Sekcja `web` w `config/chat.yaml` (adresy czatu i Grafany, profil `aip_test`), `docs/chat.md`.
- **`aip-test`.** Usługi `chat` (atrapa modelu, `read_only`, `cap_drop ALL`, użytkownik `chat`, 256 MiB) i `grafana-chat`
  (`GF_PANELS_DISABLE_SANITIZE_HTML=true`, tylko tutaj). Skrypt `tests/run-chat-k6.sh`.

## Sprawdzenia

| co | wynik |
| --- | --- |
| testy bez bazy (laptop) | 871 passed, 3 skipped |
| testy z bazą, `aip-test` (`tests/chat`, `tests/grafana`) | **1164 passed**, 27 skipped (pierwszy przebieg: 3 failed – brak montowania `docker-compose.test.yml` w kontenerze pytest, poprawione) |
| `run-chat-k6.sh`: obraz, start, zdrowie | `chat`, `grafana-chat`, `db` healthy; `USER chat`, `--workers 1`, system plików tylko do odczytu |
| bez hasła / nagłówki | 401; CSP i `frame-ancestors http://jumo-ipc:13000` – nic poza Grafaną |
| pytania przez API (atrapa) | suma wczoraj ok; chłodnia dzień po dniu 20 + 10 wierszy + CSV; raport T10 150 wierszy; SQL `chat_devices` 7 wierszy + CSV; „Ile energii zużyto wczoraj?” → dopytanie, 6 przycisków |
| CSV z API | BOM, `device_id;name;kind;source`, poprawne wiersze; nieznany token 404 |
| druga linia (U4 z review k3/k7) | `import pymodbus` w obrazie → `ModuleNotFoundError` |
| porty | nasłuch tylko na `100.102.169.119` (Tailscale), 13000 i 18080 wolne przed startem |
| **RAM** | `chat` 53 MiB po starcie, 54 MiB po 7 pytaniach (limit 256 MiB); `grafana-chat` 149 MiB (512 MiB) |

## Review (`reviewer`)

Bez blokujących. Poprawione: **W1** formuły w CSV, **W2** „Przerwij” na pytaniu w kolejce (bez wywołania modelu, wpis
„przerwane przed wykonaniem”), **W3** CSV pełnej tabeli z surowych wierszy (liczby, nie tekst z jednostkami), U1 porty tylko na
Tailscale, U2 „Nowa rozmowa” bez czekania, U3 wyścig przy przerwaniu, U4 wpis `chat_log` przy wyjątku, U6 limit 200 sesji,
U7 test zgodności `web.port`, U8 walidacja adresów w generatorze. Każdy punkt ma test. U5, U9, U10 – opis w `docs/chat.md`.

## Odstępstwa i pytania

1. **Pulpity z czatem w osobnym katalogu `grafana/dashboards-chat/`** (10 plików, ok. 13 tys. linii, generowane, sprawdzane
   `--check`). Produkcyjna Grafana czyta `grafana/dashboards/` po `git pull`, a do k8 ma zostać bez zmian; katalog jest bajt w bajt
   bez zmian. W k8: flaga `CHAT_IN_PRODUCTION` w `generate.py`, `GF_PANELS_DISABLE_SANITIZE_HTML` w produkcyjnym compose, restart
   Grafany w osobnym oknie (U3). Czy taki duplikat do k8 jest OK?
2. **Do potwierdzenia przez Grzegorza:** `web.plant_name: "Zakład 1"` (nagłówek okna) i porty `aip-test` 13000 / 18080.
3. **HTTP Basic w ramce z innego portu:** przeglądarka może nie pokazać okna logowania. Instrukcja: najpierw czat w osobnej karcie,
   potem pulpit. Rozstrzygnie zrzut; jeśli ramka nie działa w 13.0.2 – zostaje link (plan k6).
4. **Znane ograniczenia** (`docs/chat.md`):
   - „Przerwij” nie zatrzymuje liczenia w Ollamie, tylko odrzuca wynik.
   - API przyjmuje `use_cloud` bez wcześniejszego podglądu treści (U5 – do zamknięcia w k7/k8).
   - `frame-ancestors` dopuszcza jeden adres: Grafana otwarta przez `192.168.0.215` nie pokaże ramki.
   - Wartości słownikowe w CSV są nieprzetłumaczone (`workday`), jak w T10.

## Zrzut w środę (Grzegorz, z laptopa w tailnecie)

`cd ~/k6-wt && sh tests/run-chat-k6.sh` na IPC (wypisuje adresy i losowe hasła), w przeglądarce najpierw
`http://jumo-ipc:18080/`, potem `http://jumo-ipc:13000/d/aip-czat`. Ctrl+C sprząta `aip-test`. **Nie w czasie Z8 (noc śr→czw).**
