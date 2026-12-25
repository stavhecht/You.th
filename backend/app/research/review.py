"""A second look at the topics triage produced, all of them in one list.

**Off** until one live run has been looked at (``CLAUDE.md``, step 5).

Triage reads query groups 25 at a time, and the word lists after it
(``cluster.too_broad``) can only refuse words someone thought of. Measured
2026-12-21, topics like "Changes in fitness and vision" (outcome "understanding
changes") and "Improving fitness and dementia support" reached the shortlist and
took category slots from specific ones. This call shows the model every live
topic together, where a vague or bundled one stands out against the rest, and
asks one verdict per topic.

It gives verdicts only: it never renames a topic or moves its queries, because
a topic's supporting items are matched by the words of its subject and outcome.
**The output is checked, never trusted**: a topic it leaves out, an id it
invents or a duplicate pointing at nothing is kept, and a failed call keeps
every topic. It never judges whether a claim is true.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.llm.base import LLMError, LLMResult
from app.research.contracts import CandidateTopic

logger = logging.getLogger(__name__)

REVIEW_MAX_TOKENS = 4_000


class Verdict(StrEnum):
    keep = "keep"
    too_broad = "too_broad"
    two_topics = "two_topics"
    same_as = "same_as"


class TopicVerdict(BaseModel):
    model_config = ConfigDict(json_schema_extra={"description": "The verdict on one topic."})

    id: int = Field(description="The topic's id from the list.")
    verdict: Verdict
    same_as: int | None = Field(
        default=None, description="For same_as: the id of the earlier topic it repeats."
    )
    reason: str = Field(
        default="", max_length=100, description="A few words; empty for keep."
    )


class ReviewOutput(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "One verdict for every topic in the list."}
    )

    verdicts: list[TopicVerdict]


REVIEW_SYSTEM_PROMPT = """\
You check proposed article topics for a wellness, fitness and health \
publication before anyone researches them. Each topic must be one article: one \
reader's question about one specific thing.

Return one verdict for every topic id:
- keep: it names one specific substance, food, activity, practice, habit, \
condition or body function. That is enough, even when its outcome is broad or \
missing. Like "Creatine before bed", "Zone 2 training for heart health", \
"Ashwagandha for stress", "Swimming for fitness", "Migraine".
- too_broad: the subject is a whole field or category rather than one thing \
(like "chronic illness", "healthy living", "medical care"), so no single \
article could answer it. Judge the subject: a specific subject is never too \
broad because of its outcome.
- two_topics: it joins two unrelated subjects that would each need their own \
article, like "Yoga and vitamin D" or "Sleep and protein bars". One condition \
with its prevention, detection or treatment is one topic, and so is a link \
between two things, like "Gum disease and heart health".
- same_as: it asks the same question as an earlier topic in the list; put that \
topic's id in same_as.

Give a reason of a few words for every verdict except keep. Judge only whether \
the topic is one clear article, not whether it is popular, true or well \
researched. When unsure, keep."""


class StructuredModel(Protocol):
    """A model that answers in a schema; the triage clients are one."""

    async def structured(
        self,
        *,
        call: str,
        system: str,
        user: str,
        output_format: type[BaseModel],
        max_tokens: int,
    ) -> LLMResult[Any]: ...


def build_review_user_prompt(topics: list[CandidateTopic]) -> str:
    lines = []
    for index, topic in enumerate(topics):
        outcome = f"; outcome: {topic.outcome}" if topic.outcome else ""
        lines.append(f"{index}: {topic.canonical_topic} (subject: {topic.subject}{outcome})")
    return "Topics:\n" + "\n".join(lines)


async def ask_review(model: StructuredModel, topics: list[CandidateTopic]) -> ReviewOutput:
    result = await model.structured(
        call="research topic review",
        system=REVIEW_SYSTEM_PROMPT,
        user=build_review_user_prompt(topics),
        output_format=ReviewOutput,
        max_tokens=REVIEW_MAX_TOKENS,
    )
    output: ReviewOutput = result.output
    return output


def apply_review(topics: list[CandidateTopic], output: ReviewOutput) -> int:
    """Discard what the review refused; returns how many topics got no verdict. Pure
    but for the candidates' status. ``topics`` is the list the model was shown."""
    seen: set[int] = set()
    # In list order, so an earlier topic is settled before a later one points at it.
    for item in sorted(output.verdicts, key=lambda v: v.id):
        if not 0 <= item.id < len(topics) or item.id in seen:
            continue  # an invented id, or a second verdict for one topic
        seen.add(item.id)
        topic = topics[item.id]
        why = item.reason.strip()
        if item.verdict is Verdict.too_broad:
            topic.discard(f"too broad for one article (review: {why or 'no reason given'})")
        elif item.verdict is Verdict.two_topics:
            topic.discard(f"two topics in one (review: {why or 'no reason given'})")
        elif item.verdict is Verdict.same_as:
            other = item.same_as
            # Only an earlier topic still standing: never both of a pair, never a loop.
            if other is None or not 0 <= other < item.id or not topics[other].live:
                continue
            topic.discard(f"same topic as {topics[other].canonical_topic!r} (review)")
    return len(topics) - len(seen)


async def review_or_keep(
    model: StructuredModel | None, topics: list[CandidateTopic]
) -> str | None:
    """Review the live topics, keeping them all on any failure. Returns a note
    for the run when the review was skipped, failed or partial."""
    if model is None or not topics:
        return None
    try:
        output = await ask_review(model, topics)
    except LLMError as exc:
        logger.warning("research topic review failed, keeping every topic: %s", exc)
        return f"topic review failed ({exc}); every topic was kept"
    unanswered = apply_review(topics, output)
    if unanswered:
        return (
            f"topic review gave no verdict for {unanswered} of {len(topics)} "
            "topics; they were kept"
        )
    return None
