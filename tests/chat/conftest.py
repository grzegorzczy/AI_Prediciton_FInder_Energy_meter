"""Testy usługi chat (etap 6A, k1): bez bazy i bez modelu. Kod usługi z services/chat/src."""
from __future__ import annotations

import sys

import pytest
import yaml

from dbtools import REPO

sys.path.insert(0, str(REPO / "services" / "chat" / "src"))

CHAT = REPO / "config" / "chat.yaml"
DEVICES = REPO / "config" / "devices.yaml"
SITE = REPO / "config" / "site.yaml"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@pytest.fixture
def raws():
    return read(CHAT), read(DEVICES), read(SITE)


@pytest.fixture(scope="session")
def cfg():
    from chat.config import load_config
    return load_config(CHAT, DEVICES, SITE)
