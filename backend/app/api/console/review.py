"""The review queue: reading, editing, illustrating, approving and rejecting drafts."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import ValidationError

from app.api.console.media import read_image_upload
from app.api.console.schemas import (
    ArticleDetailOut,
    CardPreviewOut,
    CorrectionRequest,
    GeneratedFrameOut,
    IllustrationOut,
    QueuePageOut,
    RegenerateIllustrationRequest,
    RejectRequest,
    SaveContentRequest,
    SetMetaRequest,
    SetSubjectRequest,
    WithdrawRequest,
)
from app.api.deps import (
    IdPath,
    IllustrationThrottleDep,
    ReviewerDep,
    SessionDep,
    SettingsDep,
    require_reviewer,
)
from app.domain.contracts import Illustration
from app.domain.enums import (
    ArticleStatus,
    ImageFrame,
)
from app.imagery.base import ImageError
from app.imagery.factory import build_image_client, build_scene_model
from app.imagery.prompt import banned_word
from app.llm.base import LLMError
from app.services.illustration import (
    BOTH_FRAMES,
    feed_prompts,
    fresh_seed,
    generate_illustration,
    illustration_from_upload,
)
from app.services.media import UnsupportedMediaError
from app.services.review import EditConflict, ReviewError, ReviewService

logger = logging.getLogger(__name__)

#: How long one press may draw, by ``DEPLOYMENT``. Lambda is stopped at 29 seconds,
#: which would lose the picture and leave the reviewer with no reason.
DRAW_SECONDS: dict[str, float | None] = {"server": None, "serverless": 25.0}

router = APIRouter(dependencies=[Depends(require_reviewer)], tags=["console"])


@router.get("/articles", response_model=QueuePageOut)
async def list_queue(
    session: SessionDep,
    status_filter: Annotated[ArticleStatus, Query(alias="status")] = (
        ArticleStatus.PENDING_REVIEW
    ),
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> QueuePageOut:
    """The review queue, newest first.

    ``status`` is a parameter so the console can also show the
    ``validation_failed`` tab — those drafts are never approvable, but they are
    the system's prompt-bug feedback loop, and hiding them makes invariant #2
    enforcement invisible.
    """
    try:
        items, next_cursor = await ReviewService(session).queue(status_filter, cursor, limit)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return QueuePageOut.model_validate({"items": items, "next_cursor": next_cursor})


@router.get("/articles/{article_id}", response_model=ArticleDetailOut)
async def get_article_detail(article_id: IdPath, session: SessionDep) -> ArticleDetailOut:
    """Draft, sources and validation report in one request.

    One request rather than three because the review screen renders the editor
    and the sources panel together — the "fast source access" requirement is
    about the reviewer's time, and a waterfall of requests spends it.
    """
    try:
        detail = await ReviewService(session).article_detail(article_id)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ArticleDetailOut(**detail)


@router.patch("/articles/{article_id}/content", status_code=status.HTTP_204_NO_CONTENT)
async def save_content(
    article_id: IdPath,
    payload: SaveContentRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Autosave editor content into ``edited_content``.

    Debounced ~800ms client-side, so this must be cheap and idempotent. Writes
    ``edited_content`` only; ``original_content`` is immutable and the DB
    trigger enforces that independently of this handler.
    """
    conditional = {"base": payload.base} if "base" in payload.model_fields_set else {}
    try:
        await ReviewService(session).save_edits(
            article_id, payload.content, reviewer.id, **conditional
        )
    except EditConflict as exc:
        raise HTTPException(status.HTTP_412_PRECONDITION_FAILED, detail=str(exc)) from exc
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/articles/{article_id}/subject", status_code=status.HTTP_204_NO_CONTENT)
async def set_subject(
    article_id: IdPath,
    payload: SetSubjectRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Classify what kind of thing the article assesses.

    Separate from the content PATCH, and not part of approve, because it is the
    one field a reviewer may legitimately change *after* publication: it drives
    a colour and a browse listing rather than a word the reader was shown, and
    getting it wrong should be correctable without touching the article.
    """
    try:
        await ReviewService(session).set_subject(article_id, payload.subject, reviewer.id)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/articles/{article_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve(article_id: IdPath, session: SessionDep, reviewer: ReviewerDep) -> None:
    """Publish. The only path to ``published`` in the entire system.

    409 when the article isn't in ``pending_review``, or when editing has
    orphaned a citation. The detail names the specific handles — a reviewer
    needs to know which citation broke, not merely that one did.
    """
    try:
        await ReviewService(session).approve(article_id, reviewer.id)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/articles/{article_id}/reject", status_code=status.HTTP_204_NO_CONTENT)
async def reject(
    article_id: IdPath,
    payload: RejectRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Reject with a required reason. Terminal.

    Reachable from ``pending_review`` and from ``validation_failed``. The
    latter is the console's discard action: with no DELETE on articles this is
    the only way a draft leaves a queue tab, and a failed draft with no
    available action simply accumulates.
    """
    try:
        await ReviewService(session).reject(article_id, reviewer.id, payload.reason)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/articles/{article_id}/meta", status_code=status.HTTP_204_NO_CONTENT)
async def set_meta(
    article_id: IdPath, payload: SetMetaRequest, session: SessionDep, reviewer: ReviewerDep
) -> None:
    """Fix a draft's headline, summary or verdict.

    409 when the article is not pending review, or when the verdict would rise
    past the ceiling the cited evidence sets. The model's own values are kept.
    """
    try:
        await ReviewService(session).set_meta(
            article_id,
            reviewer.id,
            headline=payload.headline,
            summary=payload.summary,
            verdict=payload.verdict,
        )
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.patch("/articles/{article_id}/correction", status_code=status.HTTP_204_NO_CONTENT)
async def save_correction(
    article_id: IdPath,
    payload: SaveContentRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Autosave a correction to a published article. Readers do not see it yet."""
    conditional = {"base": payload.base} if "base" in payload.model_fields_set else {}
    try:
        await ReviewService(session).save_correction(
            article_id, payload.content, reviewer.id, **conditional
        )
    except EditConflict as exc:
        raise HTTPException(status.HTTP_412_PRECONDITION_FAILED, detail=str(exc)) from exc
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/articles/{article_id}/correction", status_code=status.HTTP_204_NO_CONTENT)
async def publish_correction(
    article_id: IdPath,
    payload: CorrectionRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Put the typed correction live, with a note readers will see."""
    try:
        await ReviewService(session).publish_correction(article_id, reviewer.id, payload.note)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/articles/{article_id}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw(
    article_id: IdPath,
    payload: WithdrawRequest,
    session: SessionDep,
    reviewer: ReviewerDep,
) -> None:
    """Take a published article down, with a required reason. Terminal."""
    try:
        await ReviewService(session).withdraw(article_id, reviewer.id, payload.reason)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/articles/{article_id}/card", response_model=CardPreviewOut)
async def get_card_preview(article_id: IdPath, session: SessionDep) -> CardPreviewOut:
    """The feed tile this draft would publish as. Read-only.

    Derived by the same ``services/card.py::derive_card`` that runs inside
    ``approve()``, from ``COALESCE(edited_content, original_content)`` — so it
    reflects the reviewer's edits as of their last autosave, and the console
    flushes before asking, exactly as it does before approving.

    A separate route from the article detail because the two have opposite
    caching lives: a draft is fetched once per review session, while a tile has
    to be right at the moment somebody looks at it.
    """
    try:
        card = await ReviewService(session).card_preview(article_id)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return CardPreviewOut(**card)


@router.post("/articles/{article_id}/illustration", response_model=IllustrationOut)
async def regenerate_illustration(
    article_id: IdPath,
    session: SessionDep,
    settings: SettingsDep,
    reviewer: ReviewerDep,
    throttle: IllustrationThrottleDep,
    payload: RegenerateIllustrationRequest | None = None,
) -> IllustrationOut:
    """Draw this article's pictures again, from a new scene.

    ``prompt`` is the reviewer's own description of the picture, used in place of
    a scene the light model picks. It may not ask for text, brands or
    jewellery either; it may say what a label reads.

    ``frames`` picks which — both by default, or just the article's own
    ``lead`` or just the feed tile's ``cover``. The two are independent because
    they are seen in different places and judged separately: a reviewer who
    likes the picture in the prose and not the one on the tile would otherwise
    have to give up the first to fix the second, and pay twice to do it.
    Redrawing one alone is safe because the reviewer approves both.

    The one console action that bills an external provider per press, which is
    why it is the one with a spend budget in front of it. The budget is checked
    **before** the render for the same reason ``login_throttle`` is checked
    before the Argon2 hash: a limit applied after the expensive part protects
    nothing. It counts renders, so a one-frame press costs half a two-frame one.

    **Does not touch the document.** The response carries both frames and the
    console swaps the editor's image node itself, so the new ``src`` reaches
    ``edited_content`` through autosave and its media check. See
    ``ReviewService.set_illustration``.

    Status codes: 409 for a draft that is not ``pending_review`` *or* for a
    one-frame redraw on an article with no imagery to keep the other from, 429
    when the budget is spent, 503 when no image provider is configured, 502
    when the provider failed, 422 when ``prompt`` asks for what is banned.
    """
    own_scene = payload.prompt if payload is not None else None
    if own_scene and (word := banned_word(own_scene)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Pictures may not show text, brands or jewellery. "
                f'Take "{word}" out and try again. '
                'A ring is fine as "a smart ring" or "gymnastic rings". '
                "Every picture is already drawn without text, so there is no need to ask."
            ),
        )
    requested = frozenset(payload.frames) if payload is not None else BOTH_FRAMES
    service = ReviewService(session)
    try:
        article = await service.article_for_illustration(article_id)
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if article.status != ArticleStatus.PENDING_REVIEW:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"cannot regenerate imagery for an article in state "
                f"'{article.status}'; only drafts pending review can be changed"
            ),
        )

    # A frame not being redrawn has to come from somewhere, and half an
    # illustration is not a thing this system can hold: a cover with no lead is
    # a tile picture with nothing in the article to pair it against. Refused
    # here rather than quietly upgraded to both, because the upgrade would bill
    # two renders to someone who asked for one.
    keep = _stored_illustration(article.generated_imagery, article_id)
    if keep is None and requested != BOTH_FRAMES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This draft has no generated pictures yet, so there is no other "
                "frame to keep. Regenerate both."
            ),
        )

    if (wait := await throttle.retry_after(reviewer.id)) is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Too many image regenerations. Try again in {int(wait) + 1}s — "
                "each render is billed to the project's account."
            ),
            headers={"Retry-After": str(int(wait) + 1)},
        )

    try:
        client = build_image_client(settings)
        writer = None if own_scene else build_scene_model(settings)
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    if client is None or (writer is None and not own_scene):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Image generation is off or not configured on this server. "
                "It needs IMAGE_PROVIDER=huggingface and IMAGE_GEN_KEY set to a "
                "Hugging Face token with the 'Make calls to Inference "
                "Providers' permission."
            ),
        )

    used = await feed_prompts(session, article.product)
    # Ends the reads: with retries the calls below can take minutes, and must not
    # hold a pooled connection for them. ``set_illustration`` re-checks the status.
    await session.commit()
    # Counted before drawing: a press that fails or runs out of time may still have
    # had a picture drawn and billed.
    await throttle.record(reviewer.id, len(requested))
    try:
        async with asyncio.timeout(DRAW_SECONDS[settings.deployment]):
            illustration = await generate_illustration(
                client,
                writer,
                own_scene=own_scene,
                product=article.product,
                topic=article.topic,
                used=used,
                lead_size=(settings.image_lead_width, settings.image_lead_height),
                cover_size=(settings.image_cover_width, settings.image_cover_height),
                session=session,
                max_bytes=settings.media_max_bytes,
                seed=fresh_seed(),
                frames=requested,
                keep=keep,
            )
    except (ImageError, TimeoutError) as exc:
        # 502, not 500: the failure is upstream and the reviewer's next useful
        # action is to try again, which a 500 would not suggest.
        logger.warning("regenerating imagery for article %s failed: %s", article_id, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"No picture could be generated: {str(exc) or 'it took too long'}. "
                "Try again, or add your own with Upload picture."
            ),
        ) from exc

    await service.set_illustration(
        article_id, illustration.model_dump(mode="json"), reviewer.id
    )
    return _illustration_out(illustration, requested)


@router.post("/articles/{article_id}/illustration/upload", response_model=IllustrationOut)
async def upload_illustration(
    article_id: IdPath,
    session: SessionDep,
    settings: SettingsDep,
    reviewer: ReviewerDep,
    file: Annotated[UploadFile, File(description="A PNG, JPEG, GIF or WebP image")],
    alt: Annotated[str, Form(max_length=500)] = "",
) -> IllustrationOut:
    """The reviewer's own picture in place of a generated one.

    For a draft whose generation failed. Cropped here to the article's shape and
    the tile's, so the pair behaves exactly like a drawn one; the console then
    puts ``lead`` into the document, as after a regenerate. Bills nothing.

    413 and 415 as for any upload, 409 outside ``pending_review``.
    """
    data = await read_image_upload(file, settings.media_max_bytes)
    service = ReviewService(session)
    try:
        illustration = await illustration_from_upload(
            data,
            alt=alt.strip(),
            lead_size=(settings.image_lead_width, settings.image_lead_height),
            cover_size=(settings.image_cover_width, settings.image_cover_height),
            session=session,
            max_bytes=settings.media_max_bytes,
        )
        await service.set_illustration(
            article_id, illustration.model_dump(mode="json"), reviewer.id
        )
    except (UnsupportedMediaError, ImageError) as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)
        ) from exc
    except ReviewError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _illustration_out(illustration, BOTH_FRAMES)


def _illustration_out(
    illustration: Illustration, redrawn: frozenset[ImageFrame]
) -> IllustrationOut:
    return IllustrationOut(
        lead=GeneratedFrameOut(src=illustration.lead.src, alt=illustration.lead.alt),
        cover=GeneratedFrameOut(src=illustration.cover.src, alt=illustration.cover.alt),
        # Sorted so the field is stable across requests; `redrawn` is a set.
        redrawn=sorted(redrawn, key=lambda frame: frame.value),
    )


def _stored_illustration(raw: Any, article_id: str) -> Illustration | None:
    """The article's current frames, or ``None`` if it has none we can read.

    A row that fails to parse is treated as no row at all, which costs a
    reviewer nothing worse than being told to redraw both. The alternative —
    letting a ``ValidationError`` out of here — turns a stale JSON shape into a
    500 on a button whose entire job is to replace that JSON.
    """
    if not isinstance(raw, dict):
        return None
    try:
        return Illustration.model_validate(raw)
    except ValidationError:
        logger.warning(
            "article %s has generated_imagery in a shape this build cannot read; "
            "treating it as absent",
            article_id,
        )
        return None
