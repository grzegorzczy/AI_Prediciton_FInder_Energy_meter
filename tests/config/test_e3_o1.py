"""E3-O1 (E4-k1): sekcja główna devices.yaml – zły typ lub zakres daje ConfigError z miejscem w collectorze i ingeście
(wcześniej ValueError/TypeError z int()/float() albo cicha akceptacja, np. poll_interval_s: "1" lub port 70000)."""
from __future__ import annotations

import copy

import pytest
import yaml

from collector.config import ConfigError as CollectorConfigError
from collector.config import load_config_dict as collector_load
from dbtools import REPO
from ingest.config import ConfigError as IngestConfigError
from ingest.config import load_config_dict as ingest_load


@pytest.fixture(scope="module")
def raw():
    with open(REPO / "config" / "devices.yaml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_repo_config_still_loads_unchanged(raw):
    cfg = collector_load(copy.deepcopy(raw))
    assert cfg.plc.port == 502 and cfg.plc.poll_interval_s == 1.0 and cfg.meters[0].block_base == 10
    ing = ingest_load(copy.deepcopy(raw))
    assert ing.devices["finder_7m24_1"].meta["poll_interval_s"] == 1.0
    assert ing.devices["finder_7m24_1"].meta["energy_resolution_wh"] == 100.0
    assert ing.devices["plc-01"].meta["map_versions"] == [1, 2]


def _finder_profile(r):
    return r["profiles"][r["devices"][0]["profile"]]


# (opis, zmiana, fragment komunikatu collectora, czy ingest też musi odrzucić)
CASES = [
    ("port tekst", lambda r: r["plc"].update(port="502"), "plc.port", False),
    ("port poza zakresem", lambda r: r["plc"].update(port=70000), "plc.port", False),
    ("unit_id bool", lambda r: r["plc"].update(unit_id=True), "plc.unit_id", False),
    ("poll 0", lambda r: r["plc"].update(poll_interval_s=0), "plc.poll_interval_s", True),
    ("poll tekst", lambda r: r["plc"].update(poll_interval_s="1"), "plc.poll_interval_s", True),
    ("poll NaN", lambda r: r["plc"].update(poll_interval_s=float("nan")), "plc.poll_interval_s", True),
    ("timeout ujemny", lambda r: r["plc"].update(timeout_s=-2), "plc.timeout_s", False),
    ("reconnect max < initial", lambda r: r["plc"]["reconnect"].update(max_s=0.5), "max_s", False),
    ("read.count > 125", lambda r: r["plc"]["read"].update(count=200), "plc.read.count", False),
    ("read.start 2.5", lambda r: r["plc"]["read"].update(start=2.5), "plc.read.start", False),
    ("heartbeat_timeout tekst", lambda r: r["plc"].update(heartbeat_timeout_s="5s"), "heartbeat_timeout_s", False),
    ("map_versions tekst", lambda r: r["plc"].update(map_versions=["2"]), "map_versions", True),
    ("block_base ujemny", lambda r: r["devices"][0].update(block_base=-1), "block_base", True),
    ("block_base tekst", lambda r: r["devices"][0].update(block_base="10"), "block_base", True),
    ("offset tekst", lambda r: _finder_profile(r)["metrics"]["voltage"].update(offset="16"), "offset", False),
    ("block_size 0", lambda r: _finder_profile(r).update(block_size=0), "block_size", False),
    ("mantysa float", lambda r: _finder_profile(r)["energy"]["energy_import_wh"].update(mantissa=24.0), "mantissa", False),
    ("rozdzielczość tekst", lambda r: _finder_profile(r)["energy"]["energy_import_wh"].update(resolution_wh="100"), None, True),
    ("devices jako słownik", lambda r: r.update(devices={"a": 1}), "", True),
    ("profiles jako lista", lambda r: r.update(profiles=[1]), "", True),
    ("urządzenie jako tekst", lambda r: r["devices"].append("finder_2"), "", True),
    ("metryki profilu jako lista", lambda r: _finder_profile(r).update(metrics=[1, 2]), "nieprawidłowa struktura", False),
    ("sim poll tekst", lambda r: r["simulator"].update(poll_interval_s="1"), None, True),
    ("sim rated_kw tekst", lambda r: r["simulator"]["devices"][0].update(rated_kw="18"), None, True),
]


@pytest.mark.parametrize("name, mutate, where, ingest_too", CASES, ids=[c[0] for c in CASES])
def test_bad_main_section_gives_config_error(raw, name, mutate, where, ingest_too):
    bad = copy.deepcopy(raw)
    mutate(bad)
    if where is not None:
        with pytest.raises(CollectorConfigError) as info:
            collector_load(copy.deepcopy(bad))
        assert where in str(info.value), str(info.value)
    if ingest_too:
        with pytest.raises(IngestConfigError):
            ingest_load(copy.deepcopy(bad))
