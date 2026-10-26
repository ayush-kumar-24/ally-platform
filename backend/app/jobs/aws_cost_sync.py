"""Pull AWS spend into `provider_spend_daily`.

    python -m app.jobs.aws_cost_sync [--days N]

Run it once a day. More often is harmless -- each run overwrites the same rows
rather than adding to them -- but it costs roughly a cent per run in Cost
Explorer charges, so there is no reason to.

LESS OFTEN IS THE REAL RISK. The AWS tab shows whatever was last written. With
no run for a week the page shows week-old figures, and the only thing saying so
is the "last fetched" date beside them. That date is the safeguard; do not
remove it to make the page look tidier.

IT NEEDS ADMIN DATABASE CONTEXT. `provider_spend_daily` is admin-only by row
level security (migration d7b4f29c1e85), so without `set_admin_rls_context` the
insert is refused -- or, worse on a role that bypasses RLS, succeeds in a way
that does not match production. Set it once, here, rather than per statement.

EXIT CODES, because a scheduler only really reads these:

    0  ran to completion, including "nothing to write".
    1  the job itself failed -- AWS unreachable, no permission, database down.
"""

from __future__ import annotations

import argparse
import sys

from app.core.logger import logger
from app.db.session import SessionLocal, set_admin_rls_context
from app.services.cost.aws_cost import (
    DEFAULT_WINDOW_DAYS,
    Boto3CostExplorerClient,
    sync,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync AWS spend into the admin panel.")
    parser.add_argument("--days", type=int, default=DEFAULT_WINDOW_DAYS,
                        help=f"Trailing days to re-read (default {DEFAULT_WINDOW_DAYS}). "
                             "Wider than AWS's restatement lag on purpose.")
    args = parser.parse_args(argv)

    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        set_admin_rls_context(db)
        result = sync(db, Boto3CostExplorerClient(), days=args.days)
    except Exception as exc:                            # noqa: BLE001
        # Named rather than swallowed: a scheduler that sees exit 0 will not
        # tell anyone, and a silently empty AWS tab looks exactly like a month
        # with no AWS spend.
        logger.error("aws cost sync failed", exc_info=exc)
        print(f"aws cost sync failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(f"wrote {result.rows_written} row(s) across {result.days_covered} day(s), "
          f"total ${result.total_amount}")
    if result.skipped_non_usd:
        # Not a failure, but not silent either: the total on the page is now
        # short by whatever those rows held.
        print(f"WARNING: skipped {result.skipped_non_usd} row(s) not denominated "
              "in USD; the stored total excludes them", file=sys.stderr)
    return 0


if __name__ == "__main__":                              # pragma: no cover
    raise SystemExit(main())
