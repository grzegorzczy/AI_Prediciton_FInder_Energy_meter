"""Wczytanie i walidacja config/devices.yaml. Wszystkie adresy, rejestry i nazwy metryk pochodzą stąd (reguła 3)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .codec import TYPE_LENGTH

SEGMENT = re.compile(r"^[A-Za-z0-9_-]+$")
METRIC = re.compile(r"^[a-z0-9_]+$")
SOURCES = ("real", "sim")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class FieldSpec:
    offset: int
    type: str
    unit: str = ""
    metric: str | None = None          # brak = pole tylko do logu / oceny, nie publikujemy
    omit_value: int | None = None      # wartość wskaźnikowa, przy której metryki nie publikujemy
    since: int = 1                     # najniższa wersja mapy, od której pole jest publikowane (v2: since 2)
    valid_range: tuple[float, float] | None = None   # filtr wiarygodności (nie dane katalogowe): spoza zakresu = nie publikujemy


@dataclass(frozen=True)
class EnergySpec:
    metric: str
    mantissa: int
    exponent: int
    unit: str
    since: int = 1


@dataclass(frozen=True)
class Profile:
    block_size: int
    status: FieldSpec
    error_code: FieldSpec | None
    error_count: FieldSpec | None
    data_age: FieldSpec | None
    metrics: dict[str, FieldSpec]
    energy: dict[str, EnergySpec]
    serial_offset: int
    serial_registers: int


@dataclass(frozen=True)
class MeterConfig:
    device_id: str
    name: str
    source: str
    profile: Profile
    block_base: int
    serial: str


@dataclass(frozen=True)
class PlcConfig:
    device_id: str
    name: str
    source: str
    host: str
    port: int
    unit_id: int
    read_start: int
    read_count: int
    poll_interval_s: float
    timeout_s: float
    reconnect_initial_s: float
    reconnect_max_s: float
    map_versions: tuple[int, ...]       # wersje mapy akceptowane w rejestrze map_version (v1 i v2 jednocześnie)
    map_version_offset: int
    heartbeat_offset: int
    heartbeat_timeout_s: float
    link_metric: str


@dataclass(frozen=True)
class Config:
    site: str
    line: str
    plc: PlcConfig
    meters: tuple[MeterConfig, ...]


def _require(mapping: dict, key: str, where: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping:
        raise ConfigError(f"brak pola '{key}' w sekcji {where}")
    return mapping[key]


def _int(value: Any, where: str, lo: int = 0, hi: int = 0xFFFF) -> int:
    """E3-O1: liczba całkowita w zakresie (nie bool, nie tekst, nie 2.5); inaczej ConfigError z miejscem."""
    if type(value) is not int or not lo <= value <= hi:
        raise ConfigError(f"{where}: {value!r}, wymagana liczba całkowita {lo}–{hi}")
    return value


def _seconds(value: Any, where: str) -> float:
    """E3-O1: dodatnia, skończona liczba sekund (int albo float, nie bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{where}: {value!r}, wymagana dodatnia liczba sekund")
    return float(value)


def _since(raw: dict, where: str) -> int:
    since = raw.get("since", 1)
    if isinstance(since, bool) or not isinstance(since, int) or since < 1:
        raise ConfigError(f"{where}: since musi być liczbą całkowitą >= 1")
    return since


def _field(raw: dict, where: str, with_unit: bool = False) -> FieldSpec:
    kind = _require(raw, "type", where)
    if kind not in TYPE_LENGTH:
        raise ConfigError(f"{where}: nieznany typ '{kind}'")
    metric = raw.get("metric")
    if metric is not None and not METRIC.match(metric):
        raise ConfigError(f"{where}: niedozwolona nazwa metryki '{metric}'")
    since = _since(raw, where)
    valid_range = raw.get("valid_range")
    if valid_range is not None:
        if (not isinstance(valid_range, (list, tuple)) or len(valid_range) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in valid_range)
                or valid_range[0] > valid_range[1]):
            raise ConfigError(f"{where}: valid_range musi być parą [min, max] liczb, min <= max")
        valid_range = (float(valid_range[0]), float(valid_range[1]))
    omit_value = raw.get("omit_value")
    if omit_value is not None:
        omit_value = _int(omit_value, f"{where}.omit_value", 0, 0xFFFFFFFF)
    return FieldSpec(
        offset=_int(_require(raw, "offset", where), f"{where}.offset"),
        type=kind,
        unit=str(raw.get("unit", "")),
        metric=metric,
        omit_value=omit_value,
        since=since,
        valid_range=valid_range,
    )


def _profile(name: str, raw: dict) -> Profile:
    where = f"profiles.{name}"
    diag = raw.get("diagnostics", {})
    metrics = {}
    for metric, spec in _require(raw, "metrics", where).items():
        if not METRIC.match(metric):
            raise ConfigError(f"{where}: niedozwolona nazwa metryki '{metric}'")
        metrics[metric] = _field(spec, f"{where}.metrics.{metric}")
    energy = {}
    for metric, spec in raw.get("energy", {}).items():
        if not METRIC.match(metric):
            raise ConfigError(f"{where}: niedozwolona nazwa metryki '{metric}'")
        energy[metric] = EnergySpec(
            metric=metric,
            mantissa=_int(_require(spec, "mantissa", f"{where}.energy.{metric}"), f"{where}.energy.{metric}.mantissa"),
            exponent=_int(_require(spec, "exponent", f"{where}.energy.{metric}"), f"{where}.energy.{metric}.exponent"),
            unit=str(spec.get("unit", "")),
            since=_since(spec, f"{where}.energy.{metric}"),
        )
    serial = _require(raw, "serial", where)
    status = _field(_require(raw, "status", where), f"{where}.status")
    if status.metric is None:
        raise ConfigError(f"{where}.status: wymagane pole 'metric' (nazwa metryki statusu licznika)")
    return Profile(
        block_size=_int(_require(raw, "block_size", where), f"{where}.block_size", 1),
        status=status,
        error_code=_field(diag["error_code"], f"{where}.diagnostics.error_code") if "error_code" in diag else None,
        error_count=_field(diag["error_count"], f"{where}.diagnostics.error_count") if "error_count" in diag else None,
        data_age=_field(diag["data_age_ms"], f"{where}.diagnostics.data_age_ms") if "data_age_ms" in diag else None,
        metrics=metrics,
        energy=energy,
        serial_offset=_int(_require(serial, "offset", f"{where}.serial"), f"{where}.serial.offset"),
        serial_registers=_int(_require(serial, "registers", f"{where}.serial"), f"{where}.serial.registers", 1, 125),
    )


def _since_by_field(profile: Profile) -> list[tuple[str, int]]:
    out = [(name, spec.since) for name, spec in profile.metrics.items()]
    out += [(name, spec.since) for name, spec in profile.energy.items()]
    return out


def _spans(profile: Profile) -> list[tuple[str, int, int]]:
    out = [("status", profile.status.offset, 1)]
    for label, spec in (("error_code", profile.error_code), ("error_count", profile.error_count),
                        ("data_age_ms", profile.data_age)):
        if spec is not None:
            out.append((label, spec.offset, TYPE_LENGTH[spec.type]))
    for name, spec in profile.metrics.items():
        out.append((name, spec.offset, TYPE_LENGTH[spec.type]))
    for name, spec in profile.energy.items():
        out.append((name + ".mantissa", spec.mantissa, 2))
        out.append((name + ".exponent", spec.exponent, 1))
    out.append(("serial", profile.serial_offset, profile.serial_registers))
    return out


def _map_versions(raw: Any) -> tuple[int, ...]:
    ok = (isinstance(raw, (list, tuple)) and raw
          and all(isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 0xFFFF for v in raw)
          and len(set(raw)) == len(raw))
    if not ok:
        raise ConfigError("plc.map_versions: oczekiwana niepusta lista różnych liczb całkowitych 1-65535")
    return tuple(raw)


def load_config_dict(raw: dict) -> Config:
    """E3-O1: każdy błąd configu (także zła struktura: lista zamiast słownika, tekst zamiast liczby) = ConfigError."""
    try:
        return _load(raw)
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        raise ConfigError(f"nieprawidłowa struktura configu: {exc!r}") from exc


def _load(raw: dict) -> Config:
    site = str(_require(raw, "site", "główna"))
    line = str(_require(raw, "line", "główna"))
    for label, value in (("site", site), ("line", line)):
        if not SEGMENT.match(value):
            raise ConfigError(f"{label}='{value}': dozwolone tylko ASCII, cyfry, '_' i '-' (segment tematu MQTT)")

    p = _require(raw, "plc", "główna")
    function = _require(p, "function", "plc")
    if function != 4:
        raise ConfigError(f"plc.function={function}: kontrakt dopuszcza wyłącznie FC04 (odczyt)")
    read = _require(p, "read", "plc")
    reconnect = _require(p, "reconnect", "plc")
    plc_id = str(_require(p, "id", "plc"))
    plc = PlcConfig(
        device_id=plc_id,
        name=str(p.get("name", plc_id)),
        source=str(p.get("source", "real")),
        host=str(_require(p, "host", "plc")),
        port=_int(_require(p, "port", "plc"), "plc.port", 1, 65535),
        unit_id=_int(_require(p, "unit_id", "plc"), "plc.unit_id", 0, 255),
        read_start=_int(_require(read, "start", "plc.read"), "plc.read.start"),
        read_count=_int(_require(read, "count", "plc.read"), "plc.read.count", 1, 125),     # FC04: najwyżej 125 rejestrów
        poll_interval_s=_seconds(_require(p, "poll_interval_s", "plc"), "plc.poll_interval_s"),
        timeout_s=_seconds(_require(p, "timeout_s", "plc"), "plc.timeout_s"),
        reconnect_initial_s=_seconds(_require(reconnect, "initial_s", "plc.reconnect"), "plc.reconnect.initial_s"),
        reconnect_max_s=_seconds(_require(reconnect, "max_s", "plc.reconnect"), "plc.reconnect.max_s"),
        map_versions=_map_versions(_require(p, "map_versions", "plc")),
        map_version_offset=_int(_require(_require(p, "map_version_register", "plc"), "offset", "plc.map_version_register"),
                                "plc.map_version_register.offset"),
        heartbeat_offset=_int(_require(_require(p, "heartbeat", "plc"), "offset", "plc.heartbeat"), "plc.heartbeat.offset"),
        heartbeat_timeout_s=_seconds(_require(p, "heartbeat_timeout_s", "plc"), "plc.heartbeat_timeout_s"),
        link_metric=str(_require(p, "link_metric", "plc")),
    )
    if plc.source not in SOURCES:
        raise ConfigError(f"plc.source='{plc.source}': dozwolone real lub sim")
    if plc.source != "real":                          # K1-D1 (E3-k3): collector czyta tylko prawdziwy sprzęt
        raise ConfigError(f"plc.source='{plc.source}': sekcja główna configu to prawdziwy sprzęt: dozwolone tylko source: real; urządzenia sim tylko w sekcji simulator")
    if not SEGMENT.match(plc.device_id) or not METRIC.match(plc.link_metric):
        raise ConfigError("plc.id lub plc.link_metric zawiera niedozwolone znaki")
    if plc.reconnect_max_s < plc.reconnect_initial_s:
        raise ConfigError("plc.reconnect: max_s musi być >= initial_s")
    if not isinstance(raw.get("profiles"), dict) or not isinstance(raw.get("devices"), list):
        raise ConfigError("główna: profiles musi być słownikiem, devices listą")

    profiles = {name: _profile(name, spec) for name, spec in _require(raw, "profiles", "główna").items()}

    meters = []
    seen = {plc.device_id}
    taken: dict[int, str] = {}
    read_end = plc.read_start + plc.read_count
    header = [("heartbeat", plc.heartbeat_offset, 2), ("map_version", plc.map_version_offset, 1)]
    for name, start, length in header:
        for reg in range(start, start + length):
            if not plc.read_start <= reg < read_end:
                raise ConfigError(f"plc.{name}: rejestr {reg} poza zapytaniem {plc.read_start}-{read_end - 1}")
            taken[reg] = f"plc.{name}"

    for dev in _require(raw, "devices", "główna"):
        dev_id = str(_require(dev, "id", "devices"))
        if not SEGMENT.match(dev_id):
            raise ConfigError(f"devices.id='{dev_id}': niedozwolone znaki (segment tematu MQTT)")
        if dev_id in seen:
            raise ConfigError(f"powtórzone id urządzenia: {dev_id}")
        seen.add(dev_id)
        profile_name = _require(dev, "profile", f"devices.{dev_id}")
        if profile_name not in profiles:
            raise ConfigError(f"devices.{dev_id}: nieznany profil '{profile_name}'")
        source = str(_require(dev, "source", f"devices.{dev_id}"))
        if source not in SOURCES:
            raise ConfigError(f"devices.{dev_id}.source='{source}': dozwolone real lub sim")
        if source != "real":
            raise ConfigError(f"devices.{dev_id}.source='{source}': sekcja główna configu to prawdziwy sprzęt: dozwolone tylko source: real; urządzenia sim tylko w sekcji simulator")
        profile = profiles[profile_name]
        newest = max(plc.map_versions)
        for label, since in _since_by_field(profile):
            if since > newest:
                raise ConfigError(f"{profile_name}.{label}: since={since} nie występuje w plc.map_versions {list(plc.map_versions)}")
        base = _int(_require(dev, "block_base", f"devices.{dev_id}"), f"devices.{dev_id}.block_base")
        for label, offset, length in _spans(profile):
            if offset + length > profile.block_size:
                raise ConfigError(f"{dev_id}.{label}: poza blokiem ({profile.block_size} rejestrów)")
            for reg in range(base + offset, base + offset + length):
                if not plc.read_start <= reg < read_end:
                    raise ConfigError(f"{dev_id}.{label}: rejestr {reg} poza zapytaniem {plc.read_start}-{read_end - 1}")
                if reg in taken:
                    raise ConfigError(f"nakładanie rejestrów: {dev_id}.{label} i {taken[reg]}")
                taken[reg] = f"{dev_id}.{label}"
        meters.append(MeterConfig(
            device_id=dev_id, name=str(dev.get("name", dev_id)), source=source, profile=profile,
            block_base=base, serial=str(_require(dev, "serial", f"devices.{dev_id}")),
        ))
    return Config(site=site, line=line, plc=plc, meters=tuple(meters))


def load_config(path: str | Path) -> Config:
    try:
        with open(path, encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"nie można wczytać {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: oczekiwano słownika na najwyższym poziomie")
    return load_config_dict(raw)
