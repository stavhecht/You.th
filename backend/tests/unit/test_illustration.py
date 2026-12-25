"""Generated imagery: the prompt's content rules, and never failing a run.

Two things are pinned here, and they are the two that would be expensive to
discover in production.

**A decoration must not be able to fail a run.** Every way an image can go
wrong — no key, a 503, a render too big for the store, a bug in our own encoder
— has to come back as a context with ``illustration is None`` and a recorded
cause, never as a raised ``StageError``. The article is complete and citable
without a picture; trading it for one is the wrong side of that bargain.

**A model proposes the scene, code decides whether it may be drawn.** What is
tested is what ``refusal`` refuses, that the headline and the verdict are never handed to the
model, and that a refused scene is never rendered.

No database is needed. The image client is a bare duck-typed fake, the idiom
``test_no_evidence.py`` uses for the same job.
"""

from __future__ import annotations

import asyncio
import io

import pytest

from app.domain.contracts import (
    ArticleBody,
    ExtractionOutput,
    Illustration,
    SynthesisOutput,
)
from app.domain.enums import ImageFrame, Verdict
from app.imagery.base import MAX_RETRIES, ImageError, ImageRequest, RenderedImage
from app.imagery.encode import fit_upload
from app.imagery.prompt import (
    ANGLES,
    BLANK_PACKAGING,
    EXCLUSIONS,
    LIGHTS,
    CoverScene,
    compose,
    own_prompt,
    refusal,
    write_cover_prompt,
)
from app.llm.base import LLMError, LLMResult, TokenUsage
from app.pipeline.stages import PipelineContext, StageError, StageName
from app.pipeline.steps.illustrate import IllustrateStage, IllustrationConfig
from app.services.illustration import (
    fresh_seed,
    generate_illustration,
    illustration_from_upload,
    seed_for_run,
)
from app.services.media import MEDIA_SRC_RE, UnsupportedMediaError
from tests.conftest import FakeMediaSession

LEAD = (1216, 832)
COVER = (864, 1152)
#: How many calls "it kept failing" is: the first and its retries, for both frames.
ALL_ATTEMPTS = set(range(1, 2 * (MAX_RETRIES + 1) + 1))


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.imagery.prompt.retry_delay", lambda attempt: 0)
    monkeypatch.setattr("app.services.illustration.retry_delay", lambda attempt: 0)


def _webp(width: int = 8, height: int = 8, seed: int = 0) -> bytes:
    """Real WebP bytes, so ``store_image``'s sniffer has something to read.

    The seed tints the picture so two renders differ in their bytes, and
    therefore in the path the content-addressed store gives them. Without that,
    a redraw would land on the file it was replacing and every test about
    redrawing would pass by accident.
    """
    from PIL import Image

    buffer = io.BytesIO()
    tint = (200, 190, (175 + seed) % 256)
    Image.new("RGB", (width, height), tint).save(buffer, format="WEBP")
    return buffer.getvalue()


class _FakeImageClient:
    """Answers with real bytes and records what it was asked for."""

    model_id = "huggingface/black-forest-labs/FLUX.1-schnell"

    def __init__(
        self, *, fail_on: int | set[int] | None = None, oversized: bool = False
    ) -> None:
        self.requests: list[ImageRequest] = []
        # Which requests (1-based) fail. A set, because the stage retries a
        # failed render once, so "the cover always fails" is two requests.
        self._fail_on = {fail_on} if isinstance(fail_on, int) else (fail_on or set())
        self._oversized = oversized

    async def render(self, request: ImageRequest) -> RenderedImage:
        self.requests.append(request)
        if len(self.requests) in self._fail_on:
            raise ImageError("provider returned 503")
        data = _webp(request.width // 100, request.height // 100, request.seed)
        if self._oversized:
            # Trailing bytes a WebP decoder ignores; the size gate does not.
            data += b"\x00" * 10_000
        return RenderedImage(
            data=data,
            content_type="image/webp",
            width=request.width,
            height=request.height,
            seed=request.seed,
        )


ROOT = "a gnarled dried ashwagandha root on a stone windowsill beside a clay cup"
USAGE = TokenUsage(input_tokens=400, output_tokens=40)


class _FakeWriter:
    """Answers with the scripted scenes in order, then repeats the last one."""

    def __init__(self, *answers: str | LLMError) -> None:
        self._answers = list(answers) or [ROOT]
        self.prompts: list[str] = []

    async def structured(self, *, user: str, **_: object) -> LLMResult[CoverScene]:
        self.prompts.append(user)
        answer = self._answers[min(len(self.prompts), len(self._answers)) - 1]
        if isinstance(answer, LLMError):
            raise answer
        output = CoverScene(scene=answer, colour="sage green")
        return LLMResult(output=output, usage=USAGE, model="test/light")


class _ExplodingImageClient:
    """Fails the test if it is ever called."""

    model_id = "huggingface/never"

    async def render(self, request: ImageRequest) -> RenderedImage:
        raise AssertionError("the image provider was called on a disabled pipeline")


def _config(
    *, enabled: bool = True, max_bytes: int = 8 * 1024 * 1024
):
    return IllustrationConfig(
        max_bytes=max_bytes,
        lead_size=LEAD,
        cover_size=COVER,
        enabled=enabled,
    )


def _stage(client, writer=None, **config) -> IllustrateStage:
    return IllustrateStage(
        client, writer or _FakeWriter(), _config(**config), FakeMediaSession()
    )


def _context(product: str = "Ashwagandha KSM-66") -> PipelineContext:
    return PipelineContext(
        run_id="run-1",
        topic=f"{product} for stress",
        extraction=ExtractionOutput(
            product=product, target_claims=["reduces stress"], ingredients=["ashwagandha"]
        ),
        draft=SynthesisOutput(
            headline="Ashwagandha does not lower evening cortisol",
            verdict=Verdict.WEAK,
            summary="One small trial.",
            body=ArticleBody(
                beat_1_claim="It claims to lower stress.",
                beat_2_evidence="One small trial found nothing.",
                beat_3_bottom_line="Not enough to say.",
            ),
        ),
    )


# --- the pair, and the store ------------------------------------------------


async def test_a_generated_pair_lands_in_the_context() -> None:
    client = _FakeImageClient()
    result = await _stage(client).run(_context())

    assert result.illustration is not None
    assert MEDIA_SRC_RE.match(result.illustration.lead.src)
    assert MEDIA_SRC_RE.match(result.illustration.cover.src)
    assert result.illustration.lead.model == client.model_id
    assert result.illustration.cover.model == client.model_id
    assert result.metrics["illustrate"]["generated"] == 2
    assert result.metrics["illustrate"]["cause"] is None


async def test_the_two_frames_are_drawn_at_the_two_configured_shapes(
) -> None:
    """Landscape for the prose column, portrait for the tile — from one prompt.

    It does not assert they come back looking alike: one seed at two sizes is
    two compositions. See services/illustration.py.
    """
    client = _FakeImageClient()
    await _stage(client).run(_context())

    lead, cover = client.requests
    assert (lead.width, lead.height) == LEAD
    assert (cover.width, cover.height) == COVER
    # One prompt and one seed is what makes the cover a *reframing* of the
    # lead rather than an independent second picture — the whole basis of the
    # pairing rule in services/card.py.
    assert lead.prompt == cover.prompt
    assert lead.seed == cover.seed


async def test_the_pair_is_atomic() -> None:
    """A cover with no lead is the one state derive_card cannot reason about."""
    # The lead is request 1; the cover fails on its first attempt and every retry.
    stage = _stage(_FakeImageClient(fail_on={2, 3, 4, 5}))
    result = await stage.run(_context())

    assert result.illustration is None
    assert result.metrics["illustrate"]["generated"] == 0


# --- never failing the run --------------------------------------------------


async def test_the_run_survives_a_failed_generation() -> None:
    """The central promise of this stage."""
    stage = _stage(_FakeImageClient(fail_on=ALL_ATTEMPTS))

    result = await stage.run(_context())  # must not raise

    assert result.illustration is None
    assert result.metrics["illustrate"]["cause"] == "provider_error"
    assert "503" in result.metrics["illustrate"]["detail"]


async def test_one_picture_failing_for_good_stops_the_other() -> None:
    """Its retries would be billed for a pair nobody gets."""

    class TileIsSlow(_FakeImageClient):
        async def render(self, request: ImageRequest) -> RenderedImage:
            self.requests.append(request)
            if request.width < request.height:
                await asyncio.sleep(0.02)
            raise ImageError("provider returned 503")

    client = TileIsSlow()
    await _stage(client).run(_context())
    answered = len(client.requests)
    await asyncio.sleep(0.1)
    assert len(client.requests) == answered


async def test_a_failed_render_is_retried_on_its_own() -> None:
    """A cold provider's first 503 should cost a retry, not the picture."""
    client = _FakeImageClient(fail_on=1)
    result = await _stage(client).run(_context())

    assert result.illustration is not None
    assert len(client.requests) == 3  # the failed lead, then lead and cover


async def test_a_revision_pass_keeps_the_pictures_already_drawn() -> None:
    """VALIDATE -> SYNTHESIZE comes back through ILLUSTRATE; it must not re-bill."""
    first = await _stage(_FakeImageClient()).run(_context())
    revised = first.model_copy(update={"revise_round": 1})
    again = await _stage(_ExplodingImageClient()).run(revised)

    assert again.illustration == first.illustration
    assert again.metrics["illustrate"]["cause"] == "kept_from_first_draft"


async def test_an_absent_client_records_why_rather_than_going_quiet(
) -> None:
    """"No key" and "switched off" are the same blank tile, different problems."""
    no_key = await _stage(None).run(_context())
    assert no_key.illustration is None
    assert no_key.metrics["illustrate"]["cause"] == "not_configured"

    off = await _stage(None, enabled=False).run(_context())
    assert off.metrics["illustrate"]["cause"] == "disabled"


async def test_a_render_too_large_for_the_store_is_recorded_not_raised(
) -> None:
    """store_image has no size gate; services/illustration.py is the only one."""
    stage = _stage(_FakeImageClient(oversized=True), max_bytes=512)
    result = await stage.run(_context())

    assert result.illustration is None
    assert result.metrics["illustrate"]["cause"] == "provider_error"
    assert "512" in result.metrics["illustrate"]["detail"]


async def test_a_missing_draft_is_still_a_stage_error() -> None:
    """The one exception: that means SYNTHESIZE did not run, not that an image failed."""
    ctx = PipelineContext(run_id="run-1", topic="anything")
    with pytest.raises(StageError):
        await _stage(_FakeImageClient()).run(ctx)


async def test_the_scene_call_is_in_the_token_ledger_and_the_renders_are_not() -> None:
    """A render has no tokens; pricing one on four zeros would call it free."""
    result = await _stage(_FakeImageClient()).run(_context())

    spent = result.usage_by_stage[str(StageName.ILLUSTRATE)]
    assert (spent.model, spent.usage) == ("test/light", USAGE)


# --- seeds ------------------------------------------------------------------


def test_the_seed_is_stable_across_attempts_of_one_run() -> None:
    """Our half of "a requeued draft redraws the same picture"."""
    assert seed_for_run("run-abc") == seed_for_run("run-abc")
    assert seed_for_run("run-abc") != seed_for_run("run-def")


def test_regenerating_rolls_a_new_seed() -> None:
    """Pressing regenerate means "not that one"."""
    assert len({fresh_seed() for _ in range(20)}) > 1


# --- what may be drawn -------------------------------------------------------


@pytest.mark.parametrize(
    "scene",
    [
        "a plain silver ring on a linen pillow",
        "a ring on a bedside table",
        "a wooden nightstand with ring and lamp",
        "a plastic wedding ring on a cloth",
        "a silicone engagement ring on a cloth",
        "a smart gold ring on a cloth",
        "a pearl necklace beside a cup of tea",
        "a mug with a logo beside a bowl of oats",
        "a branded tub of creatine on a gym bench",
        "a chalkboard with lettering above a market stall",
        "a chalkboard menu above a stall of fresh ginger",
        "an open magazine beside a cup of green tea",
    ],
)
def test_text_brands_and_jewellery_are_refused(scene: str) -> None:
    assert "not allowed" in (refusal(scene, []) or "")


@pytest.mark.parametrize(
    "scene",
    [
        # Text, brands and jewellery are the only banned content (the owner, 2026-12-25).
        "a doctor holding a bowl of ashwagandha root",
        "a heap of capsules beside a glass jar",
        "a woman resting beside a bowl of almonds",
        "a smartphone on a nightstand beside a lamp",
        # Words that only contain a banned one.
        "an unlabelled jar and a textured linen pillow",
        "a designer lamp beside an assigned seat",
        "a spring garden with a string of lights",
        # A ring that is no jewellery.
        "a smart ring on its charger beside a glass of water",
        "a pair of wooden gymnastic rings hanging in a bright gym",
        "a grey silicone fitness bracelet beside a towel",
        "crisp onion rings on a plate beside a lemon",
    ],
)
def test_everything_else_is_allowed(scene: str) -> None:
    assert refusal(scene, []) is None


async def test_a_package_says_the_type_of_product_or_nothing() -> None:
    """A label is optional (the owner, 2026-12-25). Told nothing, FLUX wrote ZIM OXIDE."""
    tube = "a small white tube on a bathroom counter, beside a folded towel"
    for label in ("", "SPF 50+", "logo", "hyaluronic acid serum"):
        blank = compose(CoverScene(scene=tube, colour="mint", label=label), [], 0).text
        assert BLANK_PACKAGING in blank and "only the text" not in blank
    for written in ("a jar with a handwritten label", 'a tube that says "sunscreen"'):
        assert "label" in (refusal(written, []) or "")
        assert BLANK_PACKAGING not in own_prompt(written).text
    for blank in (
        "a bottle with a blank label",
        "a bottle without labels beside a woman's towel",
        "a bottle with no visible label",
        "a bottle with an empty white label",
        "a label-free bottle",
    ):
        assert refusal(blank, []) is None
        assert BLANK_PACKAGING in own_prompt(blank).text

    drawn = compose(CoverScene(scene=tube, colour="mint", label="sunscreen"), [], 0).text
    assert 'only the text "SUNSCREEN"' in drawn and EXCLUSIONS not in drawn
    bowl = "a wide bowl of oats on a wooden table, beside a jug of milk"
    unpackaged = CoverScene(scene=bowl, colour="mint", label="oats")
    assert EXCLUSIONS in compose(unpackaged, [], 0).text


async def test_a_reviewer_says_what_a_label_reads() -> None:
    own = own_prompt('a tube of cream with a label that says "sunscreen"').text
    assert EXCLUSIONS not in own and '"sunscreen"' in own
    unlabelled = own_prompt("a green bottle beside a towel").text
    assert BLANK_PACKAGING in unlabelled

    writer = _FakeWriter()
    await _write(writer, "Ashwagandha", [own, unlabelled])
    assert "- a tube of cream" in writer.prompts[0]
    assert "- a green bottle" in writer.prompts[0]


async def test_a_smart_ring_is_drawn_as_a_gadget_and_never_as_jewellery() -> None:
    """Unnamed, FLUX draws a wedding ring; "smart ring" alone was one in 2 of 3."""
    on_charger = "a smart ring on a round charging dock, beside a glass of water"
    writer = _FakeWriter("a ring on a wooden nightstand, beside a glass of water", on_charger)
    prompt = await _write(writer, "Smart ring", [])
    assert "a smart ring" in writer.prompts[1], "told how to name it"
    assert "a matte black plastic smart ring on a round" in prompt.text
    assert "jewel" not in prompt.text.lower()

    for asked, drawn in (
        ("a smart ring", "a matte black plastic smart ring"),
        ("a matte black smart ring", "a matte black plastic smart ring"),
        ("a white smart ring", "a white plastic smart ring"),
        ("a white plastic smart ring", "a white plastic smart ring"),
        ("a silver titanium smart ring", "a light grey plastic smart ring"),
    ):
        assert f"of {drawn} on a towel" in own_prompt(f"{asked} on a towel").text


def test_a_scene_too_close_to_the_feed_is_refused() -> None:
    """The two that read as one picture in the 2026-12-25 trial, and two that did not."""
    almonds = (
        "a small bowl of whole almonds and a few orange slices on a wooden table "
        "beside a folded linen napkin"
    )
    lentils = (
        "a small ceramic bowl of dark lentils and a few whole chickpeas on a wooden "
        "table beside a folded linen napkin"
    )
    jar = (
        "a small glass jar of dried ashwagandha root pieces on a stone windowsill "
        "beside a folded linen napkin"
    )
    bowl = (
        "a small ceramic bowl of dried ashwagandha root pieces on a wooden table "
        "beside a linen cloth"
    )
    assert "too close" in (refusal(lentils, [almonds]) or "")
    assert refusal(jar, [bowl]) is None


def test_a_reviewers_short_scene_does_not_block_every_later_one() -> None:
    almonds = "a glass dish of whole almonds on a stone ledge beside a sprig of thyme"
    assert refusal(almonds, ["almonds"]) is None
    assert "too close" in (refusal(almonds, [almonds]) or "")


async def test_the_headline_and_the_verdict_never_reach_the_writer() -> None:
    """A picture must not argue a conclusion no human has approved yet."""
    writer = _FakeWriter()
    client = _FakeImageClient()
    await _stage(client, writer).run(_context())

    for text in (writer.prompts[0], client.requests[0].prompt):
        for word in ("cortisol", "weak", "does not lower", "one small trial"):
            assert word not in text.lower()


async def _write(writer: _FakeWriter, product: str, used: list[str], seed: int = 0):
    return await write_cover_prompt(
        writer, product=product, topic=f"{product} for health", used=used, seed=seed
    )


async def test_a_refused_scene_is_sent_back_with_the_reason() -> None:
    """The local model runs at temperature 0: an unchanged prompt repeats itself."""
    writer = _FakeWriter("a branded paper pouch of dried ashwagandha root pieces", ROOT)
    prompt = await _write(writer, "Ashwagandha", [])

    assert ROOT in prompt.text and ROOT in prompt.alt
    assert '"branded"' in writer.prompts[1]


async def test_a_subject_with_a_cover_is_asked_for_another_kind_of_view() -> None:
    """Told only "something different", the model redrew the same bowl of root."""
    asked = []
    used: list[str] = []
    shrub = "a flowering ashwagandha shrub between stones, in a walled garden"
    for scene in (ROOT, shrub):
        writer = _FakeWriter(scene)
        used.append((await _write(writer, "Ashwagandha", used)).text)
        asked.append(writer.prompts[0].partition("This time show ")[2])
    writer = _FakeWriter(ROOT, "a steaming mug of milk with a cinnamon stick, on a shelf")
    await _write(writer, "Ashwagandha", used)
    asked += [prompt.partition("This time show ")[2] for prompt in writer.prompts]

    assert asked[0] == "", "a first cover shows the thing itself"
    assert len(set(asked)) == 4, "each cover and each refusal moves the view on"


async def test_a_failed_call_is_retried_three_times_then_there_is_no_picture() -> None:
    writer = _FakeWriter(LLMError("connection refused", retryable=True))
    client = _FakeImageClient()
    result = await _stage(client, writer).run(_context())

    assert len(writer.prompts) == 1 + 3
    assert client.requests == [], "no scene, so nothing may be billed"
    assert result.illustration is None
    assert "connection refused" in result.metrics["illustrate"]["detail"]


async def test_articles_on_one_topic_get_different_pictures() -> None:
    """The point of all this: the writer sees the feed, and angle and light rotate."""
    scenes = [
        "a gnarled ashwagandha root lying whole on a grey slate tile near a clay cup",
        "a flowering green shrub with orange berries growing beside a garden wall",
        "a steaming mug of milky spiced drink on a park bench next to a wool scarf",
        "a market stall sack filled with pale chopped roots under a striped awning",
    ]
    used: list[str] = []
    for scene in scenes:
        writer = _FakeWriter(scene)
        used.append((await _write(writer, "Ashwagandha", used)).text)
        assert all(earlier in writer.prompts[0] for earlier in scenes[: len(used) - 1])

    for options in (ANGLES, LIGHTS):
        assert len({o for o in options for p in used if o in p}) == len(scenes)


async def test_the_exclusions_ride_in_the_prompt() -> None:
    root = await _write(_FakeWriter(), "Ashwagandha", [])
    assert EXCLUSIONS in root.text


async def test_a_nutrient_comes_with_foods_that_contain_it() -> None:
    """Unprompted, the model drew vitamin D as almonds and oranges."""
    writer = _FakeWriter()
    await _write(writer, "Vitamin D", [])
    assert "salmon" in writer.prompts[0]


@pytest.mark.parametrize(
    ("product", "listed"),
    [
        ("Vitamin D3", True),
        ("Antioxidants", True),
        ("Omega-3", True),
        ("Vitamin deficiency", False),
        ("Ironman training", False),
    ],
)
async def test_the_food_list_matches_whole_names(product: str, listed: bool) -> None:
    writer = _FakeWriter()
    await _write(writer, product, [])
    assert ("known for:" in writer.prompts[0]) is listed


async def test_a_nutrients_covers_are_counted_by_its_foods() -> None:
    """They never name it, so two of five vitamin D covers were egg yolks and sardines."""
    first = _FakeWriter("a cracked egg yolk in a white bowl, on a pale stone counter")
    used = [(await _write(first, "Vitamin D", [])).text]
    writer = _FakeWriter("a fishing boat tied to a wooden pier, beside a coil of rope")
    await _write(writer, "Vitamin D", used)
    assert "This time show" in writer.prompts[0]


async def test_a_reviewers_own_scene_is_drawn_as_written_and_joins_the_feed() -> None:
    client = _FakeImageClient()
    made = await generate_illustration(
        client,
        None,
        product="Magnesium",
        own_scene="Pumpkin seeds in a blue bowl. Seen from above.",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=10**6,
        seed=1,
    )
    assert "Pumpkin seeds in a blue bowl Seen from above" in client.requests[0].prompt
    assert EXCLUSIONS in client.requests[0].prompt

    writer = _FakeWriter()
    await _write(writer, "Ashwagandha", [made.lead.prompt])
    assert "- Pumpkin seeds in a blue bowl" in writer.prompts[0]


async def test_a_prompt_from_the_old_builder_is_not_read_as_a_scene() -> None:
    writer = _FakeWriter()
    await _write(writer, "Ashwagandha", ["Still life of iron: loose capsules. Flat-lay."])
    assert "(none yet)" in writer.prompts[0]


async def test_the_alt_text_says_the_picture_is_generated_and_decorative() -> None:
    alt = (await _write(_FakeWriter(), "Ashwagandha", [])).alt
    assert "generated" in alt and "no research finding" in alt


# --- the reviewer's own picture ----------------------------------------------


def _photo(width: int, height: int, orientation: int | None = None) -> bytes:
    from PIL import Image

    image = Image.new("RGB", (width, height), "red")
    image.paste("blue", (0, height // 2, width, height))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


async def test_an_upload_is_cropped_to_both_shapes() -> None:
    made = await illustration_from_upload(
        _photo(3000, 1000),
        alt="a jar",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=8 * 1024 * 1024,
    )
    assert (made.lead.width, made.lead.height) == LEAD
    assert (made.cover.width, made.cover.height) == COVER
    assert MEDIA_SRC_RE.match(made.lead.src) and MEDIA_SRC_RE.match(made.cover.src)
    assert (made.lead.model, made.lead.alt) == ("upload", "a jar")


def test_a_picture_too_small_to_fill_the_frames_is_refused() -> None:
    fit_upload(_photo(608, 576), [LEAD, COVER])  # exactly twice too small is the limit
    with pytest.raises(ImageError, match=r"120x90 pixels.*at least 608x576"):
        fit_upload(_photo(120, 90), [LEAD, COVER])


def test_a_see_through_background_becomes_white() -> None:
    from PIL import Image

    cutout = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    cutout.paste("red", (100, 100, 200, 200))
    buffer = io.BytesIO()
    cutout.save(buffer, format="PNG")
    [frame] = fit_upload(buffer.getvalue(), [(150, 150)])
    with Image.open(io.BytesIO(frame.data)) as shown:
        assert min(shown.getpixel((5, 5))) > 245
        assert shown.getpixel((75, 75))[0] > 200 > shown.getpixel((75, 75))[1]


def test_a_sideways_phone_photo_is_turned_upright() -> None:
    from PIL import Image

    # Orientation 6: stored rotated, shown turned 90 degrees clockwise.
    [frame] = fit_upload(_photo(400, 400, orientation=6), [(160, 160)])
    with Image.open(io.BytesIO(frame.data)) as shown:
        left, right = shown.getpixel((20, 80)), shown.getpixel((140, 80))
        assert not shown.getexif(), "the metadata, GPS included, must not survive"
    assert left[2] > left[0] and right[0] > right[2]


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"<svg onload=alert(1)>", UnsupportedMediaError),
        (b"\xff\xd8\xffnot a jpeg", ImageError),
    ],
)
async def test_an_upload_that_is_not_a_picture_is_refused(
    data: bytes, error: type[Exception]
) -> None:
    session = FakeMediaSession()
    with pytest.raises(error):
        await illustration_from_upload(
            data, alt="", lead_size=LEAD, cover_size=COVER, session=session, max_bytes=10**6
        )
    assert session.inserted == 0


# --- where the stage sits ---------------------------------------------------


def test_persist_is_still_the_last_stage() -> None:
    """A structural guard, in the spirit of ``test_publish_path.py``.

    PERSIST's write commits together with the run's completion row, which is
    what stops a killed worker leaving an article whose run still says
    ``running`` — to be requeued as stale and written a second time. Any stage
    added after it silently reopens that window.
    """
    assert list(StageName)[-1] is StageName.PERSIST


def test_illustrate_runs_after_synthesis_and_before_persist() -> None:
    """It illustrates the draft, so it cannot precede the stage that writes one."""
    order = list(StageName)
    assert order.index(StageName.SYNTHESIZE) < order.index(StageName.ILLUSTRATE)
    assert order.index(StageName.ILLUSTRATE) < order.index(StageName.PERSIST)


# --- the spend budget on regenerate -----------------------------------------


async def test_the_spend_budget_blocks_after_its_allowance_and_then_expires() -> None:
    """Regenerate is the only console action that bills a provider per press."""
    from datetime import timedelta

    from app.security.spend_throttle import Budget, InMemorySpendThrottle

    now = [1000.0]
    throttle = InMemorySpendThrottle(
        Budget(max_events=3, window=timedelta(seconds=60)), clock=lambda: now[0]
    )

    for _ in range(3):
        assert await throttle.retry_after("reviewer-1") is None
        await throttle.record("reviewer-1")

    wait = await throttle.retry_after("reviewer-1")
    assert wait is not None and 0 < wait <= 60
    # A second reviewer has their own budget: the credit is per account, but a
    # shared office address must not make two reviewers halve each other's.
    assert await throttle.retry_after("reviewer-2") is None

    now[0] += 61
    assert await throttle.retry_after("reviewer-1") is None


async def test_the_budget_counts_renders_so_one_frame_costs_half_of_two() -> None:
    """The unit is the thing being billed, not the button being pressed.

    A one-frame redraw draws one picture. Charging it as a whole press would
    make the cheaper action cost the same as the expensive one, which is the
    wrong incentive on the one control that exists to stop needless spending.
    """
    from datetime import timedelta

    from app.security.spend_throttle import Budget, InMemorySpendThrottle

    now = [1000.0]
    throttle = InMemorySpendThrottle(
        Budget(max_events=4, window=timedelta(seconds=60)), clock=lambda: now[0]
    )

    await throttle.record("reviewer-1", 2)
    await throttle.record("reviewer-1", 1)
    assert await throttle.retry_after("reviewer-1") is None, "three of four renders spent"

    await throttle.record("reviewer-1", 1)
    assert await throttle.retry_after("reviewer-1") is not None


# --- redrawing one frame ----------------------------------------------------
#
# A reviewer can like the picture in the prose and not the one on the tile.
# Making them replace both to fix one costs a render nobody wanted and takes
# away a picture that was fine, so either frame can be drawn alone. What has to
# stay true when it is: the other frame is untouched, exactly one render is
# billed, and the record of how each picture was made still describes that
# picture rather than its neighbour.


async def _pair(client: _FakeImageClient, seed: int = 1) -> Illustration:
    return await generate_illustration(
        client,
        _FakeWriter(),
        product="Creatine monohydrate",
        topic="creatine for strength",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=8 * 1024 * 1024,
        seed=seed,
    )


async def test_redrawing_the_tile_leaves_the_article_picture_alone(
) -> None:
    client = _FakeImageClient()
    before = await _pair(client)
    drawn_for_the_pair = len(client.requests)

    after = await generate_illustration(
        client,
        _FakeWriter(),
        product="Creatine monohydrate",
        topic="creatine for strength",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=8 * 1024 * 1024,
        seed=99,
        frames=[ImageFrame.COVER],
        keep=before,
    )

    assert after.lead == before.lead, "the frame nobody asked about must not move"
    assert after.cover.src != before.cover.src
    assert len(client.requests) == drawn_for_the_pair + 1, "one frame, one render"
    assert client.requests[-1].width == COVER[0]


async def test_redrawing_the_article_picture_leaves_the_tile_alone(
) -> None:
    """The direction that matters most: it is the one that moves the pairing.

    A new lead changes ``lead.src``, which is the value ``derive_card`` compares
    against the document. The cover surviving unchanged is what makes the
    console's job — swap the editor's image node to match — a repair rather
    than a race.
    """
    client = _FakeImageClient()
    before = await _pair(client)

    after = await generate_illustration(
        client,
        _FakeWriter(),
        product="Creatine monohydrate",
        topic="creatine for strength",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=8 * 1024 * 1024,
        seed=99,
        frames=[ImageFrame.LEAD],
        keep=before,
    )

    assert after.cover == before.cover
    assert after.lead.src != before.lead.src
    assert client.requests[-1].width == LEAD[0]


async def test_each_frame_records_the_prompt_it_was_actually_drawn_under(
) -> None:
    """Why provenance moved off the pair and onto the frames.

    After a one-frame redraw the two pictures come from two different prompts.
    A single shared field would have to be a true record of one and a false
    record of the other — and it would still answer when asked, which is worse
    than not knowing.
    """
    client = _FakeImageClient()
    before = await _pair(client, seed=1)

    after = await generate_illustration(
        client,
        _FakeWriter(),
        product="Creatine monohydrate",
        topic="creatine for strength",
        lead_size=LEAD,
        cover_size=COVER,
        session=FakeMediaSession(),
        max_bytes=8 * 1024 * 1024,
        seed=seed_for_run("a composition away from seed 1"),
        frames=[ImageFrame.COVER],
        keep=before,
    )

    assert after.lead.prompt == before.lead.prompt
    assert after.cover.prompt != after.lead.prompt
    assert after.cover.seed != after.lead.seed
    assert after.lead.model and after.cover.model


async def test_a_partial_redraw_needs_something_to_keep() -> None:
    """Half an illustration is not representable, and must not be inventable.

    A cover with no lead is a tile picture with nothing in the article to pair
    it against — the one state ``derive_card`` cannot reason about. Refused
    here as a caller mistake rather than an ``ImageError``, because the console
    answers it with a 409 and a sentence, not with "the provider failed".
    """
    client = _FakeImageClient()
    with pytest.raises(ValueError, match="no existing illustration"):
        await generate_illustration(
            client,
            _FakeWriter(),
            product="Creatine monohydrate",
            lead_size=LEAD,
            cover_size=COVER,
            session=FakeMediaSession(),
            max_bytes=8 * 1024 * 1024,
            seed=5,
            frames=[ImageFrame.COVER],
        )
    assert client.requests == [], "nothing may be billed for a refused call"


async def test_asking_for_no_frames_is_refused() -> None:
    client = _FakeImageClient()
    with pytest.raises(ValueError, match="no frames"):
        await generate_illustration(
            client,
            _FakeWriter(),
            product="Creatine monohydrate",
            lead_size=LEAD,
            cover_size=COVER,
            session=FakeMediaSession(),
            max_bytes=8 * 1024 * 1024,
            seed=5,
            frames=[],
        )
    assert client.requests == []


def test_a_pre_split_row_carries_its_shared_prompt_onto_both_frames() -> None:
    """Rows written before provenance moved must not lose it.

    ``generated_imagery`` is JSONB and there is no migration for a Python-side
    shape change, so the old top-level fields are pushed down on the way in.
    Dropping them instead would silently discard the only record of how two
    published pictures were made, on the first partial redraw.
    """
    legacy = {
        "prompt": "loose capsules on pale linen",
        "negative_prompt": "person, people, human",
        "model": "huggingface/black-forest-labs/FLUX.1-schnell",
        "lead": {
            "src": "/api/media/ab/cd.webp",
            "alt": "a",
            "width": 1216,
            "height": 832,
            "seed": 7,
        },
        "cover": {
            "src": "/api/media/ef/01.webp",
            "alt": "a",
            "width": 864,
            "height": 1152,
            "seed": 7,
        },
    }
    restored = Illustration.model_validate(legacy)

    assert restored.lead.prompt == restored.cover.prompt == legacy["prompt"]
    assert restored.lead.model == legacy["model"]
    assert restored.cover.negative_prompt == legacy["negative_prompt"]
    # And the shared fields are gone from what we write back, so the next
    # partial redraw cannot resurrect a prompt that describes neither picture.
    assert set(restored.model_dump(mode="json")) == {"lead", "cover"}


def test_a_frames_own_provenance_wins_over_a_legacy_shared_field() -> None:
    """Otherwise the backfill would overwrite the thing it exists to preserve."""
    restored = Illustration.model_validate(
        {
            "prompt": "the old shared prompt",
            "lead": {
                "src": "/api/media/ab/cd.webp",
                "alt": "a",
                "width": 1216,
                "height": 832,
                "seed": 7,
                "prompt": "what the lead was really drawn under",
            },
            "cover": {
                "src": "/api/media/ef/01.webp",
                "alt": "a",
                "width": 864,
                "height": 1152,
                "seed": 8,
            },
        }
    )
    assert restored.lead.prompt == "what the lead was really drawn under"
    assert restored.cover.prompt == "the old shared prompt"
