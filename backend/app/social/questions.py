"""The question a proposed topic's article would answer, written from its posts.

"Smart ring for sleep" names two things and asks nothing. The posts behind it
already ask: "Is the Oura Ring 5 worth it?", "This smart ring caught my sleep
apnea". It also searches better: on 2026-11-05 extraction kept that label whole
as the product, a quoted phrase PubMed will not match, and gave "smart rings"
for the question.

One call per weekly run, for the proposed topics that have no question yet, and
one more for those whose question was refused, told why. A topic still without
one is asked again the next week. A failure costs the question, never the run:
the desk and a promotion fall back to the label.

A question must name the topic's subject **and outcome** (2026-12-16). Checking
the subject alone refused "Does strength training really build muscle and
strength?" for "Workout for strength" (the model was never told the rule) and,
once told, passed "Does stress really make you dumber?" for "Stress for calm":
kept the word, changed the claim. Replayed on that week's ten topics (Bonsai):
before, 8 of 10 had a question and both misses were false refusals; now 9 of 10,
in 2 calls. The retry rescued "Fitness for motivation" ("build strength" ->
"build motivation"); "Stress for calm" was refused twice with the same question.
The examples carry no "really"/"actually": with them, every question had one.

The output models have **no docstrings**: Pydantic would send them to the model
as part of the grammar.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.models import SocialPost, SocialPostTopic, SocialTopic
from app.intel.reader import StructuredCall, local_call
from app.pipeline.steps.appraise import same_stem
from app.research.normalize import normalize_query, singular
from app.research.trends.documents import NEAR_DUPLICATE_JACCARD, jaccard
from app.social.contracts import CollectionError, CollectionStatus, SourceLog

logger = logging.getLogger(__name__)

TITLES_PER_TOPIC = 8
MAX_WORDS = 14
MAX_TOKENS = 1_000
#: The first word of a question that can be answered yes or no.
_YES_NO_OPENERS = frozenset({"do", "does", "is", "are", "can", "will", "should"})

#: What a question says around its subject and claim. Singular like the words it is
#: taken from: "does" reads "doe" there, and stayed in as if it were content.
_FILLER_WORDS = {"a", "an", "the", "really", "actually", "truly", "accurately"}
_WORDING = frozenset(singular(word) for word in _YES_NO_OPENERS | _FILLER_WORDS)

QUESTION_SYSTEM_PROMPT = """\
You turn what people online are saying into the question an evidence-checking \
article would answer.
For each topic you get its name and the titles of real posts about it. Write one \
question for each.
Rules:
- A yes/no question an everyday reader would ask, at most 12 words, ending in "?".
- It names the thing and what it is said to do, as the posts claim it. The generic \
thing, not one brand.
- It uses the topic's subject word as written (for subject "foam rolling": "Does \
foam rolling ..."), and asks about the topic, not a different claim a few titles make.
- Published studies could help answer it.
- Write only what the titles support. If the titles are about unrelated things, \
write about the most common one.
- Plain words: no filler such as "really", "actually" or "truly". Vary the opening \
to fit the claim (Does, Can, Is, Are, Will, Should).
Examples of the shape: "Does foam rolling speed up recovery?" "Can a standing desk \
ease back pain?" "Is collagen powder worth taking for joints?"
Answer with one item per topic, using its id."""


class TopicQuestion(BaseModel):
    id: int
    question: str


class QuestionsOutput(BaseModel):
    items: list[TopicQuestion] = Field(min_length=1)


QuestionCall = StructuredCall[QuestionsOutput]


def build_question_call(settings: Settings) -> QuestionCall | None:
    return local_call(settings, "topic questions", QuestionsOutput, max_tokens=MAX_TOKENS)


def _words(text: str) -> list[str]:
    return [singular(word) for word in normalize_query(text).split()]


def same_question(left: str, right: str) -> bool:
    """Two topics asking one thing, by their words without the wording around them.
    "Do smart rings accurately detect sleep apnea?" and "Can smart rings detect
    sleep apnea?" are one article; "... help sleep?" about creatine and about
    magnesium stay two, at the bar the trend search uses for near-duplicate headlines."""
    return jaccard(_content_words(left), _content_words(right)) >= NEAR_DUPLICATE_JACCARD


def _content_words(question: str) -> frozenset[str]:
    return frozenset(_words(question)) - _WORDING


def _mentions(words: list[str], phrase: str) -> bool:
    """A word of ``phrase`` is among ``words``, up to a suffix ("track"/"tracking")."""
    return any(same_stem(wanted, word) for wanted in _words(phrase) for word in words)


def question_problems(question: str, subject: str, outcome: str = "") -> list[str]:
    """Why ``question`` cannot stand for the topic; empty when it can. Pure. Each
    reason is worded to be read back to the model on the retry."""
    words = _words(question)
    problems = []
    if not question.strip().endswith("?") or (
        not question.split() or question.split()[0].lower() not in _YES_NO_OPENERS
    ):
        problems.append('it is not a yes/no question ending in "?"')
    if not 3 <= len(words) <= MAX_WORDS:
        problems.append(f"it is not 3 to {MAX_WORDS} words long")
    if not _mentions(words, subject):
        problems.append(f'it does not name the subject "{subject}"')
    if outcome.strip() and not _mentions(words, outcome):
        problems.append(f'it does not name the outcome "{outcome}"')
    return problems


def usable_question(question: str, subject: str, outcome: str = "") -> bool:
    """A short yes/no question naming this topic's subject and outcome. Pure."""
    return not question_problems(question, subject, outcome)


def _heading(index: int, topic: SocialTopic) -> str:
    # Subject only: with the outcome beside it too, Bonsai filled a template ("Does
    # juice really improve health?" where it had written "...gut health?"). The
    # outcome is still checked, and a refusal's retry note names it.
    return f"[{index}] {topic.label} (subject: {topic.subject})"


def _accept(output: QuestionsOutput, wanted: dict[int, SocialTopic]) -> dict[int, str]:
    """Set the usable questions; return why each other topic got none, by id."""
    refused = {index: "no question was written for it" for index in wanted}
    for item in output.items:
        topic = wanted.get(item.id)
        if topic is None or topic.question is not None:
            continue
        problems = question_problems(item.question, topic.subject, topic.outcome)
        if problems:
            refused[item.id] = f'"{item.question.strip()}" was not used: ' + "; ".join(problems)
            logger.info("topic question refused for %s: %s", topic.label, refused[item.id])
        else:
            topic.question = item.question.strip()
            refused.pop(item.id)
    return refused


async def write_questions(
    session: AsyncSession, call: QuestionCall | None, topics: list[SocialTopic]
) -> SourceLog:
    """Set ``question`` on the topics missing one. The caller commits."""
    if call is None:
        return SourceLog(CollectionStatus.NOT_CONFIGURED, "no local model (LLM_PROVIDER)")
    wanted = {index: t for index, t in enumerate(topics, start=1) if t.question is None}
    log = SourceLog(CollectionStatus.EMPTY, "not asked: every topic has a question")
    if not wanted:
        return log
    blocks: dict[int, str] = {}
    for index, topic in wanted.items():
        titles = (
            await session.execute(
                select(SocialPost.title)
                .join(SocialPostTopic, SocialPostTopic.post_id == SocialPost.id)
                .where(SocialPostTopic.topic_id == topic.id)
                .order_by(SocialPost.published_at.desc())
                .limit(TITLES_PER_TOPIC)
            )
        ).scalars()
        listed = "\n".join(f"- {title[:110]}" for title in titles)
        blocks[index] = f"{_heading(index, topic)}\n{listed}"
    prompt = "\n\n".join(blocks.values())
    for attempt in ("topic questions", "topic questions retry"):
        try:
            output = await call(QUESTION_SYSTEM_PROMPT, prompt)
        except Exception as exc:  # the label still works; a model outage costs only this
            logger.warning("%s failed: %s", attempt, exc)
            log.failed(CollectionError(CollectionStatus.ERROR, str(exc)[:300]), attempt)
            return log
        refused = _accept(output, wanted)
        log.ok(len(wanted) - len(refused))
        if not refused:
            return log
        # Once more for the refused only, each told why; the label stands in after that.
        wanted = {index: wanted[index] for index in refused}
        prompt = "\n\n".join(f"{blocks[index]}\n{refused[index]}" for index in refused)
    return log
