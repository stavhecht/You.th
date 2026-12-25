"""The topic review (``research/review.py``) on a labelled set of real topics.

    python -m evaluation.review_check

``review_cases.jsonl`` holds the live topics of real trend runs after triage,
one line each, in the order the run had them, labelled by whether each is one
article (``keep``) or not (``too_broad``, ``two_topics``, ``same_as``; the
review itself has no two-topics verdict, ``research/CLAUDE.md`` step 5). The
last run holds only the two vague topics the review was built to refuse. Each
run's topics go to the model as one list, as in a run. It makes **real model
calls** on whichever server ``LLM_PROVIDER`` names, and reports three readings:
the word lists alone (``cluster.too_broad`` and the shopping words), the review
alone, and the two in production order (the review sees what the lists kept).
Run it after any change to ``REVIEW_SYSTEM_PROMPT`` or ``cluster.EMPTY_WORDS``.
Not part of ``evaluation.run``: topics are not on the article pipeline's path.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from itertools import groupby
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.research.contracts import CandidateTopic, Category
from app.research.factory import build_triage_client
from app.research.normalize import is_not_a_topic, query_key
from app.research.review import apply_review, ask_review
from app.research.seeds import seeds_for
from app.research.trends.cluster import too_broad

HERE = Path(__file__).parent
DATASET = HERE / "review_cases.jsonl"  # not datasets/: those are article cases


def score(cases: list[dict[str, Any]], kept: list[bool]) -> dict[str, int]:
    """Right, good-refused and vague-accepted counts. Pure."""
    rows = [(c["label"] == "keep", k) for c, k in zip(cases, kept, strict=True)]
    return {
        "cases": len(rows),
        "right": sum(label == k for label, k in rows),
        "good_refused": sum(label and not k for label, k in rows),
        "vague_accepted": sum(not label and k for label, k in rows),
    }


def _topic(case: dict[str, Any]) -> CandidateTopic:
    return CandidateTopic(
        topic_id=str(uuid.uuid4()),
        canonical_topic=case["topic"],
        category=Category(case["category"]),
        subject=case["subject"],
        outcome=case["outcome"],
        queries=[case["topic"]],
    )


def lists_keep(case: dict[str, Any], seed_keys: frozenset[str]) -> bool:
    topic = _topic(case)
    shopping = is_not_a_topic(topic.canonical_topic) or is_not_a_topic(topic.subject)
    return not shopping and not too_broad(topic, seed_keys)


async def main() -> int:
    model = build_triage_client(get_settings())
    if model is None:
        print("no local model configured (LLM_PROVIDER): the review cannot run")
        return 1
    cases = [json.loads(line) for line in DATASET.read_text().splitlines() if line.strip()]
    seed_keys = frozenset(query_key(seed) for seed, _ in seeds_for(list(Category)))
    by_lists = [lists_keep(c, seed_keys) for c in cases]
    alone: list[bool] = []
    both: list[bool] = []
    seconds: list[float] = []
    for run, group in groupby(zip(cases, by_lists, strict=True), key=lambda p: p[0]["run"]):
        pairs = list(group)
        for shown, out in ((pairs, alone), ([p for p in pairs if p[1]], None)):
            topics = [_topic(case) for case, _ in shown]
            began = time.monotonic()
            apply_review(topics, await ask_review(model, topics))
            seconds.append(round(time.monotonic() - began, 1))
            if out is not None:
                out.extend(t.live for t in topics)
            else:
                verdict = iter(t.live for t in topics)
                both.extend(next(verdict) if listed else False for _, listed in pairs)
            for (case, _), topic in zip(shown, topics, strict=True):
                if topic.live != (case["label"] == "keep"):
                    which = "alone" if out is not None else "after lists"
                    print(
                        f"MISS [{run}, {which}] {case['topic']} "
                        f"(label {case['label']}): {topic.discard_reason or 'kept'}"
                    )
    print(json.dumps(
        {
            "word_lists": score(cases, by_lists),
            "review_alone": score(cases, alone),
            "lists_then_review": score(cases, both),
            "seconds_per_call": seconds,
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
