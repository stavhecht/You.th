"""Draw an article's two pictures and put them in the media store.

**One function, two callers, on purpose.** ``IllustrateStage`` calls this
during a pipeline run and the console's regenerate route calls it when a
reviewer presses the button. A second implementation would drift, and the drift
would be a feed tile that no longer matches the article it belongs to — which
is precisely the failure the pairing rule in ``services/card.py`` exists to
prevent, arriving through the back door.

A light model writes the scene, told what the feed already shows
(``imagery/prompt.py``), then two renders of that one prompt: landscape for the
prose column, portrait for the feed tile. Each call, the scene and either
render, is retried ``MAX_RETRIES`` times; after that there is no picture, and
the desk asks the reviewer for one, which ``illustration_from_upload`` crops to
the same two shapes.

**They are two pictures of the same scene, not one photograph at two aspect
ratios**: the noise a seed initialises has the shape of the frame, so one prompt
and one seed at two sizes compose differently. What the pairing rule guarantees
is narrower and still worth having: the tile's picture was made for this
article, and is discarded the moment the article's own picture is no longer the
one beside it.

Nothing is stored until every requested frame has been drawn.
A first render that succeeds beside a second that fails leaves the article
exactly as it was — a cover with no lead is the one state ``derive_card`` cannot
reason about.

**Either frame can be drawn on its own** (``frames=``), keeping the other from
``keep=``: liking the article's picture and not the tile's should not cost two
renders to fix one. That is why provenance lives on the frames; see
``domain/contracts.py::GeneratedImage``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
from collections.abc import Callable, Collection, Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.contracts import GeneratedImage, Illustration
from app.domain.enums import ArticleStatus, ImageFrame
from app.domain.models import Article
from app.imagery.base import (
    MAX_RETRIES,
    ImageClient,
    ImageError,
    ImageRequest,
    RenderedImage,
    retry_delay,
)
from app.imagery.encode import fit_upload
from app.imagery.prompt import CoverPrompt, own_prompt, write_cover_prompt
from app.llm.base import TokenUsage
from app.research.review import StructuredModel
from app.services.media import (
    MEDIA_SRC_RE,
    StoredImage,
    UnsupportedMediaError,
    prepare_image,
    store_image,
)

logger = logging.getLogger(__name__)

#: Ceiling on the seed, so it survives a round trip through JSON and through
#: providers that reject anything wider than 32 bits.
_SEED_MODULUS = 2**32

#: How many of the feed's covers the scene writer is shown and checked against.
FEED_COVERS = 30

#: ``GeneratedImage.model`` for a picture the reviewer supplied.
UPLOADED = "upload"

#: What the pipeline asks for every time, and the console's default.
BOTH_FRAMES: frozenset[ImageFrame] = frozenset(ImageFrame)


def seed_for_run(run_id: str) -> int:
    """A stable seed for one run, so a retried run keeps its angle, light and noise.

    fal-ai and replicate honour a seed. ``nscale``, which served this until it
    dropped the model, ignored it (measured 2026-08-24).

    Hashed rather than sliced out of the uuid so it keeps working if run ids
    ever stop being uuids.
    """
    return int.from_bytes(hashlib.sha256(run_id.encode()).digest()[:4], "big")


def fresh_seed() -> int:
    """A new seed, for the console's regenerate action.

    The opposite requirement to ``seed_for_run``: pressing regenerate means
    "not that one", so the same seed would make the button appear broken.
    """
    return secrets.randbelow(_SEED_MODULUS)


async def feed_prompts(session: AsyncSession, product: str) -> list[str]:
    """The prompts behind the feed's pictures: this product's first, then newest.

    Drafts waiting for review count, since they are the next tiles. So does the
    article being redrawn: Regenerate means "not that one".
    """
    rows = await session.execute(
        select(Article.generated_imagery)
        .where(
            Article.status.in_([ArticleStatus.PENDING_REVIEW, ArticleStatus.PUBLISHED]),
            Article.generated_imagery.is_not(None),
        )
        .order_by(func.lower(Article.product) != product.lower(), Article.created_at.desc())
        .limit(FEED_COVERS)
    )
    prompts = [
        (imagery.get(frame) or {}).get("prompt")
        for imagery in rows.scalars()
        for frame in ("lead", "cover")
    ]
    # A pair drawn together shares its prompt; dict keys keep the order.
    return list(dict.fromkeys(p for p in prompts if p))[:FEED_COVERS]


async def generate_illustration(
    client: ImageClient,
    writer: StructuredModel | None,
    *,
    product: str,
    topic: str = "",
    own_scene: str | None = None,
    used: Collection[str] = (),
    lead_size: tuple[int, int],
    cover_size: tuple[int, int],
    session: AsyncSession,
    max_bytes: int,
    seed: int,
    frames: Collection[ImageFrame] = BOTH_FRAMES,
    keep: Illustration | None = None,
    record: Callable[[str, TokenUsage], None] | None = None,
) -> Illustration:
    """Write the scene, render the requested frames, store them, describe them.

    Args:
        writer: the light model that proposes the scene. Unused with ``own_scene``.
        own_scene: what the reviewer asked to see, in place of a proposed scene.
        used: ``feed_prompts``. Read by the caller, not here, so the pipeline can
            end that read's transaction before the slow calls below.
        session: where the bytes go — ``media_objects``, via
            ``services/media.py``. **Not committed here.** In the pipeline that
            is the orchestrator's stage commit, and in the console it is the
            request session; either way the images land with the row that
            points at them or not at all.
        seed: breaks ties between angles and lights, and goes to the provider.
            A frame carried over from ``keep`` keeps its own.
        frames: which frames to draw. Both, unless a reviewer asked for one.
        keep: the article's current illustration, whose frames fill in for any
            not being redrawn. Required whenever ``frames`` is partial.
        record: told what each scene call spent, for the run's token ledger.

    Raises:
        ValueError: a partial redraw with nothing to keep the other frame from.
            A caller mistake rather than a provider failure, so it is not an
            ``ImageError`` — the console checks for it and answers 409.
        ImageError: no usable scene or no render after the retries, a result too
            large for the store, or a stored path the document checker would
            refuse. The pipeline treats this as "no picture", never as a reason
            to fail a run.
    """
    wanted = frozenset(frames)
    if not wanted:
        raise ValueError("generate_illustration was asked to draw no frames")
    if (carried := BOTH_FRAMES - wanted) and keep is None:
        raise ValueError(
            f"asked to redraw only {_names(wanted)}, but there is no existing "
            f"illustration to take the {_names(carried)} frame from"
        )

    if own_scene:
        prompt = own_prompt(own_scene)
    elif writer is None:
        raise ValueError("no scene was given and there is no model to write one")
    else:
        prompt = await write_cover_prompt(
            writer, product=product, topic=topic, used=list(used), seed=seed, record=record
        )

    # Every render comes before the first write: storing one opens a transaction,
    # which would then hold a database connection through the next render.
    # Together, because the console's request has under 30 seconds on AWS.
    sizes = {ImageFrame.LEAD: lead_size, ImageFrame.COVER: cover_size}
    order = [frame for frame in sizes if frame in wanted]
    tasks = [
        asyncio.create_task(_render(client, prompt, sizes[frame], seed)) for frame in order
    ]
    try:
        renders = await asyncio.gather(*tasks)
    finally:
        # One failed for good: stop the other, whose retries would still be billed.
        for task in tasks:
            task.cancel()
    drawn = dict(zip(order, renders, strict=True))

    async def store_or_keep(frame: ImageFrame) -> GeneratedImage:
        if frame not in drawn:
            # Guarded above: `keep` cannot be None while any frame is carried.
            assert keep is not None
            return keep.lead if frame is ImageFrame.LEAD else keep.cover
        return await _store_frame(
            drawn[frame],
            prompt=prompt.text,
            alt=prompt.alt,
            model=client.model_id,
            session=session,
            max_bytes=max_bytes,
            frame=frame,
        )

    return Illustration(
        lead=await store_or_keep(ImageFrame.LEAD),
        cover=await store_or_keep(ImageFrame.COVER),
    )


async def illustration_from_upload(
    data: bytes,
    *,
    alt: str,
    lead_size: tuple[int, int],
    cover_size: tuple[int, int],
    session: AsyncSession,
    max_bytes: int,
) -> Illustration:
    """A reviewer's own picture, cropped to the article's and the tile's shapes.

    Raises:
        UnsupportedMediaError: not one of the four formats the store accepts.
        ImageError: the right format, but too small or it does not decode.
    """
    prepare_image(data)  # the store's format check, before a decoder sees the bytes
    fitted = await asyncio.to_thread(fit_upload, data, (lead_size, cover_size))
    lead, cover = [
        await _store_frame(
            rendered,
            prompt="",
            alt=alt,
            model=UPLOADED,
            session=session,
            max_bytes=max_bytes,
            frame=frame,
        )
        for rendered, frame in zip(fitted, (ImageFrame.LEAD, ImageFrame.COVER), strict=True)
    ]
    return Illustration(lead=lead, cover=cover)


def _names(frames: Iterable[ImageFrame]) -> str:
    return " and ".join(sorted(frame.value for frame in frames))


async def _render(
    client: ImageClient, prompt: CoverPrompt, size: tuple[int, int], seed: int
) -> RenderedImage:
    """One render, retried ``MAX_RETRIES`` times."""
    width, height = size
    request = ImageRequest(prompt=prompt.text, width=width, height=height, seed=seed)
    for attempt in range(MAX_RETRIES):
        try:
            return await client.render(request)
        except ImageError as exc:
            logger.info("render failed (%s); retry %d", exc, attempt + 1)
            await asyncio.sleep(retry_delay(attempt))
    return await client.render(request)


async def _store_frame(
    rendered: RenderedImage,
    *,
    prompt: str,
    alt: str,
    model: str,
    session: AsyncSession,
    max_bytes: int,
    frame: ImageFrame,
) -> GeneratedImage:
    _assert_fits(rendered, max_bytes=max_bytes, frame=frame)
    stored = await _store(rendered, session=session, frame=frame)

    logger.info(
        "illustration %s: %dx%d, %d bytes, seed %d -> %s",
        frame.value,
        rendered.width,
        rendered.height,
        len(rendered.data),
        rendered.seed,
        stored.src,
    )
    return GeneratedImage(
        src=stored.src,
        alt=alt,
        width=rendered.width,
        height=rendered.height,
        seed=rendered.seed,
        # Recorded per frame, not per pair: after a partial redraw these two
        # genuinely differ. See ``domain/contracts.py::GeneratedImage``.
        prompt=prompt,
        model=model,
    )


def _assert_fits(rendered: RenderedImage, *, max_bytes: int, frame: ImageFrame) -> None:
    """The size gate the store itself does not have.

    ``store_image`` writes whatever it is handed; the ceiling lives on the
    console's *upload* route, which a generated image never passes through. So
    this is the only thing standing between a provider returning something
    enormous and it going straight into the directory every feed render is
    served from.
    """
    if len(rendered.data) > max_bytes:
        raise ImageError(
            f"the {frame.value} render is {len(rendered.data)} bytes, over the "
            f"{max_bytes}-byte store limit"
        )


async def _store(
    rendered: RenderedImage, *, session: AsyncSession, frame: ImageFrame
) -> StoredImage:
    """Store the bytes and check the path is one a document may hold.

    Both failures here mean a bug rather than a bad provider response, and both
    are converted to ``ImageError`` rather than raised: a broken encoder should
    cost a picture, not a run. They are worth checking anyway, because either
    one produces an article whose *first autosave* is refused by
    ``assert_media_is_ours`` — with an error message aimed at a paste the
    reviewer never made.
    """
    try:
        stored = await store_image(rendered.data, session=session)
    except UnsupportedMediaError as exc:
        raise ImageError(
            f"the {frame.value} render is not a format the media store accepts: {exc}"
        ) from exc

    if not MEDIA_SRC_RE.match(stored.src):
        raise ImageError(
            f"the {frame.value} render stored to {stored.src!r}, which is not a path a "
            "document may reference"
        )
    return stored
