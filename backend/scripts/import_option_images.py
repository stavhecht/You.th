"""Load the pictures for the onboarding quiz's options from a folder.

    python -m scripts.import_option_images ~/pictures            # dry run
    python -m scripts.import_option_images ~/pictures --apply

One file per option, named ``<type>-<slug>``: ``topic-sleep.jpg``,
``subtopic-deep_sleep.png``, ``goal-energy_focus.webp``, ``trend-creatine.jpg``.
Each is centre-cropped to 4:3 and stored as an 800x600 WebP, so any size at or
above that will do. Run it again to replace pictures; an option with no file
keeps what it has. It writes to the database ``DATABASE_URL`` names, so run it
once per environment.

Dry by default, like every maintenance script here.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import dispose_engine, get_session_factory
from app.domain.models import TaxonomyItem
from app.imagery.encode import encode_webp
from app.services.media import store_image

SIZE = (800, 600)
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def prepare(path: Path) -> tuple[bytes, bool]:
    """The stored form of one picture, and whether it had to be enlarged."""
    with Image.open(path) as source:
        # Phone photos are stored sideways with a note saying which way is up.
        upright = ImageOps.exif_transpose(source)
        if upright.has_transparency_data:
            # Dropping the transparency would show whatever it hid, usually black.
            upright = upright.convert("RGBA")
            upright = Image.alpha_composite(Image.new("RGBA", upright.size, "white"), upright)
        enlarged = upright.width < SIZE[0] or upright.height < SIZE[1]
        data, _, _ = encode_webp(ImageOps.fit(upright.convert("RGB"), SIZE))
    return data, enlarged


async def load(session: AsyncSession, folder: Path) -> tuple[int, list[str]]:
    """Set the picture of every option that has a file. Does not commit.

    Returns how many were set and what to tell the operator.
    """
    options = {f"{item.type}-{item.slug}": item for item in await session.scalars(
        select(TaxonomyItem).order_by(TaxonomyItem.type, TaxonomyItem.sort_order)
    )}
    done: dict[str, Path] = {}
    notes: list[str] = []
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.is_dir():
            continue
        option = options.get(path.stem)
        if path.suffix.lower() not in EXTENSIONS:
            notes.append(f"skipped {path.name}: not a jpg, png or webp")
        elif option is None:
            notes.append(f"skipped {path.name}: no option has that name")
        elif path.stem in done:
            notes.append(f"skipped {path.name}: {done[path.stem].name} is already used")
        else:
            try:
                data, enlarged = prepare(path)
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
                notes.append(f"skipped {path.name}: {exc}")
                continue
            option.image = (await store_image(data, session=session)).src
            done[path.stem] = path
            if enlarged:
                notes.append(f"{path.name} is smaller than 800x600 and will look soft")
    await session.flush()
    without = [name for name, item in options.items() if item.is_active and not item.image]
    if without:
        notes.append(f"{len(without)} options have no picture: {', '.join(without)}")
    return len(done), notes


async def run(folder: Path, *, apply: bool) -> int:
    try:
        async with get_session_factory()() as session:
            count, notes = await load(session, folder)
            for note in notes:
                print(f"  {note}")
            if apply:
                await session.commit()
                print(f"{count} pictures set")
            else:
                await session.rollback()
                print(f"{count} pictures would be set; pass --apply to write")
    finally:
        await dispose_engine()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")
    return asyncio.run(run(args.folder, apply=args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
