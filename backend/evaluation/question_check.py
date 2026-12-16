"""The topic-question meaning check (``social/questions.py``) on a labelled set.

    python -m evaluation.question_check

32 (topic, question) pairs in ``question_cases.jsonl``, labelled by whether the
question asks what the topic says. ``source`` says where each came from: ``real``
questions are ones Bonsai wrote for real topics on 2026-12-16 (20 good, 5 bad);
``written`` are 7 bad ones the implementer wrote so the set has enough. It makes
**real model calls** on whichever server ``LLM_PROVIDER`` names, in batches of 20
as a weekly run does (~90 s each on Bonsai), and reports beside the word check
the meaning check replaced. Run it after any change to ``MATCH_SYSTEM_PROMPT``.
Not part of ``evaluation.run``: questions are not on the article pipeline's path.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.social.questions import (
    MATCH_SYSTEM_PROMPT,
    MatchItem,
    build_match_call,
    match_prompt,
    meaning_problems,
    usable_question,
)

HERE = Path(__file__).parent
DATASET = HERE / "question_cases.jsonl"  # not datasets/: those are article cases
BATCH = 20  # the most questions a weekly run writes (twice social_max_candidates)


def score(cases: list[dict[str, Any]], verdicts: list[bool]) -> dict[str, dict[str, int]]:
    """Right, good-refused and bad-accepted counts per source and overall. Pure."""
    out: dict[str, dict[str, int]] = {}
    for source in ("real", "written", "all"):
        rows = [
            (c["same_claim"], v)
            for c, v in zip(cases, verdicts, strict=True)
            if source in ("all", c["source"])
        ]
        out[source] = {
            "cases": len(rows),
            "right": sum(label == v for label, v in rows),
            "good_refused": sum(label and not v for label, v in rows),
            "bad_accepted": sum(not label and v for label, v in rows),
        }
    return out


async def main() -> int:
    call = build_match_call(get_settings())
    if call is None:
        print("no local model configured (LLM_PROVIDER): the meaning check cannot run")
        return 1
    cases = [json.loads(line) for line in DATASET.read_text().splitlines() if line.strip()]
    answers: list[MatchItem | None] = []
    seconds = []
    for start in range(0, len(cases), BATCH):
        batch = cases[start : start + BATCH]
        began = time.monotonic()
        output = await call(
            MATCH_SYSTEM_PROMPT, match_prompt([(c["topic"], c["question"]) for c in batch])
        )
        seconds.append(round(time.monotonic() - began, 1))
        by_id: dict[int, MatchItem] = {}
        for item in output.items:
            by_id.setdefault(item.id, item)
        answers.extend(by_id.get(i) for i in range(1, len(batch) + 1))

    verdicts = []
    for case, item in zip(cases, answers, strict=True):
        ok = not meaning_problems(item, case["question"], bool(case["outcome"]))
        verdicts.append(ok)
        if ok != case["same_claim"]:
            read = f"{item.subject_words!r} / {item.outcome_words!r}" if item else "no answer"
            print(f"MISS {case['id']} {case['topic']} | {case['question']} -> {ok} ({read})")
    words = [usable_question(c["question"], c["subject"], c["outcome"]) for c in cases]
    print(json.dumps(
        {
            "meaning_check": score(cases, verdicts),
            "word_check": score(cases, words),
            "seconds_per_batch": seconds,
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
