"""The topic review's verdicts are checked, and a failed review keeps every topic."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel

from app.llm.base import LLMError, LLMResult, TokenUsage
from app.research.contracts import CandidateTopic, Category
from app.research.review import (
    ReviewOutput,
    TopicVerdict,
    Verdict,
    apply_review,
    build_review_user_prompt,
    review_or_keep,
)


def _topic(name: str, subject: str, outcome: str = "") -> CandidateTopic:
    return CandidateTopic(
        topic_id=str(uuid.uuid4()),
        canonical_topic=name,
        category=Category.WELLNESS,
        subject=subject,
        outcome=outcome,
        queries=[name],
    )


def _topics() -> list[CandidateTopic]:
    return [
        _topic("Magnesium and anxiety", "magnesium", "anxiety"),
        _topic("Changes in fitness and vision", "vision", "understanding changes"),
        _topic("Dementia diagnosis", "dementia", "diagnosis"),
        _topic("Diagnosing dementia early", "dementia", "early diagnosis"),
    ]


def _verdict(id: int, verdict: Verdict, same_as: int | None = None) -> TopicVerdict:
    return TopicVerdict(id=id, verdict=verdict, same_as=same_as, reason="because")


class _Model:
    def __init__(self, output: ReviewOutput | Exception) -> None:
        self.output = output
        self.users: list[str] = []

    async def structured(
        self,
        *,
        call: str,
        system: str,
        user: str,
        output_format: type[BaseModel],
        max_tokens: int,
    ) -> LLMResult[Any]:
        self.users.append(user)
        if isinstance(self.output, Exception):
            raise self.output
        return LLMResult(output=self.output, usage=TokenUsage())


def test_refused_topics_are_discarded_with_the_reason() -> None:
    topics = _topics()
    unanswered = apply_review(
        topics,
        ReviewOutput(
            verdicts=[
                _verdict(0, Verdict.keep),
                _verdict(1, Verdict.too_broad),
                _verdict(2, Verdict.keep),
                _verdict(3, Verdict.same_as, same_as=2),
            ]
        ),
    )
    assert [t.live for t in topics] == [True, False, True, False]
    assert topics[1].discard_reason == "too broad for one article (review: because)"
    assert topics[3].discard_reason == "same topic as 'Dementia diagnosis' (review)"
    assert unanswered == 0


def test_what_the_model_leaves_out_or_invents_is_kept() -> None:
    topics = _topics()
    unanswered = apply_review(
        topics,
        ReviewOutput(
            verdicts=[
                _verdict(7, Verdict.too_broad),  # no such topic
                _verdict(0, Verdict.keep),
                _verdict(0, Verdict.too_broad),  # a second verdict for one topic
            ]
        ),
    )
    assert all(t.live for t in topics)
    assert unanswered == 3


def test_a_duplicate_needs_an_earlier_topic_still_standing() -> None:
    """Never both of a pair, and never pointing forward, at itself or at a refused one."""
    topics = _topics()
    apply_review(
        topics,
        ReviewOutput(
            verdicts=[
                _verdict(1, Verdict.too_broad),
                _verdict(2, Verdict.same_as, same_as=3),  # forward
                _verdict(3, Verdict.same_as, same_as=1),  # at a refused topic
                _verdict(0, Verdict.same_as, same_as=None),
            ]
        ),
    )
    assert [t.live for t in topics] == [True, False, True, True]


def test_a_duplicate_answered_before_its_refused_original_is_kept() -> None:
    """The model may answer out of order; the pair must not both go."""
    topics = _topics()
    apply_review(
        topics,
        ReviewOutput(
            verdicts=[
                _verdict(3, Verdict.same_as, same_as=2),
                _verdict(2, Verdict.too_broad),
            ]
        ),
    )
    assert [t.live for t in topics] == [True, True, False, True]


def test_the_prompt_lists_every_topic_with_its_subject_and_outcome() -> None:
    prompt = build_review_user_prompt(_topics()[:2])
    assert "0: Magnesium and anxiety (subject: magnesium; outcome: anxiety)" in prompt
    assert "1: Changes in fitness and vision (subject: vision; outcome: understanding" in prompt


async def test_a_failed_review_keeps_every_topic_and_says_so() -> None:
    topics = _topics()
    note = await review_or_keep(_Model(LLMError("server gone")), topics)
    assert all(t.live for t in topics)
    assert note is not None and note.startswith("topic review failed")


async def test_no_model_means_no_review_and_no_note() -> None:
    topics = _topics()
    assert await review_or_keep(None, topics) is None
    assert all(t.live for t in topics)


async def test_a_partial_answer_is_applied_and_noted() -> None:
    topics = _topics()
    model = _Model(ReviewOutput(verdicts=[_verdict(1, Verdict.too_broad)]))
    note = await review_or_keep(model, topics)
    assert not topics[1].live and topics[1].discard_reason is not None
    assert topics[1].discard_reason.startswith("too broad for one article")
    assert note == "topic review gave no verdict for 3 of 4 topics; they were kept"
