"""The Personal Configuration quiz: its questions, and the caller's own answers.

The answers live under ``/readers/me``, not ``/users``: ``users`` is the reviewer
roster. Whose answers they are comes from the token, never from the request.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status

from app.api.deps import ReaderDep, SessionDep
from app.api.public.feed import PUBLIC_CACHE
from app.api.public.readers import reader_out
from app.api.public.schemas import (
    OnboardingConfigOut,
    OnboardingRequest,
    OnboardingSelectionsOut,
    ReaderOut,
)
from app.services.onboarding import InvalidSelection, OnboardingService

router = APIRouter(tags=["onboarding"])


@router.get("/onboarding/config", response_model=OnboardingConfigOut)
async def onboarding_config(session: SessionDep, response: Response) -> OnboardingConfigOut:
    """Questions, limits and every active option, in display order."""
    response.headers.update(PUBLIC_CACHE)
    return OnboardingConfigOut.model_validate(await OnboardingService(session).config())


@router.get("/readers/me/onboarding", response_model=OnboardingSelectionsOut)
async def my_selections(reader: ReaderDep, session: SessionDep) -> OnboardingSelectionsOut:
    return OnboardingSelectionsOut(**await OnboardingService(session).selections(reader.id))


@router.post("/readers/me/onboarding", response_model=ReaderOut)
async def submit_onboarding(
    payload: OnboardingRequest, reader: ReaderDep, session: SessionDep
) -> ReaderOut:
    """Save the quiz: the first run, a later edit, or a skip.

    Answers with the updated account, so the client knows at once that the quiz
    is done and whether the feed is now personalised.
    """
    try:
        row = await OnboardingService(session).submit(
            reader.id,
            version=payload.onboarding_version,
            topics=payload.topics,
            subtopics=payload.subtopics,
            goals=payload.goals,
            trends=payload.trends,
            skipped=payload.skipped,
        )
    except InvalidSelection as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    return await reader_out(row, session)
