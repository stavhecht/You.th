"""The question a proposed topic's article would answer, written from its posts.

"Smart ring for sleep" names two things and asks nothing. The posts behind it
already ask: "Is the Oura Ring 5 worth it?", "This smart ring caught my sleep
apnea". It also searches better: on 2026-11-05 extraction kept that label whole
as the product, a quoted phrase PubMed will not match, and gave "smart rings"
for the question.

One call per weekly run writes questions for the proposed topics that have none,
and one more checks what they mean. A topic without a usable question is asked
again the next week. A failure costs the question, never the run: the desk and a
promotion fall back to the label.

**The meaning check** (2026-12-16) asks the model, for each question, which of its
words name the topic's subject and outcome (copied, so code can confirm them) and
whether it asks the same claim. It replaced a word match, which refused "Does music
help you fall asleep?" for "Music for sleep" and "Does strength training really
build muscle and strength?" for "Workout for strength". Measured on 32 labelled
questions (`evaluation/question_cases.jsonl`: 20 good and 5 bad real ones, 7 bad
written): the word match 28/32 (4 good refused, 0 bad passed); embedding similarity
29/32 at the best cut-off chosen after the fact (3 bad passed: the two groups
overlap, 0.68-0.87 against 0.53-0.74); the meaning check 29/32 (3 good refused, 0
bad passed), and 31/32 once a topic with no outcome needs only its subject. Bonsai,
~90 s for 20 questions. The word match stays as the fallback when it cannot run.
A refused question used to be asked again with the reason; that retry rescued 1
of 7 and is gone.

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
#: 20 answers of four short fields; one call checks every question a run wrote.
MATCH_MAX_TOKENS = 3_000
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


def format_problems(question: str) -> list[str]:
    """Why ``question`` is not a short yes/no question; empty when it is. Pure."""
    problems = []
    if not question.strip().endswith("?") or (
        not question.split() or question.split()[0].lower() not in _YES_NO_OPENERS
    ):
        problems.append('it is not a yes/no question ending in "?"')
    if not 3 <= len(_words(question)) <= MAX_WORDS:
        problems.append(f"it is not 3 to {MAX_WORDS} words long")
    return problems


def question_problems(question: str, subject: str, outcome: str = "") -> list[str]:
    """The word check: format, plus the subject's and outcome's words by stem. Pure.

    Only the fallback now, for when the meaning check cannot run: it refused 4 of
    20 good questions ("fall asleep" is not "sleep") and let none of 12 bad through.
    """
    words = _words(question)
    problems = format_problems(question)
    if not _mentions(words, subject):
        problems.append(f'it does not name the subject "{subject}"')
    if outcome.strip() and not _mentions(words, outcome):
        problems.append(f'it does not name the outcome "{outcome}"')
    return problems


def usable_question(question: str, subject: str, outcome: str = "") -> bool:
    """The word check's verdict. Pure."""
    return not question_problems(question, subject, outcome)


MATCH_SYSTEM_PROMPT = """\
You check whether a question asks what a topic says.
A topic names a subject and usually what it is said to do (its outcome). For each item:
- subject_words: the words of the question that name the topic's subject, copied \
exactly, or "none". A plain synonym counts ("jogging" for "running").
- outcome_words: the words of the question that name the topic's outcome, copied \
exactly, or "none". A plain synonym or another form counts ("blood sugar" for \
"glucose", "relaxed" for "relaxation"). If the topic names no outcome, write "none".
- same_claim: true only if the question asks whether the subject has the topic's \
outcome. A question about a different effect is false, even if it names the subject.
Answer with one item per id."""


class MatchItem(BaseModel):
    id: int
    subject_words: str
    outcome_words: str
    same_claim: bool


class MatchOutput(BaseModel):
    items: list[MatchItem] = Field(min_length=1)


MatchCall = StructuredCall[MatchOutput]


def build_match_call(settings: Settings) -> MatchCall | None:
    return local_call(settings, "question match", MatchOutput, max_tokens=MATCH_MAX_TOKENS)


def match_prompt(pairs: list[tuple[str, str]]) -> str:
    """One line per (topic label, question), numbered from 1."""
    lines = (f"[{i}] Topic: {label} | Question: {q}" for i, (label, q) in enumerate(pairs, 1))
    return "\n".join(lines)


def _copied(words: str, question: str) -> bool:
    quoted = words.strip().lower()
    return quoted not in ("", "none") and quoted in question.lower()


def meaning_problems(item: MatchItem | None, question: str, has_outcome: bool) -> list[str]:
    """The meaning check's verdict on one question; empty when it stands. Pure.

    The model's words must be copied from the question, so a verdict always shows
    what it read. A topic with no outcome needs only its subject: asked anyway, the
    model compared the question's effect with nothing and said no ("Juice" ->
    "Does juice help with gut health?").
    """
    if item is None:
        return ["the meaning check gave no answer for it"]
    if not _copied(item.subject_words, question):
        return [f'it does not name the subject (read "{item.subject_words}")']
    if has_outcome and not (item.same_claim and _copied(item.outcome_words, question)):
        return [f'it asks about "{item.outcome_words}", not the topic\'s outcome']
    return []


def _heading(index: int, topic: SocialTopic) -> str:
    # Subject only: with the outcome beside it too, Bonsai filled a template ("Does
    # juice really improve health?" where it had written "...gut health?").
    return f"[{index}] {topic.label} (subject: {topic.subject})"


async def _check_meaning(
    call: MatchCall | None, pairs: dict[int, tuple[SocialTopic, str]], log: SourceLog
) -> dict[int, list[str]]:
    """Why each proposed question cannot stand, by id: empty lists stand."""
    if not pairs:
        return {}
    if call is not None:
        ids = list(pairs)
        prompt = match_prompt([(pairs[i][0].label, pairs[i][1]) for i in ids])
        try:
            output = await call(MATCH_SYSTEM_PROMPT, prompt)
        except Exception as exc:
            logger.warning("question match failed, using the word check: %s", exc)
            error = CollectionError(CollectionStatus.ERROR, str(exc)[:300])
            log.failed(error, "question match")
        else:
            log.ok(0)  # a call made; the questions it let through are counted once, below
            answers: dict[int, MatchItem] = {}
            for item in output.items:
                answers.setdefault(item.id, item)
            verdicts = {}
            for position, index in enumerate(ids, 1):
                topic, question = pairs[index]
                has_outcome = bool(topic.outcome.strip())
                verdicts[index] = meaning_problems(answers.get(position), question, has_outcome)
            return verdicts
    # No local model for it, or it failed: the word check refuses more good questions
    # but let no measured bad one through.
    return {
        index: question_problems(question, topic.subject, topic.outcome)
        for index, (topic, question) in pairs.items()
    }


def _refused(topic: SocialTopic, question: str, problems: list[str]) -> None:
    logger.info("topic question refused for %s: %r: %s", topic.label, question, problems)


async def write_questions(
    session: AsyncSession,
    call: QuestionCall | None,
    topics: list[SocialTopic],
    match_call: MatchCall | None = None,
) -> SourceLog:
    """Set ``question`` on the topics missing one. The caller commits."""
    if call is None:
        return SourceLog(CollectionStatus.NOT_CONFIGURED, "no local model (LLM_PROVIDER)")
    wanted = {index: t for index, t in enumerate(topics, start=1) if t.question is None}
    log = SourceLog(CollectionStatus.EMPTY, "not asked: every topic has a question")
    if not wanted:
        return log
    blocks = []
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
        blocks.append(f"{_heading(index, topic)}\n{listed}")
    try:
        output = await call(QUESTION_SYSTEM_PROMPT, "\n\n".join(blocks))
    except Exception as exc:  # the label still works; a model outage costs only this
        logger.warning("topic questions failed: %s", exc)
        log.failed(CollectionError(CollectionStatus.ERROR, str(exc)[:300]), "topic questions")
        return log
    proposed: dict[int, tuple[SocialTopic, str]] = {}
    for item in output.items:
        asked = wanted.get(item.id)
        if asked is None or item.id in proposed:
            continue
        question = item.question.strip()
        problems = format_problems(question)
        if problems:
            _refused(asked, question, problems)
        else:
            proposed[item.id] = (asked, question)
    verdicts = await _check_meaning(match_call, proposed, log)
    written = 0
    for index, (topic, question) in proposed.items():
        if verdicts[index]:
            _refused(topic, question, verdicts[index])
        else:
            topic.question = question
            written += 1
    log.ok(written)
    return log
