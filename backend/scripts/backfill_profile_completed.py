"""One-off: set `founders.profile_completed` to what the profile actually says.

WHY THIS EXISTS. `profile_completed` is only ever written as a side effect of
`FounderRepository.update()` -- see its docstring. Nothing sets it at
provisioning, and `/profile/validate` computes completeness fresh on every
call without persisting the answer. So a founder who finished onboarding but
has not saved a profile field through a PATCH endpoint since still carries the
column's default, `false`, however complete their profile actually is.

WHAT THAT COSTS THEM. The column is not cosmetic -- three separate paths read
it and all three get the wrong answer:

  * Login (`frontend/src/pages/guided/Login.jsx`) sends a founder whose
    profile is "not completed" back through onboarding they already did.
  * `dashboard/service.py::_state` returns DashboardState.NEW on a false flag
    BEFORE it looks at reports or sessions, so a founder with a finished
    diagnosis and a report is reported as brand new.
  * The sidebar's `needsProfile` gate padlocks Adaptive diagnosis on the same
    flag, so a completed diagnosis shows as locked.

None of their data is lost -- it is all still there, behind one wrong boolean,
and redoing onboarding fixes it only because that PATCH finally recomputes the
column. This script does the recompute without making anyone redo anything.

ONE SOURCE OF TRUTH. Completeness comes from `validate_profile`, the same
function `FounderRepository.update()` calls. It is deliberately NOT reimplemented
in SQL: required-ness is computed per founder from their stage and path (Path 1
requires goal_90_day, Path 2 requires vision_1_year, revenue only from stage
order 3), so a SQL copy would drift from the Python the moment either changed,
and a founder's completeness would depend on which one last ran.

ONLY EVER FALSE -> TRUE. A founder whose stored flag is true but who no longer
validates is REPORTED and left alone. Flipping them to false would lock a
founder out of a product they are using today on the strength of a rule that
may simply have changed since they onboarded -- the team_size note in
profile_progress.py is exactly that situation. Correcting those, if they want
correcting, is a human decision, not this script's.

Writes `profile_completed` and nothing else. In particular it does not route
through `FounderRepository.update()`, which would also resolve
`industry_mapped_id` -- a different backfill, with its own script, that should
not ride along silently on this one.

Usage -- dry run is the default and writes nothing:

    python -m scripts.backfill_profile_completed
    python -m scripts.backfill_profile_completed --confirm-writes

Reads DATABASE_URL from the environment when --database-url is absent.
"""

from __future__ import annotations

import argparse
import os

import sqlalchemy as sa
from sqlalchemy.orm import Session

_TOTALS = """
SELECT count(*)                                        AS founders,
       count(*) FILTER (WHERE profile_completed)       AS flagged_complete
  FROM founders
"""


def _report(db) -> tuple[int, int]:
    total, flagged = db.execute(sa.text(_TOTALS)).one()
    print("=" * 64)
    print(f"{'founders':<40}{total:>10}")
    print(f"{'profile_completed = true':<40}{flagged:>10}")
    print("=" * 64)
    return total, flagged


def _classify(db):
    """(to_fix, stale_true) -- founders the flag is wrong for, both directions."""
    from app.models import Founder
    from app.services.profile_progress import validate_profile

    to_fix, stale_true = [], []
    for founder in db.execute(sa.select(Founder)).scalars():
        valid = validate_profile(founder)["valid"]
        if valid and not founder.profile_completed:
            to_fix.append(founder.founder_id)
        elif not valid and founder.profile_completed:
            missing = [m["field"] for m in validate_profile(founder)["missing"]]
            stale_true.append((founder.founder_id, missing))
    return to_fix, stale_true


def run(args) -> int:
    url = args.database_url or os.environ.get("DATABASE_URL")
    if not url:
        print("No --database-url and no DATABASE_URL in the environment.")
        return 2

    from app.db.session import set_admin_rls_context

    engine = sa.create_engine(url, poolclass=sa.pool.NullPool)

    with Session(engine) as db:
        db.begin()
        # founders is founder-scoped under RLS: without this a connection with
        # no founder identity reads zero rows and this script would cheerfully
        # report "nothing to do".
        set_admin_rls_context(db)
        print("\nBEFORE\n")
        _report(db)
        to_fix, stale_true = _classify(db)
        db.rollback()

    print(f"\n  complete, but flagged incomplete : {len(to_fix)}  <- this script fixes these")
    print(f"  flagged complete, but incomplete : {len(stale_true)}  <- reported only, left alone")

    if stale_true:
        print("\n  Flagged complete but missing required fields. NOT changed --")
        print("  flipping these to false would lock out founders using the product")
        print("  today. Decide on them by hand if they need deciding.\n")
        for founder_id, missing in stale_true[:20]:
            print(f"    #{founder_id:<6} missing: {', '.join(missing) or '(none reported)'}")
        if len(stale_true) > 20:
            print(f"    ... and {len(stale_true) - 20} more")

    if not to_fix:
        print("\n  Nothing to do -- every complete profile is already flagged.")
        return 0

    print(f"\n  Would set profile_completed = true for {len(to_fix)} founder(s):")
    print(f"    {', '.join(f'#{i}' for i in to_fix[:30])}"
          f"{' ...' if len(to_fix) > 30 else ''}")

    if not args.confirm_writes:
        print("\n  Dry run. Nothing was written.")
        print("  Re-run with --confirm-writes to apply.")
        return 0

    with Session(engine) as db:
        db.begin()
        set_admin_rls_context(db)
        updated = db.execute(
            sa.text("UPDATE founders SET profile_completed = true "
                    " WHERE founder_id = ANY(:ids) AND NOT profile_completed"),
            {"ids": to_fix},
        ).rowcount
        db.commit()

    print(f"\n  updated : {updated}")

    with Session(engine) as db:
        db.begin()
        set_admin_rls_context(db)
        print("\nAFTER\n")
        _report(db)
        left, _stale = _classify(db)
        db.rollback()

    if left:
        print(f"\n  VERIFICATION FAILED: {len(left)} founder(s) still carry a "
              f"false flag on a complete profile.")
        return 1

    print(f"\n  VERIFIED. {updated} founder(s) will now land on their dashboard "
          f"instead of onboarding, with the diagnosis unlocked.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=None,
                        help="defaults to $DATABASE_URL")
    parser.add_argument("--confirm-writes", action="store_true",
                        help="actually write; without it this is a dry run")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
