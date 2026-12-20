"""Delete "Let us know" messages older than the retention period.

    python -m scripts.prune_contacts --days 365            # dry run: what would go
    python -m scripts.prune_contacts --days 365 --apply    # delete

The privacy page promises a retention period for contact messages, and nothing
else deletes them. ``--days`` has no default on purpose: it must be the period
the privacy page states, which is the operator's decision, not this script's.
Age is counted from when the message arrived (``created_at``); nothing records
when it was answered.

It cannot reach the copy each message emailed to the editorial Gmail inbox:
delete those by hand (Gmail search ``older_than:1y`` and the sender) when this
runs. Dry by default, like every maintenance script here.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import dispose_engine, get_session_factory
from app.domain.models import ContactRequest


async def delete_before(session: AsyncSession, cutoff: datetime, *, apply: bool) -> int:
    """How many messages arrived before ``cutoff``; deleted when ``apply``.
    Does not commit: the caller owns the transaction."""
    old = ContactRequest.created_at < cutoff
    count = (await session.execute(select(func.count()).where(old))).scalar_one()
    if apply and count:
        await session.execute(delete(ContactRequest).where(old))
    return count


async def run(*, days: int, apply: bool) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    async with get_session_factory()() as session:
        count = await delete_before(session, cutoff, apply=apply)
        await session.commit()
    verb = "deleted" if apply else "would delete"
    print(f"{verb} {count} contact message(s) received before {cutoff:%Y-%m-%d}")
    if count and not apply:
        print("dry run; pass --apply to delete")
    if count and apply:
        print("now delete the Gmail copies of the same age by hand")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--days", type=int, required=True,
        help="the retention period the privacy page states",
    )
    parser.add_argument("--apply", action="store_true", help="delete (default: dry run)")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be at least 1")

    async def _main() -> int:
        try:
            return await run(days=args.days, apply=args.apply)
        finally:
            await dispose_engine()

    return asyncio.run(_main())


if __name__ == "__main__":
    raise SystemExit(main())
