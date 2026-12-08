"""k4, zasada twarda 8 (D8): słowa zakazane nigdy w odpowiedzi – wszystkie szablony, komunikaty routera i katalog odpowiedzi."""
from __future__ import annotations

import pytest

import samples
from chat import catalog, render, router
from chat.render import FORBIDDEN


def _texts(cfg) -> list[str]:
    out = []
    for r in samples.all_results():
        a = render.render(cfg, r, catalog.validate({"tool": r.tool, "args": r.args}))
        out.append(a.full_text())
    out += [render.refusal(reason, list(cfg.suggestions)).full_text() for reason in ("command", "off_topic")]
    out += [render.link_answer(e).full_text() for e in cfg.link_answers]
    out += [router.NOT_UNDERSTOOD, router.SQL_NOT_READY, render.PROVISIONAL_NOTE, render.SQL_NOTE, render.SQL_CANNOT,
            render.SQL_WAIT, render.WARMING_UP]
    out += [render.sql_answer(["dzien", "koszt_zl"], [(f"2026-11-0{i}", 1.5) for i in range(1, 4)], "SELECT 1").full_text()]
    out += [render.forecast_sentence(t) for t in samples.TRENDS.values()] + [render.forecast_sentence(None)]
    return out


def test_no_forbidden_phrase_in_any_template(cfg):
    for text in _texts(cfg):
        low = text.lower()
        assert not [p for p in FORBIDDEN if p in low], text


def test_forbidden_list_covers_rule_8():
    for phrase in ("awaria nastąpi", "przewidywanie awarii", "przewidujemy awarię"):
        assert phrase in FORBIDDEN


@pytest.mark.parametrize("text", ["Wynik: 3 (prognoza_awarii).", 'AS "Przewidywana awaria"', "AWARIA_NASTAPI"])
def test_wording_guard_sees_aliases_from_sql(text):
    with pytest.raises(ValueError):
        render.check_wording(text)


@pytest.mark.parametrize("phrase", FORBIDDEN)
def test_wording_guard_stops_forbidden_phrase(phrase):
    with pytest.raises(ValueError):
        render.check_wording(f"Uwaga: {phrase.upper()} w ciągu tygodnia.")
    with pytest.raises(ValueError):
        render.message(f"tekst z frazą {phrase}")
