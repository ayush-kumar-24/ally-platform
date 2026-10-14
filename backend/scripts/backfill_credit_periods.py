"""One-off: start a credit period for founders on a paid plan who have none.

WHY ANY OF THIS IS NEEDED. Nothing in the app ever wrote
`founders.credits_renewal_date` -- not signup, not `grant_plan`, not the admin
panel, not the subscription grant, and not the rule that holds the team's own
accounts at Pro. Settlement only ever renews the monthly bucket once that date
has passed, so every founder's credits expired thirty days after signup and
never came back. A Pro subscriber hit `402 Out of credits` on a plan including
240 credits a month, and was told their free trial had ended.

The code fix closes all four of those doors, but only for grants made from
here on. A founder whose plan was granted BEFORE it deployed still has no
period, and nothing re-grants a plan somebody already has -- their next
renewal would never arrive, because there is no renewal date for settlement to
pass. This is the one run that gives them one.

WHAT IT DOES NOT DO. It does not touch anyone who already has a renewal date,
whatever their balance reads. Zero with a period is a founder who spent their
month, and settlement owns them: topping that up here would be handing out a
second month early. It does not touch the free tier either -- a free account's
signup grant is one-time by design (catalog monthly_credits is 0), and starting
a period for it would overwrite credits the founder still holds with nothing.

It writes through `CreditService.ensure_plan_period`, the same primitive the
app itself now calls, rather than its own UPDATE. A hand-written statement here
could drift from the app's rule, and then a founder's credits would depend on
whether the script or the app happened to touch them last. Going through the
service also means each grant lands in the ledger as a `renew` row with
balance_before/balance_after chained, so the backfill is auditable afterwards
rather than being a balance that appeared from nowhere.

RLS. Production connects as `ally_app`, where the founder-isolation policies
are enforced and a session with no context sees zero rows. This is a trusted
server-initiated job working across founders by design, so it sets the admin
context per founder -- the same thing the report-reconciliation sweep does.
Without it the script would report "0 founders" against a full database and
look like a success.

Usage -- dry run is the default and writes nothing:

    python -m scripts.backfill_credit_periods
    python -m scripts.backfill_credit_periods --confirm-writes

Reads DATABASE_URL from the environment when --database-url is absent, so on
the EC2 host it needs no arguments:

    docker exec -i <container> python -m scripts.backfill_credit_periods
    docker exec -i <container> python -m scripts.backfill_credit_periods --confirm-writes
"""

from __future__ import annotations

import argparse
import os

import sqlalchemy as sa
from sqlalchemy.orm import Session

#: Who needs one. A paid tier, and no renewal date -- the two conditions
#: together. `credits_renewal_date IS NULL` is the whole test for "has no
#: period": it is the only column settlement consults before renewing.
_CANDIDATES = """
SELECT founder_id, email, plan_type,
       COALESCE(credits_balance, 0)          AS balance,
       COALESCE(monthly_credit_allowance, 0) AS allowance
  FROM founders
 WHERE plan_type = ANY(:paid)
   AND credits_renewal_date IS NULL
 ORDER BY founder_id
"""

_TOTALS = """
SELECT plan_type,
       count(*)                                                    AS founders,
       count(credits_renewal_date)                                 AS with_period
  FROM founders
 GROUP BY plan_type
 ORDER BY founders DESC, plan_type
"""


def _paid_tiers() -> dict[str, int]:
    """{tier value: monthly credits}, from the catalog -- never a literal here.

    `is_paid` is price_inr > 0, the same derivation the rest of the app uses, so
    a tier added to the catalog is included here without anyone remembering to
    edit this script.
    """
    from app.plans.catalog import PLANS

    return {tier.value: plan.monthly_credits
            for tier, plan in PLANS.items()
            if plan.is_paid and plan.monthly_credits > 0}


def _report(conn) -> None:
    print("=" * 64)
    print(f"{'plan':<16}{'founders':>10}{'with a period':>16}")
    print("=" * 64)
    for tier, founders, with_period in conn.execute(sa.text(_TOTALS)).all():
        print(f"{str(tier or '(none)'):<16}{founders:>10}{with_period:>16}")
    print("=" * 64)


def run(args) -> int:
    url = args.database_url or os.environ.get("DATABASE_URL")
    if not url:
        print("No --database-url and no DATABASE_URL in the environment.")
        return 2

    from app.credits import build_credit_service
    from app.credits.db_repository import SqlAlchemyCreditRepository
    from app.db.session import set_admin_rls_context

    paid = _paid_tiers()
    engine = sa.create_engine(url, poolclass=sa.pool.NullPool)

    with Session(engine) as db:
        db.begin()
        set_admin_rls_context(db)
        print("\nBEFORE\n")
        _report(db)
        rows = db.execute(sa.text(_CANDIDATES),
                          {"paid": list(paid)}).mappings().all()
        db.rollback()

    print(f"\n  paid tiers with monthly credits : "
          f"{', '.join(f'{t} ({c})' for t, c in sorted(paid.items()))}")
    print(f"  founders with no credit period  : {len(rows)}\n")
    for row in rows:
        print(f"    #{row['founder_id']:<6} {str(row['email'] or '?')[:36]:<38}"
              f"{row['plan_type']:<10} balance {row['balance']:>5}"
              f"  -> {paid[row['plan_type']]} / month")

    if not rows:
        print("  Nothing to do -- every paid founder already has a period.")
        return 0

    if not args.confirm_writes:
        print("\n  Dry run. Nothing was written.")
        print("  Re-run with --confirm-writes to apply.")
        return 0

    granted, failed = 0, []
    with Session(engine) as db:
        credits = build_credit_service(SqlAlchemyCreditRepository(db))
        for row in rows:
            founder_id = row["founder_id"]
            try:
                # Per founder, and inside its own transaction: the admin context
                # is set with is_local = true, so it dies with the transaction
                # the grant commits -- and the next founder needs it set again.
                if not db.in_transaction():
                    db.begin()
                set_admin_rls_context(db)
                credits.ensure_plan_period(founder_id, paid[row["plan_type"]])
                granted += 1
            except Exception as exc:                       # noqa: BLE001
                # One founder's failure must not strand the rest of the list.
                db.rollback()
                failed.append((founder_id, str(exc)))

    print(f"\n  granted : {granted}")
    if failed:
        print(f"  failed  : {len(failed)}")
        for founder_id, err in failed:
            print(f"    #{founder_id}: {err}")

    with Session(engine) as db:
        db.begin()
        set_admin_rls_context(db)
        print("\nAFTER\n")
        _report(db)
        left = db.execute(sa.text(_CANDIDATES),
                          {"paid": list(paid)}).mappings().all()
        db.rollback()

    if left and not failed:
        print(f"\n  VERIFICATION FAILED: {len(left)} founder(s) still have no "
              f"period, and nothing reported a failure.")
        return 1

    print(f"\n  VERIFIED. {len(rows) - len(left)} founder(s) now have a credit "
          f"period and will renew on their own from here.")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=None,
                        help="defaults to $DATABASE_URL")
    parser.add_argument("--confirm-writes", action="store_true",
                        help="actually write; without it this is a dry run")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
