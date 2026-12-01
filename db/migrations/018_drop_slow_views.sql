-- 018_drop_slow_views: usunięcie wolnych widoków energy_1m_calc (003) i reactive_1h_calc (008) – E4-k6, K6-U4 z etapu 3.
-- Zastępują je funkcje z zakresem czasu energy_1m_calc_range / reactive_1h_calc_range (015): te same kolumny i wzory, LAG tylko
-- w zakresie (widoki liczyły LAG po całej historii – na roku danych ok. 20 s, ponad limit app_reader 10 s).
-- Sprawdzone przed usunięciem (1.12.2026, produkcja): żaden widok ani funkcja od nich nie zależy (pg_depend, pg_proc.prosrc),
-- nie używają ich pulpity Grafany, usługi ani skrypty ops (grep w repo). Widoki energy_1h_calc, energy_daily_check i pump_1m_calc
-- zostają (używane przez pulpity).
-- Bez CASCADE: gdyby coś jednak od nich zależało, migracja przerwie się zamiast usunąć zależny obiekt.
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

DROP VIEW IF EXISTS energy_1m_calc;
DROP VIEW IF EXISTS reactive_1h_calc;
