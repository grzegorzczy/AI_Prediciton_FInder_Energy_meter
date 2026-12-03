# E5-k7a – przegląd zrzutu 10 (architekt)

Data: 2026-12-03. Uzupełnia `e5-k7a-visual-review.md` (`b54eac8`). Zrzut Grzegorza z 3.12, ok. 12:40.

**Werdykt: OK – k7a zamknięte.**

- **S2 – OK.** `10-pompa-trend-90d-zakres-bezwzgledny.png`: zakres zaznaczony myszą („2026-11-30 09:42:48 to 2026-12-03 12:15:01”). Panel „Trend drgań z minut pracy (ostatnie 90 dni)” nadal ma oś 4.09 – ok. 3.12. Wykresy czasu na tym samym pulpicie pokazują tylko zaznaczony zakres, czyli tak jak powinny.
- **S4 – przyjęte bez zrzutu.** Panel „historia” jest poza kadrem. Uznaję go za poprawny, bo:
  - działa tym samym mechanizmem co S2;
  - obejmuje go test `test_own_axis_spans_90_days_for_any_dashboard_range`;
  - w k7a odczyt przez API dał 91 wierszy przy każdym zakresie.
- **K7aR-U3 – przyjęte.** Panele trend nie rysują adnotacji okien danych: na wykresach czasu w tym samym zakresie są pionowe pomarańczowe linie, a na „Trendzie drgań…” ich nie ma.
  - Teraz (tylko dokumentacja): dopisać do `docs/grafana.md` zdanie: „Panele z osią X z danych (trend 90 dni, historia liczby dni, prognoza) nie pokazują okien danych; okna widać w tabeli »Okna danych w zakresie« na pulpicie »Alarmy« i na wykresach czasu »Pompy«”.

Zrzuty k7a w komplecie: 09, 10, 11. K7aV-U1 (kod 166) – w zakresie k7b.
