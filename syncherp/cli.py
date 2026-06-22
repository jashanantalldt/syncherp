from __future__ import annotations

import argparse
import json
import sys
import time

from syncherp import __version__
from syncherp.config import load_settings
from syncherp.sync.engine import SyncEngine


def _print_result(label: str, result) -> None:
    print(f"{label}: fetched={result.fetched} success={result.success} failed={result.failed} skipped={result.skipped}")
    if result.details:
        for doctype, stats in result.details.items():
            if stats.get("fetched") or stats.get("success") or stats.get("failed") or stats.get("skipped"):
                print(
                    f"  {doctype}: fetched={stats.get('fetched', 0)} "
                    f"success={stats.get('success', 0)} failed={stats.get('failed', 0)} "
                    f"skipped={stats.get('skipped', 0)}"
                )
    for err in result.errors[:20]:
        print(f"  - {err}")
    if len(result.errors) > 20:
        print(f"  ... and {len(result.errors) - 20} more messages")


def cmd_test(_args: argparse.Namespace) -> int:
    settings = load_settings(_args.config)
    engine = SyncEngine(settings)
    try:
        results = engine.test_connections()
        ok = True
        for name, (success, message) in results.items():
            status = "OK" if success else "FAIL"
            print(f"[{status}] {name}: {message}")
            ok = ok and success
        return 0 if ok else 1
    finally:
        engine.close()


def cmd_sync_masters(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    engine = SyncEngine(settings)
    try:
        result = engine.sync_masters(full=args.full, force=args.force)
        _print_result("Masters", result)
        return 0 if result.failed == 0 else 1
    finally:
        engine.close()


def cmd_sync_transactions(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    engine = SyncEngine(settings)
    try:
        doctypes = [args.doctype] if args.doctype else None
        result = engine.sync_transactions(
            doctypes,
            from_date=args.from_date,
            to_date=args.to_date,
            full=args.full,
        )
        _print_result("Transactions", result)
        return 0 if result.failed == 0 else 1
    finally:
        engine.close()


def cmd_sync_one(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    engine = SyncEngine(settings)
    try:
        ok, msg = engine.sync_one(args.doctype, args.name, force=args.force)
        print(f"{'OK' if ok else 'FAIL'}: {msg}")
        return 0 if ok else 1
    finally:
        engine.close()


def cmd_status(_args: argparse.Namespace) -> int:
    settings = load_settings(_args.config)
    engine = SyncEngine(settings)
    try:
        status = engine.get_status()
        print(json.dumps(status, indent=2))
        return 0
    finally:
        engine.close()


def cmd_reset_sync(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    engine = SyncEngine(settings)
    try:
        doctypes = [args.doctype] if args.doctype else None
        engine.reset_cursors(doctypes)
        scope = args.doctype or "all doctypes"
        print(f"Reset sync cursor for {scope}. Run sync-masters --full to re-push.")
        return 0
    finally:
        engine.close()


def cmd_run(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    interval = args.interval or settings.sync_interval_minutes * 60
    print(f"SynchERP agent running every {interval}s (Ctrl+C to stop)")
    print(f"ERPNext: {settings.erpnext_url}")
    print(f"Tally:   {settings.tally_url}")

    while True:
        engine = SyncEngine(settings)
        try:
            results = engine.run_once(masters=not args.transactions_only, transactions=True)
            for label, result in results.items():
                _print_result(label.capitalize(), result)
        except Exception as exc:
            print(f"Sync cycle error: {exc}", file=sys.stderr)
        finally:
            engine.close()
        time.sleep(interval)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="syncherp",
        description="Standalone agent: fetch ERPNext data via API, push to local Tally Prime",
    )
    parser.add_argument("--config", default=None, help="Path to config.yaml (default: ./config.yaml)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("test", help="Test ERPNext API and Tally connections")
    sub.add_parser("status", help="Show sync cursors and synced document counts")

    masters = sub.add_parser("sync-masters", help="Sync master data (accounts, parties, items, warehouses)")
    masters.add_argument("--full", action="store_true", help="Re-fetch all masters, not just changed since last sync")
    masters.add_argument("--force", action="store_true", help="Re-push even if already synced")

    tx = sub.add_parser("sync-transactions", help="Sync submitted vouchers")
    tx.add_argument("--doctype", help="Single doctype, e.g. 'Sales Invoice'")
    tx.add_argument("--from-date", help="Posting date from (YYYY-MM-DD)")
    tx.add_argument("--to-date", help="Posting date to (YYYY-MM-DD)")
    tx.add_argument("--full", action="store_true", help="Ignore last sync cursor and re-fetch all")

    one = sub.add_parser("sync-one", help="Sync a single document by name")
    one.add_argument("doctype")
    one.add_argument("name")
    one.add_argument("--force", action="store_true", help="Re-push even if already synced")

    reset = sub.add_parser("reset-sync", help="Clear sync cursor so next run re-processes documents")
    reset.add_argument("--doctype", help="Single doctype to reset, e.g. Account")

    run = sub.add_parser("run", help="Run as background agent (poll loop)")
    run.add_argument("--interval", type=int, help="Poll interval in seconds")
    run.add_argument("--transactions-only", action="store_true", help="Skip masters after first run")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    commands = {
        "test": cmd_test,
        "status": cmd_status,
        "sync-masters": cmd_sync_masters,
        "sync-transactions": cmd_sync_transactions,
        "sync-one": cmd_sync_one,
        "reset-sync": cmd_reset_sync,
        "run": cmd_run,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
