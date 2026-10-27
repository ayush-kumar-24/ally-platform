"""Pull OpenAI spend into `provider_spend_daily`.

    python -m app.jobs.openai_cost_sync [--days N]

Run it once a day, alongside `app.jobs.aws_cost_sync`. More often is harmless --
each run overwrites the same rows rather than adding to them -- and unlike AWS
Cost Explorer the endpoint is free to call, so the only cost of a spare run is
time.

LESS OFTEN IS THE RISK. The OpenAI tab shows whatever was last written, and the
only thing saying how old that is, is the "last fetched" date beside it. That
date is the safeguard; do not remove it to tidy the page.

IT NEEDS THE ADMIN KEY, not the one that serves founder traffic.
`OPENAI_API_KEY` is a project key and cannot read billing; `OPENAI_ADMIN_KEY` is
a read-only organization key. The job refuses to run rather than falling back to
the project key, because that would fail with a permissions error that reads
like the account lacks access when in fact the wrong credential was sent.

IT NEEDS ADMIN DATABASE CONTEXT. `provider_spend_daily` is admin-only by row
level security (migration d7b4f29c1e85), so without `set_admin_rls_context` the
insert is refused.

EXIT CODES, because a scheduler only really reads these:

    0  ran to completion, including "nothing to write".
    1  the job itself failed -- no key, OpenAI unreachable, database down.
"""

from __future__ import annotations

import argparse
import sys

from app.core.config import settings
from app.core.logger import logger
from app.db.session import SessionLocal, set_admin_rls_context
from app.services.cost.openai_cost import (
    DEFAULT_WINDOW_DAYS,
    HttpOpenAICostClient,
    sync,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync OpenAI spend into the admin panel.")
    parser.add_argument("--days", type=int, default=DEFAULT_WINDOW_DAYS,
                        help=f"Trailing days to re-read (default {DEFAULT_WINDOW_DAYS}).")
    args = parser.parse_args(argv)

    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 1

    api_key = (settings.OPENAI_ADMIN_KEY or "").strip()
    if not api_key:
        # Named plainly rather than falling back to OPENAI_API_KEY: the project
        # key fails with a permissions error that looks like the account has no
        # billing access, and someone would spend an afternoon on the wrong
        # problem.
        print("OPENAI_ADMIN_KEY is not set. This job needs a read-only ADMIN key "
              "(platform.openai.com/settings/organization/admin-keys), not the "
              "project key in OPENAI_API_KEY.", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        set_admin_rls_context(db)
        result = sync(db, HttpOpenAICostClient(api_key), days=args.days)
    except Exception as exc:                            # noqa: BLE001
        # Named, not swallowed: a scheduler seeing exit 0 tells nobody, and a
        # silently empty OpenAI tab looks exactly like a month of no spend.
        logger.error("openai cost sync failed", exc_info=exc)
        print(f"openai cost sync failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(f"wrote {result.rows_written} row(s) across {result.days_covered} day(s), "
          f"total ${result.total_amount}")
    if result.skipped_non_usd:
        print(f"WARNING: skipped {result.skipped_non_usd} row(s) not denominated "
              "in USD; the stored total excludes them", file=sys.stderr)
    return 0


if __name__ == "__main__":                              # pragma: no cover
    raise SystemExit(main())
