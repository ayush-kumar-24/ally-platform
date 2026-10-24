"""Step 9 encryption backfill / rollback / verification.

    python -m app.jobs.crypto_backfill verify  [--expect encrypted|plaintext] [--sample N]
    python -m app.jobs.crypto_backfill encrypt [options]
    python -m app.jobs.crypto_backfill decrypt [options]      # the ROLLBACK
    python -m app.jobs.crypto_backfill status

Options for encrypt / decrypt:
    --fields a.b,c.d          only these fields (default: all, in catalog order;
                              `file_uploads.content` = attachments)
    --batch-size N            rows per transaction (default 200, max 2000)
    --attachment-batch-size N attachments per transaction (default 20)
    --max-rows N              stop after N rows in total (a bounded window)
    --sleep S                 seconds to pause between batches (default 0.05)
    --max-failures N          abort after N row failures in this run (default 100)
    --retry-failures          only re-try rows recorded in crypto_backfill_failures
    --restart                 ignore the saved cursor and start each field over

Runs with the SAME env file as the app (ALLY_KEY_PROVIDER and
ALLY_ENCRYPT_NEW_WRITES must match it). Procedure, preconditions and rollback:
docs/security/STEP9_BACKFILL_PLAN.md.

EXIT CODES
    0  finished (encrypt/decrypt), or verify found nothing left to convert
    1  aborted or unexpected error -- committed batches stay committed; re-run
    2  refused before changing anything (precondition, another runner, bad args)
    3  verify: rows remain in the unwanted form, sample decrypts failed, or
       open row failures exist
"""

from __future__ import annotations

import argparse
import json
import sys


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.jobs.crypto_backfill")
    sub = p.add_subparsers(dest="command", required=True)
    for mode in ("encrypt", "decrypt"):
        s = sub.add_parser(mode)
        s.add_argument("--fields", default="")
        s.add_argument("--batch-size", type=int, default=200)
        s.add_argument("--attachment-batch-size", type=int, default=20)
        s.add_argument("--max-rows", type=int, default=None)
        s.add_argument("--sleep", type=float, default=0.05)
        s.add_argument("--max-failures", type=int, default=100)
        s.add_argument("--retry-failures", action="store_true")
        s.add_argument("--restart", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--fields", default="")
    v.add_argument("--sample", type=int, default=20)
    v.add_argument("--expect", choices=("encrypted", "plaintext"), default="encrypted")
    sub.add_parser("status")
    return p


def _fields(raw: str) -> list[str] | None:
    out = [f.strip() for f in raw.split(",") if f.strip()]
    return out or None


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    # Imported inside main so importing this module never needs a database.
    from app.core.crypto import backfill as bf
    from app.core.logger import logger
    from app.db.session import SessionLocal

    try:
        if args.command == "status":
            db = SessionLocal()
            try:
                print(json.dumps(bf.status(db), default=str, indent=2))
            finally:
                db.close()
            return 0

        if args.command == "verify":
            db = SessionLocal()
            try:
                report = bf.verify(db, sample=max(0, args.sample), fields=_fields(args.fields))
            finally:
                db.close()
            print(json.dumps([r.as_dict() for r in report], indent=2))
            remaining = sum((r.plaintext_rows if args.expect == "encrypted" else r.encrypted_rows)
                            for r in report)
            bad = remaining or any(r.sample_failures or r.open_failures for r in report)
            return 3 if bad else 0

        from app.services.object_storage import build_object_storage
        runner = bf.Backfill(
            SessionLocal, mode=args.command, batch_size=args.batch_size,
            attachment_batch_size=args.attachment_batch_size, max_rows=args.max_rows,
            sleep_seconds=args.sleep, max_failures=args.max_failures,
            retry_failures=args.retry_failures, restart=args.restart,
            storage_factory=build_object_storage)
        results = runner.run(_fields(args.fields))
        print(json.dumps([r.as_dict() for r in results], indent=2))
        return 0
    except (bf.BackfillRefused, ValueError) as exc:
        print(f"crypto backfill refused: {exc}", file=sys.stderr)
        return 2
    except bf.BackfillAborted as exc:
        logger.error("crypto backfill aborted", extra={"error_type": str(exc)})
        print(f"crypto backfill aborted: {exc} (committed batches are kept; re-run to resume)",
              file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        logger.error("crypto backfill failed", extra={"error_type": type(exc).__name__})
        print(f"crypto backfill failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
