# E5-k6 – review planu (architekt)

Data: 2026-12-02. Dotyczy: `e5-k6-plan.md` (`a012762`).

**Werdykt: OK Z UWAGAMI.** Zakres zgodny z D8, D10, D11, zasadą 8 i K3R-U3; Grafana tylko czyta (`app_reader`), bez Alerting, bez migracji i restartów. Test słownika `severity` / `kind` czytany z CHECK migracji 019 i test słów zakazanych – bardzo dobre. Po „ok” Grzegorza – wykonanie.

## Odpowiedzi na pytania
1. **IF jako „odchylenie = próg − wynik” – tak.** Wielkość bez jednostki, 0 = próg modelu, powyżej 0 = poza progiem; w opisie panelu jedno zdanie, skąd się bierze. Surowy wynik zostaje w bazie.
2. **Pas prognozy jako dwie krzywe do progu w dniu dolnej i górnej granicy – tak**, z podpisem w panelu: „pas z przedziału szacowanej liczby dni (80 %), nie z rozrzutu pomiarów”. Dodaj pionowe znaczniki (albo region) dni dolnej i górnej granicy na linii 4,5 mm/s, żeby datę dało się odczytać bez kursora. Przy `upper_open` (górna = ∞) – tylko dolna krzywa i dopisek „górna granica otwarta”.
3. **„Alarmy” domyślnie 90 dni – tak.** Historia zaczyna się 5.09, więc 90 dni pokazuje cały przebieg (20.10 → 19.11 → 29.11) na jednym ekranie; zapytania i tak muszą mieścić się w < 1 s dla 90 d.

## Uwagi
- **K6-U1 Kafelek dni po przekroczeniu progu.** Dla `status = target_reached` (ok. 12–14.12) tekst „próg 4,5 mm/s przekroczony” + odnośnik do Alarmu krytycznego, nie „brak trendu”. Przypadek w danych testowych.
- **K6-U2 Słowa zakazane.** Test ma objąć teksty widoczne (tytuły, opisy, legendy, mapowania wartości), nie identyfikatory; jeśli trafi na uzasadnione słowo w starszym pulpicie – lista wyjątków w teście z komentarzem, nie zmiana sensu tekstu.
- **K6-U3 Kolory.** `data` nigdy czerwony (jak „brak danych” w etapie 4); `source = replay` widoczny w tabelach i w historii przejść (np. kursywa / dopisek), żeby było jasne, które zdarzenia otwarto przy wdrożeniu.
- **K6-U4 Raport k6:** czasy zapytań dla 90 d, `memory.peak` Grafany po zrzutach, liczba paneli z `prod_panels.py` i błędów, lista zrzutów `docs/images/etap5/` z nazwami.
