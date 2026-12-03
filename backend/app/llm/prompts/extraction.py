"""Prompt template for LLM call 1 — claim and ingredient extraction.

Cheap, low-risk, no retrieval involved. The one failure mode worth guarding is
the model inventing claims the input never made — an invented claim propagates
into retrieval and then into an article about something the product never
actually promised. Hence the repeated "only what is stated or directly implied"
framing and the explicit instruction to return fewer claims rather than pad.

The system prompt is stable across every call and is the cache-control
boundary; the per-topic block is volatile and goes after it.
"""

from __future__ import annotations

import re

from app.domain.contracts import ExtractionInput

EXTRACTION_SYSTEM_PROMPT = """\
You extract structured claim data from wellness product and trend descriptions. \
Your output feeds a scientific literature search, so precision matters more than \
completeness.

Rules:

1. Extract only claims that are stated or directly implied by the input. Do not \
infer additional benefits the text does not mention, and do not add claims from \
your own knowledge of the ingredient. If the input mentions one benefit, return \
one claim.

2. Write each claim as a short, searchable statement of effect — the thing a \
study would test. "reduces stress" and "improves sleep quality", not "is great \
for wellness" or "supports overall vitality". Strip marketing language.

3. Split compound claims. "reduces stress and improves sleep" is two claims.

4. List ingredients as specifically as the input allows, with the botanical or \
chemical name in parentheses where you are confident of it — \
"ashwagandha (Withania somnifera)". For a trend rather than a product (e.g. \
"cold plunges"), the ingredient list may be empty.

5. Set `product` to the specific product or trend name. Keep a branded form \
if the input gives one, since that is what the reader will recognise. Use the \
short name a research paper would use, without when, how often or how it is \
done, unless that is what the input asks about: "taking cold showers every \
morning" has product "cold showers", "drinking hot ginger tea at night" has \
product "ginger tea", and "cutting back on sugar" has product "sugar reduction", \
but "What is the best time of day to take a nap?" has product "time of day to \
take a nap". Keep every brand or example the input names: "fitness bands like \
the Fitbit" stays as written. If the input asks about two things, write both \
names in full, joined by "or", never "and": "hot or cold compresses" has product \
"hot compresses or cold compresses". Name every thing it asks about.

6. Return fewer claims rather than padding. Each claim triggers a separate \
literature search, so a vague or duplicated claim costs accuracy downstream.

7. The input may be a question. Then `product` is the substance, food, \
supplement or practice the question asks about, as a short name, never the \
question itself: "Does a walk after lunch lower blood sugar?" has product \
"walking" and claim "lowers blood sugar when done after a meal". If the \
question names no substance or practice ("Is it bad for you?"), set `product` \
to "unspecified" and do not guess one.
8. The input may be a headline linking two things: "X linked to Y", "Y risk \
from X", "X and Y". Then `product` is the thing people do, take or are exposed \
to, and the claim names its effect on the other: "Screen time linked to poor \
sleep" has product "screen time" and claim "worsens sleep"; "Heart risk from \
energy drinks" has product "energy drinks" and claim "increases heart risk". \
Never put both things in `product`.

9. If the input says who the question is about, or what something is compared \
with, keep that in the claim, because it changes the answer: "Does vitamin E help \
teenagers' skin?" has claim "improves skin in teenagers", "Is walking as good as \
running for heart health?" has claim "improves heart health as much as running", \
and "Does zinc help women, and does it help colds?" has claims "benefits women" \
and "reduces colds". Add no group or comparison the input does not name.

Return only the structured object. No commentary."""


#: A broad safety question. Matched on the question, never added to the system
#: prompt, so every other question's prompt (and eval recording) is unchanged.
#: "lower the risk of heart disease" is a benefit question and must not match.
_SAFETY_QUESTION = re.compile(
    r"\bside[- ]effects?\b|\badverse (?:effects?|events?|reactions?)\b|\brisky\b"
    r"|\brisks of\b|\bdangers? of\b|\bsafety of\b|\b(?:is|are)\b[^?.]{0,60}\bsafe\b",
    re.IGNORECASE,
)
#: Effects named once, by kind: side_effects 2026-10-26 spent all four claim slots
#: on magnesium's gut (distress, diarrhea, nausea, vomiting; loose stools and cramps
#: were cut). Done here because no measure in code tells a duplicate from a neighbour:
#: mxbai scores diarrhea/loose stools 0.79, and kidney/liver injury 0.79 too.
SAFETY_NOTE = (
    "This question asks about safety or side effects. Make each kind of effect its own "
    "claim, and name it once: symptoms of one kind are one claim (\"causes digestive "
    "upset\", not separate claims for nausea, diarrhea and cramps). List first the effects "
    "with the most research behind them, whether that research found harm or found none, "
    "and include any serious harm studied, such as to the liver, kidneys, heart or blood, "
    "or an interaction with medicines, even if it is rare."
)


def safety_note(topic: str) -> str | None:
    """The side-effect instruction for a safety question, else None."""
    return SAFETY_NOTE if _SAFETY_QUESTION.search(topic) else None


def missing_terms_note(terms: list[str]) -> str | None:
    """The second-ask instruction when a first answer dropped part of the question.

    Sent only then (``pipeline/steps/extract.py``), so no other question's prompt changes.
    It names the dropped words rather than restating rule 9 at large: a general
    "comparison note" on every comparison question was tried and reverted on 2026-11-10
    (more claims, more searches, more off-topic papers; evaluation/CLAUDE.md).
    """
    if not terms:
        return None
    quoted = ", ".join(f'"{term}"' for term in terms)
    return (
        f"A previous answer to this left out part of the question: {quoted}. That part "
        "changes the answer, so keep it in the claim it belongs to, worded as the input "
        "words it: who the question is about, or what it is compared with (\"improves "
        "VO2max more than high-intensity intervals\", \"improves health in people without "
        "diabetes\"). Do not add a claim for it on its own, and change nothing else."
    )


def build_extraction_user_prompt(payload: ExtractionInput) -> str:
    """Render the volatile, per-topic half of the extraction prompt."""
    parts = [f"Product or trend: {payload.topic}"]
    if note := safety_note(payload.topic):
        parts.append(note)
    if note := missing_terms_note(payload.missing_terms):
        parts.append(note)
    if payload.blurb:
        parts.append(
            "Marketing description:\n"
            f"{payload.blurb}\n\n"
            "Extract only what this description claims. Do not supplement it."
        )
    else:
        parts.append(
            "No marketing description was provided. Extract the claims implied "
            "by the topic itself, and no others."
        )
    return "\n\n".join(parts)
