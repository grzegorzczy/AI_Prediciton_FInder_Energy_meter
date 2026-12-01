-- 019_condition: etap 5 – ocena stanu maszyn (e5-decyzje.md D1–D12, e5-k0-review odpowiedzi 1–7, K0-U1…U5, K1R-U4, review k2).
-- Liczy usługa analytics (D8; konto app_analytics), Grafana i czat tylko czytają (app_reader).
-- Język (zasada twarda 8): trend = „szacowana liczba dni (kalendarzowych) do przekroczenia progu” z przedziałem; Isolation Forest =
-- „odchylenie od stanu zdrowego”. Brak danych i błąd komunikacji to nie anomalia maszyny (kategoria `data`, nie `machine`).
-- Przebieg wsteczny (W1 review k2, wariant a): liczy zakres od nowa – usuwa wiersze zakresu (obu pochodzeń) i wstawia wyliczone;
-- `source` (live / replay) opisuje pochodzenie wiersza, nie wersję. Stąd DELETE dla analytics na wynikach i zdarzeniach.
-- Nie edytuj po zastosowaniu: zmianę wprowadza nowa migracja.

-- Metadane modelu IF – model bez pliku (odpowiedź 3): nauka deterministyczna przy starcie z okna nauki; wersja = skrót bloku
-- `anomaly`, okna nauki i wersji scikit-learn (K1R-U4) – inna biblioteka = nowa wersja, nie po cichu inny wynik.
CREATE TABLE anomaly_models (
    model_version     TEXT             NOT NULL,
    device_id         TEXT             NOT NULL REFERENCES devices (device_id),
    train_from        DATE             NOT NULL,                -- pierwsza doba lokalna okna nauki
    train_to          DATE             NOT NULL,                -- doba po oknie nauki: [train_from, train_to)
    train_minutes     INTEGER          NOT NULL CHECK (train_minutes > 0),   -- minuty do oceny użyte do nauki
    expected_minutes  INTEGER          NOT NULL CHECK (expected_minutes > 0),-- minuty pracy oczekiwane w oknie (K0-U4)
    features          TEXT[]           NOT NULL CHECK (cardinality(features) > 0),
    quantile          DOUBLE PRECISION NOT NULL CHECK (quantile > 0.5 AND quantile < 1),   -- 0,995 z configu
    threshold         DOUBLE PRECISION NOT NULL,                -- kwantyl (1 − quantile) = 0,005 score_samples okresu nauki
    n_estimators      INTEGER          NOT NULL CHECK (n_estimators > 0),
    random_state      INTEGER          NOT NULL,
    sklearn_version   TEXT             NOT NULL,
    config_version    TEXT             NOT NULL,                -- condition_version configu
    created_at        TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, model_version),                     -- ta sama wersja bloku dla dwóch pomp = dwa modele (D2 review k2)
    CONSTRAINT anomaly_models_window CHECK (train_to > train_from)
);
COMMENT ON TABLE anomaly_models IS 'Etap 5: wersje modelu Isolation Forest (metadane; model odtwarzany deterministycznie).';

-- Wynik Isolation Forest na minutę oceny × urządzenie (odpowiedź 2: minuta, nie okno 10 min). Tylko minuty do oceny (D3: praca,
-- bez rozgrzewania, bez braków danych) – brak wiersza = minuta nie oceniana, nigdy „zdrowa”.
CREATE TABLE anomaly_scores (
    bucket          TIMESTAMPTZ      NOT NULL,                 -- początek minuty (UTC)
    device_id       TEXT             NOT NULL REFERENCES devices (device_id),
    model_version   TEXT             NOT NULL,                 -- anomaly_models.model_version (K1R-U4)
    score           DOUBLE PRECISION NOT NULL,                 -- score_samples: niżej = dalej od stanu zdrowego
    threshold       DOUBLE PRECISION NOT NULL,                 -- próg modelu: kwantyl 0,005 score_samples okresu nauki (99,5 % minut
                                                               -- nauki ma wynik wyższy, czyli jest „po stronie zdrowej”)
    is_outside      BOOLEAN          NOT NULL,                 -- score < threshold
    features        JSONB            NOT NULL,                 -- wartości cech minuty (mediana krocząca 15 min – odpowiedź 4)
    source          TEXT             NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'replay')),
    computed_at     TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, bucket),
    CONSTRAINT anomaly_scores_outside CHECK (is_outside = (score < threshold)),
    CONSTRAINT anomaly_scores_model FOREIGN KEY (device_id, model_version) REFERENCES anomaly_models (device_id, model_version)
);
SELECT create_hypertable('anomaly_scores', 'bucket', chunk_time_interval => INTERVAL '7 days');
ALTER TABLE anomaly_scores SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'device_id',
    timescaledb.compress_orderby = 'bucket'
);
SELECT add_compression_policy('anomaly_scores', INTERVAL '14 days');
SELECT add_retention_policy('anomaly_scores', INTERVAL '365 days');
COMMENT ON TABLE anomaly_scores IS
    'Etap 5: odchylenie od stanu zdrowego (Isolation Forest) na minutę oceny i urządzenie (usługa analytics).';

-- Trend do progu na dobę lokalną × urządzenie × wielkość (odpowiedź 1). Statusy:
--   ok             – szacowana liczba dni z przedziałem (dolna granica skończona; górna 'Infinity', gdy część losowań bootstrapu
--                    nie ma wzrostu – przedział otwarty z góry);
--   no_trend       – bez wyniku, z powodem (D4: nachylenie ≤ 0, za mało dób, słabe dopasowanie) – bez zmyślonej liczby dni;
--   target_reached – mediana doby już ≥ progu: prognoza do progu straciła sens (K0-U2, W2 review k2).
CREATE TABLE trend_daily (
    local_day              DATE             NOT NULL,
    device_id              TEXT             NOT NULL REFERENCES devices (device_id),
    metric                 TEXT             NOT NULL CHECK (metric IN ('vibration')),
    target                 DOUBLE PRECISION NOT NULL,           -- próg, do którego liczony jest trend (D4: vibration.crit)
    day_median             DOUBLE PRECISION,                    -- mediana doby z minut do oceny (NULL: doba bez pracy)
    eval_minutes           INTEGER          NOT NULL CHECK (eval_minutes >= 0),
    window_from            DATE,                                -- pierwsza doba pracy okna (14 dób pracy)
    window_days            INTEGER          CHECK (window_days >= 0),
    slope_per_day          DOUBLE PRECISION,                    -- nachylenie ln(mediana) na dobę
    r2                     DOUBLE PRECISION CHECK (r2 IS NULL OR (r2 >= 0 AND r2 <= 1)),
    fitted                 DOUBLE PRECISION,                    -- wartość z dopasowania na tę dobę
    days_to_target         DOUBLE PRECISION,                    -- szacowana liczba dni (kalendarzowych) do przekroczenia progu
    days_lower             DOUBLE PRECISION,                    -- dolna granica przedziału (pesymistyczna, skończona)
    days_upper             DOUBLE PRECISION,                    -- górna granica przedziału ('Infinity' = otwarty z góry)
    interval_floor_applied BOOLEAN          NOT NULL DEFAULT FALSE,   -- P5: przedział poszerzony do ± max(10 %, 1 doba)
    interval_clamped       BOOLEAN          NOT NULL DEFAULT FALSE,   -- K2R-U4: przedział domknięty do wyniku dopasowania
                                                                      -- (percentyle bootstrapu go nie zawierały)
    status                 TEXT             NOT NULL CHECK (status IN ('ok', 'no_trend', 'target_reached')),
    reason                 TEXT             CHECK (reason IN ('slope', 'too_few_days', 'weak_fit')),
    source                 TEXT             NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'replay')),
    config_version         TEXT             NOT NULL,
    computed_at            TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, metric, local_day),
    CONSTRAINT trend_daily_result CHECK ((status = 'ok') = (days_to_target IS NOT NULL)),
    CONSTRAINT trend_daily_reason CHECK ((status = 'no_trend') = (reason IS NOT NULL)),
    CONSTRAINT trend_daily_interval CHECK (CASE WHEN status = 'ok'
        THEN days_lower IS NOT NULL AND days_upper IS NOT NULL AND days_lower < 'Infinity'::float8
             AND days_lower <= days_to_target AND days_to_target <= days_upper
        ELSE days_lower IS NULL AND days_upper IS NULL END),
    CONSTRAINT trend_daily_lower CHECK (days_lower >= 0 AND days_to_target >= 0)   -- K2R-U2: liczba dni nie jest ujemna
);
COMMENT ON TABLE trend_daily IS
    'Etap 5: szacowana liczba dni (kalendarzowych) do przekroczenia progu z przedziałem, na dobę (usługa analytics).';

-- Zdarzenia (D6, D7). Jedno otwarte zdarzenie na urządzenie × rodzaj (indeks niżej, oba pochodzenia); eskalacja w tym samym
-- wierszu – `severity` = najwyższy osiągnięty poziom, przejścia w details.transitions (K0-U1). Zamknięcie z histerezą (D7, K0-U2),
-- powód w details.close_reason. Kategoria `data` (D10) = stan toru danych (PLC, licznik, bieg jałowy, brak modelu) – nie maszyny.
CREATE TABLE events (
    id               BIGSERIAL        PRIMARY KEY,
    device_id        TEXT             NOT NULL REFERENCES devices (device_id),
    category         TEXT             NOT NULL CHECK (category IN ('machine', 'data')),
    kind             TEXT             NOT NULL CHECK (kind IN ('vibration', 'temperature', 'trend', 'anomaly',
                                                               'model_unavailable', 'plc_offline', 'meter_errors', 'idle_waste')),
    severity         TEXT             NOT NULL CHECK (severity IN ('info', 'warning', 'alarm', 'critical')),
    opened_at        TIMESTAMPTZ      NOT NULL,
    updated_at       TIMESTAMPTZ      NOT NULL,
    closed_at        TIMESTAMPTZ,
    value_worst      DOUBLE PRECISION,                          -- najgorsza wartość w trakcie (D7)
    threshold        DOUBLE PRECISION,                          -- próg najwyższego osiągniętego poziomu
    unit             TEXT,
    message          TEXT             NOT NULL,                 -- po polsku, zgodnie z zasadą 8
    details          JSONB            NOT NULL DEFAULT '{}'::jsonb,
    acknowledged_at  TIMESTAMPTZ,                               -- potwierdzenie – etap 6/7 (D7)
    source           TEXT             NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'replay')),   -- odpowiedź 7
    config_version   TEXT             NOT NULL,
    CONSTRAINT events_updated CHECK (updated_at >= opened_at),
    CONSTRAINT events_closed CHECK (closed_at IS NULL OR closed_at >= opened_at),
    CONSTRAINT events_category_kind CHECK ((category = 'data') = (kind IN ('model_unavailable', 'plc_offline', 'meter_errors',
                                                                          'idle_waste')))
);
CREATE UNIQUE INDEX events_one_open_per_device_kind ON events (device_id, kind) WHERE closed_at IS NULL;   -- D7, bez duplikatów
CREATE INDEX events_opened_at ON events (opened_at DESC);
CREATE INDEX events_closed_at ON events (closed_at DESC) WHERE closed_at IS NOT NULL;                   -- „Alarmy”: zamknięte
COMMENT ON TABLE events IS 'Etap 5: zdarzenia stanu maszyn i diagnostyki danych z cyklem życia (usługa analytics).';

-- Stan śledzenia zdarzeń (k4; W4, W5 review k3): ostatnia przetworzona minuta albo doba i ciąg w toku (np. 40 z 60 minut poza
-- progiem IF) na urządzenie × śledzenie. Bez tego ponowne przetworzenie zapasu minut po restarcie mogłoby otworzyć zamknięte
-- zdarzenie albo podwoić liczniki. `tracker`: rodzaj zdarzenia albo `pump_minutes` (znacznik przetworzonych minut pompy).
-- Tabela techniczna usługi (jak data_windows) – Grafana jej nie pokazuje; przebieg wsteczny kasuje stan i liczy od nowa.
CREATE TABLE condition_state (
    device_id     TEXT         NOT NULL REFERENCES devices (device_id),
    tracker       TEXT         NOT NULL CHECK (tracker IN ('vibration', 'temperature', 'trend', 'anomaly', 'model_unavailable',
                                                           'plc_offline', 'meter_errors', 'idle_waste', 'pump_minutes')),
    last          TEXT,                                  -- ISO: minuta UTC (2026-12-01T09:00:00+00:00) albo doba (2026-12-01)
    streak        INTEGER      NOT NULL DEFAULT 0 CHECK (streak >= 0),
    streak_since  TEXT,                                  -- początek ciągu w toku (ISO)
    note          TEXT,                                  -- np. przyczyna braku danych z PLC na początku ciągu
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, tracker)
);
COMMENT ON TABLE condition_state IS 'Etap 5: stan śledzenia zdarzeń usługi analytics (techniczna; odtwarzanie po restarcie).';

-- Uprawnienia: analytics czyta dane pompy (D3) i zapisuje tylko własne tabele; DELETE tylko tam, gdzie przebieg wsteczny liczy
-- zakres od nowa (wariant a); modele – tylko dopisywanie (nowa wersja = nowy wiersz). Reader tylko czyta.
GRANT SELECT ON pump_1m, pump_1m_calc TO app_analytics;
GRANT SELECT, INSERT, UPDATE, DELETE ON anomaly_scores, trend_daily, events, condition_state TO app_analytics;
GRANT SELECT, INSERT ON anomaly_models TO app_analytics;
GRANT USAGE, SELECT ON SEQUENCE events_id_seq TO app_analytics;
GRANT SELECT ON anomaly_scores, anomaly_models, trend_daily, events, condition_state TO app_reader;
