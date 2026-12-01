"""Usługa analytics (etap 4 i 5). Uruchomienie: python -m analytics.main [loop | recompute --from … --to … [--device …] |
condition-replay --from … [--overwrite-live]].

Etap 5 (E5-k4): w tej samej pętli co 5 min ocena stanu (condition_service: progi, trend, Isolation Forest, zdarzenia,
diagnostyka danych) na osobnym połączeniu; błąd oceny stanu nie zatrzymuje kosztów energii i odwrotnie.

Kolejność: config (błąd = kod 2, usługa nie startuje z błędnym configiem, D13) -> czekanie na bazę i schemat 015 ->
synchronizacja tariffs -> ostrzeżenia (stawki, dni wolne, zmiana configu bez recompute) -> pętla co 60 s.
Brak bazy to stan w logu z ponawianiem, nie powód zakończenia procesu (U4, jak ingest).
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone

import psycopg

from . import health
from .condition_service import EVERY as CONDITION_EVERY, ConditionRunner, loop_pass, replay
from .condition_store import ConditionStore, ReplayRefused
from .config import ConfigError, load_config
from .engine import Stopped, compute_range, run_once, settled_end
from .store import Store, StoreUnavailable
from .tariff import coverage_warnings

LOG = logging.getLogger("analytics")

LOOP_S = 60.0
BACKOFF_MAX_S = 30.0
WARN_EVERY_S = 24 * 3600.0
UNHEALTHY_AFTER = 5            # W1: tyle przebiegów z rzędu bez żadnego policzonego urządzenia -> znacznik health nie jest odświeżany


def conninfo() -> dict:
    return {"host": os.environ.get("DB_HOST", "timescaledb"), "port": int(os.environ.get("DB_PORT", "5432")),
            "dbname": os.environ["DB_NAME"], "user": os.environ.get("DB_USER", "app_analytics"),
            "password": os.environ.get("DB_PASSWORD", "")}


def warn_config(store: Store, cfg, today) -> None:
    for message in coverage_warnings(cfg.site.tariff, cfg.site.calendar, today):
        LOG.warning(message)
    stale = [v for v in store.stored_versions() if v != cfg.fingerprint]
    if stale:
        LOG.warning("config analityki zmieniony od ostatnich obliczeń (wersje %s -> %s): historia zostaje policzona starym "
                    "configiem; przelicz: python -m analytics.main recompute --from … --to …", ", ".join(stale), cfg.fingerprint)


def wait_for_database(store: Store, cfg, stop: threading.Event, health_file: str) -> bool:
    delay, announced = 1.0, False
    while not stop.is_set():
        try:
            store.check_schema()
            rows = store.sync_tariffs(cfg)
            LOG.info("baza gotowa; taryfa zsynchronizowana: %d wierszy (%s)", rows, cfg.site.tariff.name)
            return True
        except (StoreUnavailable, psycopg.Error) as exc:                      # M3: także błąd w trakcie synchronizacji
            store.close()
            if not announced:
                LOG.warning("czekam na bazę i schemat: %s", str(exc).strip().splitlines()[0] if str(exc).strip() else exc)
                announced = True
            deadline = time.monotonic() + delay
            while not stop.is_set() and time.monotonic() < deadline:
                health.touch(health_file)
                stop.wait(0.5)
            delay = min(delay * 2, BACKOFF_MAX_S)
    return False


def condition_ready(cstore: ConditionStore) -> bool:
    """Schemat 019 (ocena stanu) – bez niego energia działa dalej, ocena stanu czeka (np. stara baza przed migracją)."""
    try:
        cstore.conn().execute("SELECT 1 FROM condition_state LIMIT 0")
        return True
    except (StoreUnavailable, psycopg.Error):
        cstore.close()
        return False


def condition_step(runner: ConditionRunner, progress) -> None:
    started = time.monotonic()
    try:
        if not condition_ready(runner.store):
            LOG.warning("ocena stanu: brak schematu 019 albo bazy – pominięta")
            return
        stats = loop_pass(runner, datetime.now(timezone.utc), progress)
        if stats is not None:
            LOG.info("ocena stanu: %d minut, %d wyników IF, %d dób trendu, %d zmian zdarzeń w %.1f s%s", stats.minutes,
                     stats.scores, stats.days, stats.events, time.monotonic() - started,
                     f", BŁĄD: {', '.join(stats.failed)}" if stats.failed else "")
    except Stopped:
        raise
    except Exception:
        LOG.exception("ocena stanu nieudana")
        runner.store.close()


def loop(cfg, store: Store, stop: threading.Event, health_file: str, loop_s: float = LOOP_S,
         runner: ConditionRunner | None = None) -> None:
    if not wait_for_database(store, cfg, stop, health_file):
        return
    safe_warn(store, cfg)
    next_warn = time.monotonic() + WARN_EVERY_S
    next_condition = time.monotonic()
    failing = 0

    def progress() -> bool:
        health.touch(health_file)                                      # długi przebieg historii żyje
        return not stop.is_set()                                       # M5: SIGTERM przerywa po bieżącej porcji

    while not stop.is_set():
        started = time.monotonic()
        healthy = True
        try:
            stats = run_once(store, cfg, progress=progress)
            LOG.info("przebieg: %d urządzeń, %d minut, %d dób w %.1f s%s%s", stats.devices, stats.minutes, stats.days,
                     time.monotonic() - started, f", pominięte {stats.skipped}" if stats.skipped else "",
                     f", BŁĄD: {', '.join(stats.failed)}" if stats.failed else "")
            # W1: przebieg, w którym wszystkie liczone urządzenia zawiodły, nie jest zdrowy
            failing = failing + 1 if stats.failed and stats.devices == 0 else 0
            healthy = failing < UNHEALTHY_AFTER
        except Stopped:
            LOG.info("zatrzymanie w trakcie przebiegu – zapisane porcje zostają, reszta w następnym przebiegu")
            break
        except StoreUnavailable as exc:
            LOG.warning("baza niedostępna: %s", exc)                   # U4: brak bazy to stan, nie powód restartu
        except Exception:
            LOG.exception("przebieg nieudany")
            store.close()
            failing += 1
            healthy = failing < UNHEALTHY_AFTER
        if runner is not None and cfg.condition and time.monotonic() >= next_condition and not stop.is_set():
            next_condition = time.monotonic() + CONDITION_EVERY.total_seconds()
            try:
                condition_step(runner, progress)
            except Stopped:
                LOG.info("zatrzymanie w trakcie oceny stanu – zapisane porcje zostają")
                break
        if time.monotonic() >= next_warn:
            safe_warn(store, cfg)
            next_warn = time.monotonic() + WARN_EVERY_S
        if healthy:
            health.touch(health_file)
        else:
            LOG.error("%d przebiegów z rzędu bez wyniku – znacznik health nieodświeżany (kontener unhealthy)", failing)
        stop.wait(max(1.0, loop_s - (time.monotonic() - started)))


def safe_warn(store: Store, cfg) -> None:
    try:
        warn_config(store, cfg, datetime.now(cfg.site.timezone).date())
    except (StoreUnavailable, psycopg.Error) as exc:                    # M3: ostrzeżenia nie mogą zabić procesu
        store.close()
        LOG.warning("ostrzeżenia configu pominięte (baza): %s", str(exc).strip().splitlines()[0] if str(exc).strip() else exc)


def parse_time(text: str) -> datetime:
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise argparse.ArgumentTypeError(f"{text}: podaj strefę (np. 2026-11-25T00:00:00+01:00 albo …Z)")
    return t.astimezone(timezone.utc)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m analytics.main")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("loop", help="pętla co 60 s (domyślnie)")
    rec = sub.add_parser("recompute", help="przelicz zakres (po zmianie progów lub stawek)")
    rec.add_argument("--from", dest="start", type=parse_time, required=True)
    rec.add_argument("--to", dest="end", type=parse_time, required=True)
    rec.add_argument("--device", action="append", help="urządzenie (można powtórzyć); domyślnie wszystkie z configu")
    rep = sub.add_parser("condition-replay", help="ocena stanu od nowa od --from do teraz, „jakby wtedy” (etap 5)")
    rep.add_argument("--from", dest="start", type=parse_time, required=True)
    rep.add_argument("--overwrite-live", action="store_true",
                     help="pozwól nadpisać wiersze policzone na żywo (K2R-U1; bez tej flagi przebieg odmawia)")
    args = parser.parse_args(argv)

    try:
        cfg = load_config(os.environ.get("DEVICES_CONFIG", "/config/devices.yaml"), os.environ.get("SITE_CONFIG", "/config/site.yaml"))
    except ConfigError as exc:
        LOG.error("błąd configu – usługa nie startuje: %s", exc)
        return 2
    LOG.info("config: %d liczników, wersja %s", len(cfg.devices), cfg.fingerprint)
    if not os.environ.get("DB_PASSWORD"):
        LOG.error("brak hasła bazy (APP_ANALYTICS_PASSWORD w .env) – usługa nie startuje")
        return 2
    store = Store(conninfo())
    health_file = os.environ.get("HEALTH_FILE", health.DEFAULT_PATH)

    if args.cmd == "recompute":
        unknown = [d for d in (args.device or []) if d not in cfg.devices]
        if unknown or args.end <= args.start:
            LOG.error("recompute: nieznane urządzenia %s albo pusty zakres", unknown)
            return 2
        end = min(args.end, settled_end(datetime.now(timezone.utc)))
        try:
            store.check_schema()
            store.sync_tariffs(cfg)
            stats = compute_range(store, cfg, args.start, end, args.device, data_end=end)
        except (StoreUnavailable, psycopg.Error) as exc:
            LOG.error("baza niedostępna albo błąd zapytania: %s", str(exc).strip().splitlines()[0] if str(exc).strip() else exc)
            return 1
        LOG.info("recompute %s – %s: %d urządzeń, %d minut, %d dób", args.start, end, stats.devices, stats.minutes, stats.days)
        return 0

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    if args.cmd == "condition-replay":
        if not cfg.condition:
            LOG.error("condition-replay: brak urządzeń z blokiem condition w configu")
            return 2
        cstore = ConditionStore(conninfo())

        def progress() -> bool:
            return not stop.is_set()

        try:
            counts, stats = replay(cstore, cfg, args.start, datetime.now(timezone.utc), args.overwrite_live, progress)
        except ReplayRefused as exc:
            LOG.error("condition-replay odmawia: %s", exc)
            return 3
        except Stopped:
            LOG.warning("condition-replay przerwany – zapisane doby zostają; pętla dokończy od stanu")
            return 1
        except (StoreUnavailable, psycopg.Error, RuntimeError) as exc:
            LOG.error("condition-replay: %s", str(exc).strip().splitlines()[0] if str(exc).strip() else exc)
            return 1
        finally:
            cstore.close()
        LOG.info("condition-replay od %s: %d minut, %d wyników IF, %d dób trendu, %d zmian zdarzeń%s", args.start, stats.minutes,
                 stats.scores, stats.days, stats.events, f", BŁĄD: {', '.join(stats.failed)}" if stats.failed else "")
        return 1 if stats.failed else 0

    runner = ConditionRunner(ConditionStore(conninfo()), cfg) if cfg.condition else None
    try:
        loop(cfg, store, stop, health_file, runner=runner)
    finally:
        store.close()
        if runner is not None:
            runner.store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
