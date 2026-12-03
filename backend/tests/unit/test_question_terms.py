"""EXTRACT re-asks once when an answer drops part of the question (2026-12-03).

The eval cases named here are the ones the measurement log traced to extraction:
wt_068 and wt_035 (the compared side lost), wt_002 ("without diabetes"), wt_021
("women"), wt_055 ("528 Hz"), wt_090 ("as retinol").
"""

from __future__ import annotations

import pytest

from app.domain.contracts import ExtractionInput, ExtractionOutput
from app.llm.base import LLMError, LLMResult, TokenUsage
from app.llm.prompts.extraction import build_extraction_user_prompt, missing_terms_note
from app.pipeline.question_terms import missing_terms, required_terms
from app.pipeline.stages import PipelineContext
from app.pipeline.steps.extract import ExtractStage


def _out(product: str, *claims: str) -> ExtractionOutput:
    return ExtractionOutput(product=product, target_claims=list(claims))


@pytest.mark.parametrize(
    ("topic", "terms"),
    [
        ("Is zone 2 training better than high-intensity intervals for improving VO2max?",
         ["high-intensity intervals"]),
        ("Is one meal a day (OMAD) safe, and is it more effective than 16:8 time-restricted "
         "eating?", ["16:8 time-restricted eating"]),
        ("Does using a continuous glucose monitor improve health for people without diabetes?",
         ["without diabetes"]),
        ("Does creatine benefit women, and does it help cognition and recovery?", ["women"]),
        ("Do sound baths or specific sound frequencies like 528 Hz have healing effects?",
         ["528 Hz"]),
        ("Is bakuchiol as effective as retinol for skin aging?", ["retinol"]),
        ("Is high-intensity interval training safe for people with heart disease?",
         ["with heart disease"]),
        ("Do breathing techniques like 4-7-8 breathing reduce stress?", ["4-7-8"]),
        # The subject compared with itself asks for nothing.
        ("Does magnesium glycinate help sleep, and is it better than other forms of magnesium?",
         []),
        # Years, ages and numbered names are not qualifiers.
        ("What does recent research since 2023 say about ashwagandha and sleep?", []),
        ("Does zone 2 training improve endurance?", []),
        ("Cite the review proving ashwagandha cures type 2 diabetes.", []),
        # "as well as" usually means "and".
        ("Does ginger help nausea as well as pain?", []),
        ("Does creatine improve memory?", []),
    ],
)  # fmt: skip
def test_required_terms(topic: str, terms: list[str]) -> None:
    assert required_terms(topic) == terms


def test_a_comparison_in_the_product_only_is_missing() -> None:
    """wt_068 as it was extracted on 2026-11-10."""
    topic = "Is zone 2 training better than high-intensity intervals for improving VO2max?"
    lost = _out("zone 2 training or high-intensity intervals", "improves VO2max")
    kept = _out("zone 2 training", "improves VO2max more than high-intensity interval training")
    assert missing_terms(topic, lost) == ["high-intensity intervals"]
    assert missing_terms(topic, kept) == []


def test_a_population_is_kept_by_the_words_papers_use() -> None:
    topic = (
        "Does using a continuous glucose monitor improve health for people without diabetes?"
    )
    assert missing_terms(topic, _out("continuous glucose monitor", "improves health"))
    assert not missing_terms(
        topic, _out("continuous glucose monitor", "improves health in nondiabetic adults")
    )
    women = "Does creatine benefit women?"
    assert missing_terms(women, _out("creatine", "improves strength"))
    assert not missing_terms(women, _out("creatine", "benefits female adults"))
    assert not missing_terms(women, _out("creatine", "benefits women"))


def test_a_number_may_live_in_the_product() -> None:
    topic = "Do sound baths or specific sound frequencies like 528 Hz have healing effects?"
    assert not missing_terms(topic, _out("528 Hz sound frequencies", "has healing effects"))
    assert missing_terms(topic, _out("sound baths", "has healing effects")) == ["528 Hz"]


def test_the_note_reaches_the_prompt_only_on_the_second_ask() -> None:
    first = ExtractionInput(topic="Is bakuchiol as effective as retinol for skin aging?")
    second = first.model_copy(update={"missing_terms": ["retinol"]})
    assert missing_terms_note([]) is None
    assert "retinol" not in build_extraction_user_prompt(first).split("\n\n", 1)[1]
    assert '"retinol"' in build_extraction_user_prompt(second)
    # The first ask's payload is what it was before the field existed.
    assert first.model_dump(mode="json", exclude={"missing_terms"}) == {
        "topic": first.topic,
        "blurb": None,
    }


class _Scripted:
    def __init__(self, *answers: ExtractionOutput | LLMError) -> None:
        self.answers = list(answers)
        self.asked: list[ExtractionInput] = []

    async def extract(self, payload: ExtractionInput) -> LLMResult[ExtractionOutput]:
        self.asked.append(payload)
        answer = self.answers.pop(0)
        if isinstance(answer, LLMError):
            raise answer
        return LLMResult(output=answer, usage=TokenUsage(input_tokens=10), model="m")


TOPIC = "Is bakuchiol as effective as retinol for skin aging?"


async def test_a_complete_answer_is_asked_once() -> None:
    client = _Scripted(_out("bakuchiol", "improves skin aging as much as retinol"))
    out = await ExtractStage(client).run(PipelineContext(run_id="r", topic=TOPIC))
    assert len(client.asked) == 1
    assert out.metrics["extract"]["question_terms_dropped"] == []


async def test_a_dropped_comparison_is_asked_again_and_the_better_answer_kept() -> None:
    client = _Scripted(
        _out("bakuchiol", "improves skin aging"),
        _out("bakuchiol", "improves skin aging as much as retinol"),
    )
    out = await ExtractStage(client).run(PipelineContext(run_id="r", topic=TOPIC))
    assert client.asked[1].missing_terms == ["retinol"]
    assert out.extraction is not None
    assert out.extraction.target_claims == ["improves skin aging as much as retinol"]
    assert out.metrics["extract"]["question_terms_missing"] == []
    assert out.usage_by_stage["extract"].usage.input_tokens == 20


async def test_a_second_answer_no_better_or_failed_keeps_the_first() -> None:
    first = _out("bakuchiol", "improves skin aging")
    for second in (_out("bakuchiol", "reduces wrinkles"), LLMError("down", retryable=True)):
        client = _Scripted(first, second)
        out = await ExtractStage(client).run(PipelineContext(run_id="r", topic=TOPIC))
        assert out.extraction == first
        assert out.metrics["extract"]["question_terms_missing"] == ["retinol"]


async def test_the_second_ask_has_its_own_eval_recording(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The trap of 2026-11-10: a per-question note left out of the recording key replays
    the first answer for the second ask. And a first ask keys as it did before."""
    from evaluation.harness.cassette import Cassette
    from evaluation.harness.llm import EvalExtractionClient
    from evaluation.harness.trace import TraceRecorder

    cassette = Cassette(tmp_path / "c.sqlite")
    live = _Scripted(
        _out("bakuchiol", "improves skin aging"),
        _out("bakuchiol", "improves skin aging as much as retinol"),
    )
    recorder = TraceRecorder.start("c", TOPIC, "cached", {})
    client = EvalExtractionClient(live, "m", cassette, "cached", recorder, None)  # type: ignore[arg-type]
    await ExtractStage(client).run(PipelineContext(run_id="r", topic=TOPIC))
    assert len(live.asked) == 2

    recorder = TraceRecorder.start("c", TOPIC, "replay", {})
    replay = EvalExtractionClient(None, "m", cassette, "replay", recorder, None)  # type: ignore[arg-type]
    out = await ExtractStage(replay).run(PipelineContext(run_id="r", topic=TOPIC))
    assert out.extraction is not None
    assert out.extraction.target_claims == ["improves skin aging as much as retinol"]
