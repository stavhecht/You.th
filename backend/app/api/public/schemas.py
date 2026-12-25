"""Public API response models.

These define the contract the frontend types mirror
(``frontend/src/types/api.ts``). Nothing here exposes anything about the
pipeline, the model, or the review process — the public surface knows only
about published articles.

Note what is absent: no ``status`` field (everything here is published by
definition), no ``original_content`` (the draft is an internal artifact), no
reviewer identity.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.api.schemas_base import CamelModel, EmailAddress, UuidStr
from app.domain.enums import ContactKind, StudyType, Subject, TaxonomyType, Verdict


class SourceOut(CamelModel):
    """A cited paper, as shown under an article."""

    title: str
    journal: str | None
    year: int | None
    study_type: StudyType
    citation_handle: str
    #: Resolved link — DOI URL preferred, PubMed as fallback. Guaranteed
    #: non-null: a source without a resolvable identifier cannot be cited.
    url: str
    pmid: str | None
    doi: str | None
    #: The literature has withdrawn this paper since we cited it. Shown to the
    #: reader on the source itself, not only in the article banner — a reader
    #: who scrolls to the citations should not have to infer which one it was.
    retracted: bool = False


class CitationOut(CamelModel):
    claim: str
    handles: list[str]


class FeedCardOut(CamelModel):
    """One masonry card. Derived from the article, never generated."""

    slug: str
    headline: str
    excerpt: str
    verdict: Verdict
    verdict_qualifier: str | None
    #: The article's own first picture, materialised at publish time. Null is
    #: the normal case and not a missing asset — the tile falls back to type.
    image: str | None = None
    image_alt: str | None = None
    #: What kind of thing this assesses. Null until a reviewer classifies it;
    #: the tile then renders in ink rather than in a subject hue.
    subject: Subject | None = None
    published_at: datetime


class FeedFacetsOut(CamelModel):
    """Counts for the browse drawer.

    ``subjects`` and ``verdicts`` are sparse — a key is absent when nothing is
    published under it, so a client must default to zero rather than assume the
    enum is fully populated. They also do **not** sum to ``total``: an
    unclassified article is counted in the total and in no subject.
    """

    total: int
    subjects: dict[str, int]
    verdicts: dict[str, int]


class FeedPageOut(CamelModel):
    items: list[FeedCardOut]
    #: Opaque cursor. Null when there are no further pages. Cursor-based rather
    #: than offset-based because the feed is append-ish and offsets skip or
    #: repeat items when something publishes mid-scroll. A search's cursor is
    #: opaque too, and is not interchangeable with the feed's.
    next_cursor: str | None = None
    #: Null for the feed. For a search, ``text`` when the articles matched the
    #: words, ``similar`` when nothing did and these are titles spelled like
    #: the query — which the page must say, because they can be wrong.
    match: Literal["text", "similar"] | None = None


class CorrectionOut(CamelModel):
    """One published correction: when, and what changed."""

    at: datetime
    note: str


class ArticleOut(CamelModel):
    """The full on-tap article."""

    slug: str
    headline: str
    summary: str
    verdict: Verdict
    verdict_qualifier: str | None
    subject: Subject | None = None
    product: str
    target_claims: list[str]
    ingredients: list[str]
    #: TipTap document. Citation nodes carry ``sourceIds`` matching
    #: ``SourceOut.citation_handle``.
    content: dict[str, Any]
    sources: list[SourceOut]
    citations: list[CitationOut]
    evidence_grade: StudyType
    published_at: datetime
    #: Set when a cited source has been retracted since publication. The
    #: article stays up and stays readable — a human decides whether the
    #: conclusion still holds — but the reader is told before they read it.
    #: See scripts/check_retractions.py.
    retraction_notice: bool = False
    #: Every change made to the text after publication, oldest first.
    corrections: list[CorrectionOut] = Field(default_factory=list)
    #: Who checked and approved it: the reviewer's name as an admin set it,
    #: never an email. Null only if that reviewer's account was removed.
    reviewer_name: str | None = None
    #: Set from a server constant, never from model output — the model cannot
    #: forget it, reword it, or drop it.
    disclaimer: str = Field(
        default="This article is informational and is not medical advice. "
        "Talk to a qualified professional about your own situation."
    )


# --- reader accounts -------------------------------------------------------
#
# The public side's own auth surface. Nothing here overlaps the console's: a
# reader has no role, sees no draft, and its token is minted with a different
# `typ` claim so it cannot be presented to /api/console at all.


#: Each class a reader's new password must contain, with the words the 422
#: names it by. The sign-up form restates these (`frontend/src/lib/password.ts`);
#: the two lists must change together, or the form passes a password the
#: server refuses.
PASSWORD_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a lowercase letter", re.compile(r"[a-z]")),
    ("a capital letter", re.compile(r"[A-Z]")),
    ("a number", re.compile(r"[0-9]")),
    ("a special character", re.compile(r"[^A-Za-z0-9]")),
)


class SignupRequest(CamelModel):
    email: EmailAddress
    #: A ceiling is fine; what must not appear is a *low* ceiling, which is the
    #: classic tell that something downstream is storing the plaintext.
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(min_length=1, max_length=80)
    newsletter: bool = False

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return _check_password_policy(value)


def _check_password_policy(value: str) -> str:
    missing = [name for name, rule in PASSWORD_RULES if not rule.search(value)]
    if missing:
        raise ValueError(f"password needs {', '.join(missing)}")
    return value


class ForgotPasswordRequest(CamelModel):
    email: EmailAddress


class ResetPasswordRequest(CamelModel):
    token: str = Field(min_length=1, max_length=2000)
    #: Same policy as signup.
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return _check_password_policy(value)


class GoogleSignInRequest(CamelModel):
    #: The ID token from Google Identity Services. Real ones are ~1-1.5 KB.
    credential: str = Field(min_length=1, max_length=4096)


class ReaderLoginRequest(CamelModel):
    email: EmailAddress
    password: str = Field(min_length=1, max_length=200)


class ReaderTokenResponse(BaseModel):
    """OAuth 2's snake_case field names, deliberately not camelCased.

    Same reasoning as the console's ``TokenResponse``: that shape is a
    standard, not our house style.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ReaderOut(CamelModel):
    id: str
    email: str
    display_name: str
    newsletter: bool
    #: They opened the link mailed to ``email``.
    email_verified: bool = False
    #: Open the onboarding quiz: neither finished nor skipped yet.
    onboarding_required: bool
    #: Something they picked orders their feed.
    personalised: bool


class OnboardingStepOut(CamelModel):
    type: TaxonomyType
    question: str
    hint: str
    min: int
    max: int | None
    #: Subtopics only: the limit inside each area.
    max_per_topic: int | None
    skippable: bool


class OnboardingOptionOut(CamelModel):
    slug: str
    label: str
    #: A ``/api/media`` path, or null for an option without a picture.
    image: str | None


class OnboardingSubtopicOut(OnboardingOptionOut):
    topic: str


class OnboardingGoalOut(OnboardingOptionOut):
    #: Offered when any of these is picked.
    topics: list[str]
    #: Listed first when any of these is.
    subtopics: list[str]


class OnboardingConfigOut(CamelModel):
    """The whole quiz. Every list is in display order."""

    version: int
    steps: list[OnboardingStepOut]
    topics: list[OnboardingOptionOut]
    subtopics: list[OnboardingSubtopicOut]
    goals: list[OnboardingGoalOut]
    trends: list[OnboardingOptionOut]


class OnboardingSelectionsOut(CamelModel):
    topics: list[str]
    subtopics: list[str]
    goals: list[str]
    trends: list[str]


#: Far above any real answer; stops a request carrying a megabyte of slugs.
_Slugs = Annotated[list[Annotated[str, Field(max_length=64)]], Field(max_length=100)]


class OnboardingRequest(CamelModel):
    onboarding_version: int
    topics: _Slugs = Field(default_factory=list)
    subtopics: _Slugs = Field(default_factory=list)
    goals: _Slugs = Field(default_factory=list)
    trends: _Slugs = Field(default_factory=list)
    #: Skipped the whole quiz: remember that, and leave every selection alone.
    skipped: bool = False

    @model_validator(mode="after")
    def _a_skip_carries_no_answers(self) -> OnboardingRequest:
        if self.skipped and (self.topics or self.subtopics or self.goals or self.trends):
            raise ValueError("a skipped quiz carries no selections")
        return self


class VerifyEmailRequest(CamelModel):
    token: str = Field(min_length=1, max_length=2000)


class UpdateReaderRequest(CamelModel):
    """Patch semantics: an omitted field is left alone."""

    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    newsletter: bool | None = None


class DeleteAccountRequest(CamelModel):
    """The reader's current password, re-entered to confirm an erasure.

    A bearer token alone is not enough to destroy an account: it sits in
    ``localStorage`` for thirty days, and anything that reads it — a shared
    computer, a stolen laptop — should not be able to erase someone's data
    with it.
    """

    password: str = Field(min_length=1, max_length=200)


class FolderOut(CamelModel):
    id: str
    name: str
    count: int


class CreateFolderRequest(CamelModel):
    name: str = Field(min_length=1, max_length=60)


class SaveRequest(CamelModel):
    """Which shelf to put it on. Omitted means the reader's first folder."""

    folder_id: UuidStr | None = None


class SavedCardOut(FeedCardOut):
    """A feed card plus which folder it is on, so the grid can render both."""

    folder_id: str


class SavedPageOut(CamelModel):
    folders: list[FolderOut]
    items: list[SavedCardOut]


# --- contact ---------------------------------------------------------------


class ContactRequestIn(CamelModel):
    kind: ContactKind = ContactKind.OTHER
    name: str = Field(min_length=1, max_length=80)
    #: Without a way to reply, a request we can answer is indistinguishable
    #: from one we cannot.
    email: EmailAddress
    link: str | None = Field(default=None, max_length=2000)
    #: May be empty when a link says it all; ``ContactService.submit`` refuses
    #: a message with neither.
    note: str = Field(default="", max_length=4000)
