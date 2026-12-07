"""k4: harness pytań (tests/chat_harness.py) na bazie `aip-test` z danymi tests/chat/tooldata.py.

* atrapa modelu (FakeProvider zwraca wywołania `fake` z tests/chat_questions.yaml) – cała ścieżka router → narzędzia → szablony
  bez modelu: każde pytanie przechodzi sprawdzenia (b)–(d) (D13; (a) i (b) na atrapie są z założenia, liczą się przy modelu);
* prawdziwy model (Z6, Z8) – tylko z CHAT_HARNESS_OLLAMA_URL (i CHAT_HARNESS_MODEL); wynik informacyjny, test nie ocenia trafności.
Zegar zamrożony (NOW z tooldata) – „teraz” narzędzi i zapytań referencyjnych to ta sama chwila.
"""
from __future__ import annotations

import os

import pytest

import chat_harness as H
from tooldata import NOW

from chat.llm.fake import FakeProvider
from chat.router import SQL_NOT_READY

QUESTIONS = H.load_questions()


@pytest.fixture(scope="module")
def fake_report(tools_db, cfg):
    _, admin, chat = tools_db
    provider = FakeProvider(H.fake_script(QUESTIONS))
    report = H.run_harness(cfg, provider, chat, admin, NOW, questions=QUESTIONS)
    print("\n" + report.text())
    return report


@pytest.mark.parametrize("qid", [q["id"] for q in QUESTIONS])
def test_question_on_fake_model(fake_report, qid):
    r = next(x for x in fake_report.results if x.id == qid)
    if r.pending:                                                  # Q18: ścieżka SQL w k5 – na razie uczciwy komunikat
        assert r.a and r.status == "error" and SQL_NOT_READY in r.answer, r.line()
        return
    assert r.passed, r.line()
    assert r.c is not None or qid in NO_NUMBERS, r.line()           # liczby sprawdzone wszędzie, gdzie odpowiedź je podaje


# Pytania bez liczb do porównania: odmowy, brak pomiaru energii, frazy sprawdzane tekstem (wariant pytania o to samo narzędzie)
NO_NUMBERS = {"R1", "R2", "R4", "Q19", "Q19a", "Q19b", "Q03a", "Q03b", "Q08b", "Q10a", "Q10b", "Q11a", "Q12a", "Q12b", "Q13a",
              "Q13b", "Q16b", "Q17b", "Q20b"}


def test_criterion_on_fake_model(fake_report):
    assert fake_report.criterion() == (19, 20)                    # wszystko poza Q18 (k5)
    assert len([r for r in fake_report.results if r.section == "variants"]) == 40


# --- prawdziwy model (Z6 / Z8) – informacyjnie ---------------------------------------------------------------------------------

@pytest.mark.model
@pytest.mark.skipif(not os.environ.get("CHAT_HARNESS_OLLAMA_URL"), reason="bez CHAT_HARNESS_OLLAMA_URL (Z6, Z8)")
def test_harness_on_real_model(tools_db, cfg):
    from chat import prompt
    from chat.llm.ollama import OllamaProvider

    _, admin, chat = tools_db
    llm = {**cfg.llm, "ollama_url": os.environ["CHAT_HARNESS_OLLAMA_URL"]}
    provider = OllamaProvider(llm, prompt.router_prefix(cfg), lambda q, h, now: prompt.router_suffix(cfg, q, h, now),
                              model=os.environ.get("CHAT_HARNESS_MODEL") or None, timeout_s=600)
    sections = tuple(os.environ.get("CHAT_HARNESS_SECTIONS", "questions,reserve").split(","))
    report = H.run_harness(cfg, provider, chat, admin, NOW, questions=QUESTIONS + H.load_holdout(), sections=sections)
    print("\n" + report.text())
    lat = sorted(r.latency_s for r in report.results)
    print(f"Czas odpowiedzi: mediana {lat[len(lat) // 2]:.1f} s, maks. {lat[-1]:.1f} s")
    assert report.results
