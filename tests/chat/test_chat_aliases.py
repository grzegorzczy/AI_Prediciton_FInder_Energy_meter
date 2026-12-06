"""E6-k1: aliasy urządzeń z odmianą (D2) – id istnieją, każde urządzenie ma alias, żaden alias nie wskazuje dwóch celów."""
from __future__ import annotations

import pytest

from chat.aliases import ALL, AliasIndex, compile_pattern, conflicts, normalize
from chat.errors import ConfigError


def test_every_alias_id_exists_and_every_device_has_an_alias(cfg, raws):
    chat, _, _ = raws
    ids = set(cfg.devices)
    assert set(chat["aliases"]) - {ALL} <= ids
    assert ids <= set(chat["aliases"])


def test_each_alias_text_finds_only_its_own_target(cfg):
    # niezależnie od `conflicts`: sam tekst aliasu (bez '*') przepuszczony przez find wskazuje wyłącznie swój cel
    for p in cfg.aliases.patterns:
        sample = " ".join(w for w, _ in p.words)
        assert [h.target for h in cfg.aliases.find(sample)] == [p.target], p.alias


@pytest.mark.parametrize("question, expected", [
    ("Ile energii zużył wczoraj pasteryzator?", ["sim_pasteryzator"]),
    ("A ile zużycie pasteryzatora w tym tygodniu?", ["sim_pasteryzator"]),
    ("Jaka jest temperatura łożyska w pompie?", ["sim_pump_p101"]),
    ("Pokaż zdarzenia pompy P-101 z ostatnich 30 dni.", ["sim_pump_p101"]),
    ("stan P101", ["sim_pump_p101"]),
    ("ile prądu bierze p 101", ["sim_pump_p101"]),
    ("Ile kosztowała energia chłodni w strefie szczytowej?", ["sim_chlodnia"]),
    ("zuzycie chlodni wczoraj", ["sim_chlodnia"]),                       # bez polskich znaków
    ("Agregatu chłodniczego moc", ["sim_chlodnia"]),
    ("Ile minut pakowaczka była na biegu jałowym?", ["sim_pakowaczka"]),
    ("Co się działo na pakowaczce?", ["sim_pakowaczka"]),                # odmiana k → c
    ("mieszalnikiem i mieszalnika", ["sim_mieszalnik"]),
    ("Najniższe napięcie na liczniku Finder", ["finder_7m24_1"]),
    ("napięcie na 7M.24", ["finder_7m24_1"]),
    ("dane z prawdziwego licznika", ["finder_7m24_1"]),
    ("Porównaj pasteryzator i mieszalnik", ["sim_pasteryzator", "sim_mieszalnik"]),
    ("Ile prądu zużyła maszyna w zeszłym tygodniu?", []),                # brak urządzenia → dopytanie (Q20)
    ("Ile zużył licznik?", []),                                          # samo „licznik” niejednoznaczne – bez zgadywania
])
def test_find_devices_with_inflection(cfg, question, expected):
    assert cfg.aliases.devices(question) == expected


@pytest.mark.parametrize("question", ["Ile kosztowała energia wszystkich maszyn w listopadzie?", "zużycie całego zakładu",
                                      "Jaki jest teraz stan wszystkich urządzeń?", "na wszystkich licznikach"])
def test_all_aliases(cfg, question):
    assert cfg.aliases.mentions_all(question)
    assert cfg.aliases.devices(question) == []


def test_which_machine_is_not_all(cfg):
    assert not cfg.aliases.mentions_all("Która maszyna zużyła najwięcej energii?")


def test_normalize():
    assert normalize("Łożysko CHŁODNI, P-101!") == "lozysko chlodni p 101"
    assert normalize("  7M.24  ") == "7m 24"


def test_pattern_rules():
    with pytest.raises(ConfigError, match="krótszy"):
        compile_pattern("x", "cał*")
    with pytest.raises(ConfigError, match="tylko na końcu"):
        compile_pattern("x", "po*mpa")
    with pytest.raises(ConfigError, match="pusty"):
        compile_pattern("x", " * ")


def test_index_rejects_unknown_id_missing_device_and_conflicts():
    ids = {"a", "b"}
    with pytest.raises(ConfigError, match="nie ma takiego urządzenia"):
        AliasIndex({"a": ["alfa"], "b": ["beta"], "c": ["gamma"]}, ids)
    with pytest.raises(ConfigError, match="bez aliasu"):
        AliasIndex({"a": ["alfa"]}, ids)
    with pytest.raises(ConfigError, match="to samo"):
        AliasIndex({"a": ["pomp*"], "b": ["pompa"]}, ids)                 # „pompa” pasuje do obu
    with pytest.raises(ConfigError, match="to samo"):
        AliasIndex({"a": ["licznik*"], "b": ["liczni*"]}, ids)           # dwa początki, jeden zawiera drugi
    with pytest.raises(ConfigError, match="niepusta"):
        AliasIndex({"a": [], "b": ["beta"]}, ids)
    idx = AliasIndex({"a": ["alfa*"], "b": ["beta gamma"]}, ids)
    with pytest.raises(ConfigError, match="to samo"):
        AliasIndex({"a": ["pomp*"], "b": ["pompa p 102"]}, ids)          # W3: różna liczba słów – „pompy P-102” → tylko a
    assert conflicts(compile_pattern("a", "pomp*"), compile_pattern("b", "druga pompa p 102"))
    assert not conflicts(compile_pattern("a", "pomp*"), compile_pattern("b", "p 102"))
    hits = idx.find("beta gamma i alfami, znowu alfa")
    assert [h.target for h in hits] == ["b", "a"]                         # kolejność wystąpienia, jedno trafienie na cel
    assert (hits[1].start, hits[1].end) == (3, 4)


def test_longer_hit_of_another_target_wins_and_partial_overlap_stays():
    idx = AliasIndex({"all": ["wszystk* pomp*"], "p": ["pomp*"], "m": ["mieszalnik*"]}, {"p", "m"})
    assert [h.target for h in idx.find("stan wszystkich pomp")] == ["all"]          # „pomp” zawarte w dłuższym trafieniu
    assert [h.target for h in idx.find("pompa i mieszalnik")] == ["p", "m"]
    real = AliasIndex({"all": ["wszystk* licznik*"], "f": ["licznik* prawdziw*"]}, {"f"})
    assert [h.target for h in real.find("wszystkie liczniki prawdziwe")] == ["all", "f"]   # częściowe nakładanie → dopytanie
