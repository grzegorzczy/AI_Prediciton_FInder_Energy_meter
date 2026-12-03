"""Isolation Forest (D5): „odchylenie od stanu zdrowego” – nie diagnoza i nie „przewidywanie awarii” (zasada 8). Funkcje
czyste, bez bazy.

- Model bez pliku (odpowiedź 3 review k0): nauka deterministyczna (`random_state`) z okna nauki przy starcie usługi.
- Wersja modelu = skrót bloku `anomaly` (z oknem nauki) i wersji scikit-learn (K1R-U4): inna biblioteka = nowa wersja.
- Cechy = mediana krocząca 15 min minut do oceny – ta sama transformacja przy nauce i ocenie (odpowiedź 4).
- Próg = kwantyl (1 − quantile) wyników `score_samples` okresu nauki: przy quantile 0,995 99,5 % minut nauki ma wynik wyższy.
  Niższy wynik = dalej od stanu zdrowego.
- K0-U4: gdy w oknie nauki jest mniej minut do oceny niż `min_train_coverage` × oczekiwane – model niedostępny (zdarzenie `data`).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Sequence
from zoneinfo import ZoneInfo

import numpy as np

from .condition import EvalMinute, PumpMinute
from .condition_config import Anomaly, ConditionConfig


def sklearn_version() -> str:
    import sklearn
    return sklearn.__version__


def model_version(cfg: ConditionConfig, timezone: ZoneInfo, sk_version: str, np_version: str | None = None) -> str:
    """Skrót wszystkiego, co zmienia model (K1R-U4, W2 review k3): cechy, okno nauki ze strefą czasu doby lokalnej, parametry
    lasu i progu, blok `evaluation` (rozgrzewanie, okno mediany – dane nauki), wersje scikit-learn i numpy. Bez
    `info_after_min` (reguła zdarzenia, nie model)."""
    a = cfg.anomaly
    text = json.dumps({"features": list(a.features), "train_from": a.train_from, "train_days": a.train_days,
                       "min_train_coverage": a.min_train_coverage, "quantile": a.quantile, "n_estimators": a.n_estimators,
                       "random_state": a.random_state, "evaluation": asdict(cfg.evaluation), "timezone": str(timezone),
                       "sklearn": sk_version, "numpy": np_version or np.__version__}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def train_window(cfg: Anomaly, timezone: ZoneInfo) -> tuple[datetime, datetime]:
    """[początek, koniec) okna nauki w UTC – doby lokalne [train_from, train_to)."""
    a = datetime(cfg.train_from.year, cfg.train_from.month, cfg.train_from.day, tzinfo=timezone)
    b = datetime(cfg.train_to.year, cfg.train_to.month, cfg.train_to.day, tzinfo=timezone)
    return a.astimezone(ZoneInfo("UTC")), b.astimezone(ZoneInfo("UTC"))


def expected_minutes(rows: Sequence[PumpMinute], train_minutes: int, start: datetime, end: datetime,
                     need: Sequence[str] = ()) -> int:
    """Oczekiwane minuty okna nauki (K0-U4, D6 review k3): minuty użyte do nauki (`train_minutes` – minuty do oceny z pełną
    medianą) + minuty, które mogły być pracą, a nie mają danych: bez wiersza, bez próbek obrotów albo praca z brakiem którejś
    wielkości `need` (błąd komunikacji czujnika). Po retencji `pump_1m` (1 rok) wierszy nie ma wcale – pokrycie 0, model
    niedostępny."""
    total = int((end - start) / timedelta(minutes=1))
    inside = [r for r in rows if start <= r.bucket < end]
    unknown = sum(1 for r in inside if r.state == "unknown")
    incomplete = sum(1 for r in inside if r.state == "run" and any(r.values.get(f) is None for f in need))
    return train_minutes + (total - len(inside)) + unknown + incomplete


def feature_matrix(minutes: Sequence[EvalMinute], features: Sequence[str]) -> tuple[list[EvalMinute], np.ndarray]:
    """Minuty z pełnym oknem mediany i macierz cech (kolejność `features`)."""
    used = [m for m in minutes if m.medians is not None]
    x = np.array([[m.medians[f] for f in features] for m in used], dtype=float).reshape(len(used), len(features))
    return used, x


@dataclass(frozen=True)
class Model:
    version: str
    estimator: Any                 # sklearn.ensemble.IsolationForest
    threshold: float
    train_minutes: int
    expected_minutes: int
    features: tuple[str, ...]


@dataclass(frozen=True)
class Unavailable:
    """K0-U4: brak modelu – usługa działa dalej (progi i trend bez zmian), zdarzenie diagnostyki danych."""
    version: str
    train_minutes: int
    expected_minutes: int
    reason: str                    # coverage – za mało minut do oceny w oknie nauki; window_open – okno nauki jeszcze trwa (K7-U3)


def train(minutes: Sequence[EvalMinute], cfg: Anomaly, version: str, expected: int) -> Model | Unavailable:
    used, x = feature_matrix(minutes, cfg.features)
    if expected <= 0 or len(used) < cfg.min_train_coverage * expected or len(used) < 2:
        return Unavailable(version, len(used), max(expected, 0), "coverage")
    from sklearn.ensemble import IsolationForest     # import ciężki (ok. 45 MiB) – dopiero gdy potrzebny
    est = IsolationForest(n_estimators=cfg.n_estimators, random_state=cfg.random_state).fit(x)
    threshold = float(np.quantile(est.score_samples(x), 1.0 - cfg.quantile))
    return Model(version, est, threshold, len(used), expected, tuple(cfg.features))


@dataclass(frozen=True)
class Score:
    bucket: datetime
    score: float
    is_outside: bool
    features: dict[str, float]


def score(model: Model, minutes: Sequence[EvalMinute]) -> list[Score]:
    """Wynik na minutę oceny z pełnym oknem mediany (wiersze `anomaly_scores`); pozostałe minuty bez wyniku."""
    used, x = feature_matrix(minutes, model.features)
    if not used:
        return []
    s = model.estimator.score_samples(x)
    return [Score(m.bucket, float(v), bool(v < model.threshold), {f: m.medians[f] for f in model.features})
            for m, v in zip(used, s)]
