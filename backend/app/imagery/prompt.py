"""What the picture is of. A light model picks the scene; code decides if it may be drawn.

Until 2026-12-25 the prompt was assembled from fixed vocabularies, and the feed was
one photograph: 7 of the 10 pictures were pills, powder or a jar, because every
product type had four scenes and nothing knew what the other articles already used.
Now a model proposes the scene, and:

* **It never sees the headline or the verdict**, only the product, the topic and
  the scenes already in the feed. A picture cannot argue a conclusion it was not told.
* **``refusal`` checks every scene in code** for text, brands and jewellery, the only
  banned content (the owner's decision, 2026-12-25), and for being too close to a scene
  the feed already has. A refused scene goes back with the reason. The one text allowed
  is a package's label, and it says the type of product.
* **A reviewer approves every picture** with the article. Nothing in code stops a
  scene that suggests a health result, so that is theirs to catch.

The camera angle, the light and the closing exclusions are added here, not by the
model: asked for them it wrote ninety words and the same soft light every time.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from app.imagery.base import MAX_RETRIES, ImageError, retry_delay
from app.llm.base import LLMError, TokenUsage
from app.research.review import StructuredModel

logger = logging.getLogger(__name__)

SCENE_MAX_TOKENS = 2_000

#: Share of a new scene's words that one earlier scene may already have. Set on the
#: 2026-12-25 trial: two bowls on "a wooden table beside a folded linen napkin"
#: (0.6) read as one picture, a bowl and a jar of the same root (0.56) did not. Of
#: the new scene's, not the shorter's: a reviewer's "almonds" is one word, and
#: every scene with almonds in it would share all of that.
MAX_SHARED_WORDS = 0.6

ANGLES = (
    "Close-up, shallow depth of field",
    "Seen from directly overhead",
    "Wide shot with open space around the subject",
    "Low angle near the surface",
    "Eye level, straight on",
    "Three-quarter view from slightly above",
)
LIGHTS = (
    "bright morning sunlight with crisp shadows",
    "soft overcast light",
    "warm late-afternoon light",
    "dim light from one window",
    "clear midday light",
)

#: Carried in the positive prompt: the distilled checkpoints this runs on ignore
#: a negative one.
#: Never add jewellery here: naming it puts it in the picture ("No jewellery" drew
#: rings on two of three hands and a bracelet by a bed, 2026-12-25).
EXCLUSIONS = "Unbranded objects. No text, lettering, labels or logos"
PLAIN_PACKAGING = "Plain minimal packaging"
#: For a package with nothing written on it. EXCLUSIONS left 0 of 6 packages blank
#: and this 4 of 6 (2026-12-25).
BLANK_PACKAGING = "Smooth blank packaging in one solid colour"

#: Foods a nutrient is known for. Asked without this, the model illustrated
#: vitamin D with almonds and oranges, which contain none.
_FOOD_SOURCES: dict[str, str] = {
    "vitamin a": "carrots, sweet potatoes",
    "vitamin b12": "clams, eggs, milk",
    "vitamin c": "oranges, kiwis, red peppers",
    "vitamin d": "salmon, sardines, egg yolks",
    "vitamin e": "sunflower seeds, almonds",
    "vitamin k": "kale, spinach",
    "calcium": "milk, yoghurt, kale",
    "iron": "lentils, spinach, red meat",
    "magnesium": "pumpkin seeds, almonds, spinach",
    "zinc": "oysters, pumpkin seeds, beef",
    "selenium": "Brazil nuts",
    "potassium": "bananas, potatoes, beans",
    "iodine": "seaweed, cod",
    "folate": "lentils, asparagus, spinach",
    "omega": "mackerel, walnuts, flaxseed",
    "creatine": "raw beef, herring",
    "protein": "eggs, chickpeas, fish",
    "fiber": "oats, beans, pears",
    "fibre": "oats, beans, pears",
    "oligosaccharide": "onions, garlic, chicory root",
    "prebiotic": "onions, garlic, chicory root",
    "probiotic": "kefir, sauerkraut, kimchi",
    "antioxidant": "blueberries, blackberries",
    "curcumin": "fresh turmeric root",
    "caffeine": "coffee beans, tea leaves",
    "melatonin": "tart cherries, pistachios",
}

#: Text and brands: an image model garbles the first and must not invent the second.
#: No list can hold every brand name, so the writer is also told to leave them out.
#: A ring or bracelet counts as jewellery unless ``_NOT_JEWELLERY`` says otherwise.
_BANNED = re.compile(
    r"\b(logo|brand(?:s|ed)?\b|text\b|lettering|slogan|signs?\b|signage|menus?\b"
    r"|posters?\b|billboard|magazine|newspaper"
    r"|jewel\w*|rings?\b|necklace|bracelet|earring|pendant|bangle|brooch|wedding)",
    re.IGNORECASE,
)
#: A gadget, sports equipment, food or a plain material, up to two words before it
#: ("a wooden nightstand with a ring" is not a wooden ring), none of them a jewel's:
#: "a plastic wedding ring", "a smart gold ring".
_NOT_JEWELLERY = re.compile(
    r"\b(?:smart|plastic|rubber|silicone|foam|wooden|gym|gymnastics?|exercise|pilates|boxing"
    r"|teething|onion|pineapple|apple)(?:\s+(?!(?:with|beside|and|near|by|on|under|an?|the"
    r"|gold\w*|silver|platinum|diamonds?|wedding|engagement)\b)[\w-]+){0,2}\s+(?:rings?|bracelets?)\b",
    re.IGNORECASE,
)
#: FLUX drew "a smart ring" as a metal ring or a signet ring in 2 of 3 renders, and
#: "a matte black plastic smart ring" as the gadget in 3 of 3 (2026-12-25). Group 1 is
#: the colour somebody asked for, which stands; a material does not.
_SMART_RING = re.compile(
    r"\b((?:white|black|gr[ae]y|silver|gold|blue|green|red|pink|purple|yellow|orange|brown"
    r"|beige|cream)\s+)?(?:(?:matte|plastic|titanium|metal|metallic|steel|ceramic)\s+)*"
    r"(smart (?:rings?|bracelets?))\b",
    re.IGNORECASE,
)
#: Packaging an image model writes on unless told what to write, or that it is blank.
_PACKAGE = re.compile(
    r"\b(tubes?|bottles?|pouch(?:es)?|packets?|sachets?|cartons?|canisters?|packag\w+)\b",
    re.IGNORECASE,
)
#: Short, because long words come out misspelled: HYALURONIC ACID SERUM drew "SERUD".
_LABEL = re.compile(r"[A-Za-z][A-Za-z -]{1,13}")
#: "Without labels", "no visible label", "an empty white label": nothing is written.
_BLANK_LABEL = re.compile(
    r"\b(?:(?:no|without)(?:\s+[\w-]+){0,2}|(?:blank|empty|plain)(?:\s+[\w-]+)?)\s+labels?\b"
    r"|\blabel-free\b",
    re.IGNORECASE,
)
_QUOTED = re.compile(r"""["\u201c][^"\u201d]+["\u201d]|(?<!\w)'[^']+'(?!\w)""")

#: What to show once a subject already has a cover, in turn. Told only "something
#: different", the local model repeated one bowl of dried root: 3 of 4 further
#: ashwagandha topics were refused four times and got no picture.
_VIEWS = (
    "the place and moment the topic is about, such as a bedside, a kitchen or a park, "
    "with the subject as one small detail",
    "where it comes from: growing in a field or garden, on a market stall, or on the "
    "workbench where it is made",
    "it being prepared or kept: poured, stirred, cooked, packed in a bag or put on a shelf",
    "several of it laid out in a neat pattern, with one ordinary object of another colour",
)

_PREFIX = "Editorial photograph of "
#: Reads a scene back out of a stored prompt, the writer's or a reviewer's own
#: (which has no colour). Prompts from before 2026-12-25 do not match, and are
#: simply not compared against.
_STORED = re.compile(
    rf"^{_PREFIX}(?P<scene>[^.]+)\. "
    rf"(?:(?P<colour>[^.]+) background\.|{re.escape(EXCLUSIONS)}"
    rf"|{PLAIN_PACKAGING}|{BLANK_PACKAGING})"
)
_FILLER = frozenset(
    {"with", "beside", "small", "from", "folded", "over", "onto", "next", "into"}
)


class CoverScene(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "The scene for one article's cover photo."}
    )

    scene: str = Field(
        min_length=50,
        max_length=170,
        description="One phrase of 12 to 25 words: the main object described by its look, "
        "then where it sits and one supporting object.",
    )
    colour: str = Field(
        min_length=3, max_length=30, description="The dominant background colour, 1 to 3 words."
    )
    label: str = Field(
        default="",
        max_length=24,
        description="Optional. What a tube, bottle, pouch or other package in the scene says: "
        "the type of product, in 1 or 2 short everyday words: sunscreen, not zinc oxide "
        "sunscreen. Never a brand. Empty for a package with nothing written on it.",
    )


@dataclass(frozen=True, slots=True)
class CoverPrompt:
    """What the image model is sent, and what a screen reader hears."""

    text: str
    alt: str


SCENE_SYSTEM_PROMPT = """\
You choose what the cover photo of a wellness article shows. A photographer picks the \
angle and light; you pick only the scene and the background colour. Be short and \
concrete, and do not mention light, time or camera.

Accuracy comes first. Show the real thing the article is about, so a reader who sees \
only the photo could guess the topic:
- a plant, food or product: that thing itself, or a dish or place where people meet it
- a nutrient: a food it is known for, never the nutrient's own name (an image model \
draws the word literally)
- a practice or exercise: the equipment in use, or its everyday place
- sleep, stress or another state: the place it belongs to, such as a bedroom or a park bench

Never put text, lettering, logos or brands in the scene. If the subject is a brand or a \
named product, show a plain unbranded one and leave its name out. A tube, bottle or \
pouch may be blank: leave "label" empty. If it does have a label, put the type of product \
in "label", not in the scene.

Never put jewellery in the scene. A ring is fine only as a gadget or as equipment, and \
you must say which: "a smart ring", "wooden gymnastic rings". Never call it just a ring.

Variety: you are given the covers already in the feed. Use a different main object, \
setting, supporting object and colour from every one of them, even when the topic is \
the same.

Examples of a scene:
- matcha: "a whisked bowl of bright green matcha with froth, on a slate tray beside a \
bamboo whisk"
- magnesium: "a heap of toasted pumpkin seeds spilling from a paper bag across a \
painted shelf"
- cold plunge: "a round wooden tub filled with water and floating ice, on a deck beside \
a coiled hose"
- hydration: "a tall glass of water with a slice of cucumber, on a tiled ledge beside a \
full carafe\""""


def _words(scene: str) -> set[str]:
    """Singular, so "egg yolks" and "an egg yolk" are the same thing."""
    return {w.rstrip("s") for w in set(re.findall(r"[a-z]{4,}", scene.lower())) - _FILLER}


def banned_word(scene: str) -> str | None:
    """The word that puts text, a brand or jewellery in the scene, or None."""
    found = _BANNED.search(_NOT_JEWELLERY.sub(" ", scene))
    return found.group(0) if found else None


def _has_writing(scene: str) -> bool:
    """Whether the scene has a label with something on it, or a package that says something."""
    return bool(
        re.search(r"\blabel", _BLANK_LABEL.sub(" ", scene), re.IGNORECASE)
        or (_PACKAGE.search(scene) and _QUOTED.search(scene))
    )


def refusal(scene: str, used: Sequence[str]) -> str | None:
    """Why this scene may not be drawn, in words the model can act on, or None.

    ``used`` holds the scenes already in the feed.
    """
    if word := banned_word(scene):
        return (
            f'it shows "{word}", which is not allowed. A ring must be named as what it is, '
            'such as "a smart ring" or "gymnastic rings"'
            if word.lower().startswith("ring")
            else f'it shows "{word}", which is not allowed'
        )
    if _has_writing(scene):
        return 'it describes a label; put the type of product in "label" instead'
    words = _words(scene)
    for other in used:
        if words and len(words & _words(other)) / len(words) >= MAX_SHARED_WORDS:
            return f'it is too close to a cover already in the feed: "{other}"'
    return None


def _least_used(options: Sequence[str], used: Sequence[str], seed: int) -> str:
    """The option the feed's prompts use least; ``seed`` breaks a tie."""
    turn = seed % len(options)
    rotated = [*options[turn:], *options[:turn]]
    return min(rotated, key=lambda option: sum(option in prompt for prompt in used))


def _plain(text: str) -> str:
    """One clause: a full stop inside it would break reading the scene back. A smart
    ring is made to look like the gadget it is."""

    def gadget(ring: re.Match[str]) -> str:
        colour = ring[1] or "matte black "
        # "Silver plastic" was a metal wedding ring in 3 of 3 renders.
        return f"{re.sub('silver', 'light grey', colour, flags=re.I)}plastic {ring[2]}"

    return _SMART_RING.sub(gadget, re.sub(r"[.\s]+", " ", text).strip())


def _unwritten(what: str) -> str:
    """What the prompt ends with for a scene that has no writing in it."""
    return BLANK_PACKAGING if _PACKAGE.search(what) else EXCLUSIONS


def compose(scene: CoverScene, used: Sequence[str], seed: int) -> CoverPrompt:
    """The full prompt. ``used`` holds the feed's stored prompts."""
    what = _plain(scene.scene)
    colour = re.sub(r"\s*background$", "", _plain(scene.colour), flags=re.IGNORECASE)
    closing = _unwritten(what)
    labelled = _LABEL.fullmatch(scene.label) and not banned_word(scene.label)
    if labelled and _PACKAGE.search(what):
        # This wording spelled the word right in 6 of 6 renders; 'The label reads "..."'
        # gave SUNSCEEN and MAGNASIUM (2026-12-25).
        closing = f'{PLAIN_PACKAGING} with only the text "{scene.label.upper()}"'
    return CoverPrompt(
        text=(
            f"{_PREFIX}{what}. {colour} background. {_least_used(ANGLES, used, seed)}, "
            f"{_least_used(LIGHTS, used, seed)}. {closing}."
        ),
        alt=_alt(what),
    )


def own_prompt(scene: str) -> CoverPrompt:
    """The full prompt for a scene the reviewer wrote. The colour, angle and light
    are theirs to name, so none is added. So is what a label says."""
    what = _plain(scene)
    closing = PLAIN_PACKAGING if _has_writing(what) else _unwritten(what)
    return CoverPrompt(text=f"{_PREFIX}{what}. {closing}.", alt=_alt(what))


def _alt(what: str) -> str:
    # Says it is generated and shows no finding: a reader who cannot see the
    # picture has no other way to know that.
    return f"A generated photograph of {what}. Decorative: it depicts no research finding."


def _user_prompt(product: str, topic: str, used: Sequence[str], refused: Sequence[str]) -> str:
    """What the writer is asked. Each cover this subject has, and each refusal,
    moves it on to the next of ``_VIEWS``."""
    lines = [f"Article topic: {topic or product}", f"Subject: {product or topic}"]
    foods = next(
        (
            foods
            for name, foods in _FOOD_SOURCES.items()
            if re.search(rf"\b{name}(?:s|\d+)?\b", product.lower())
        ),
        "",
    )
    if foods:
        lines.append(
            "If the article is about the nutrient itself, show one of the foods it is "
            f"known for: {foods}"
        )
    stored = [m for m in map(_STORED.match, used) if m]
    lines += ["", "Covers already in the feed:"]
    lines += [
        f"- {m['scene']}" + (f"; {m['colour']}" if m["colour"] else "") for m in stored
    ] or ["(none yet)"]
    if refused:
        lines += ["", "Your earlier answers were refused. Choose something else:", *refused]
    # A nutrient's covers show its foods and never its name.
    subject = _words(f"{product} {foods}")
    covers = sum(bool(subject & _words(m["scene"])) for m in stored)
    if turn := covers + len(refused):
        lines += ["", f"This time show {_VIEWS[(turn - 1) % len(_VIEWS)]}."]
    return "\n".join(lines)


async def write_cover_prompt(
    model: StructuredModel,
    *,
    product: str,
    topic: str,
    used: Sequence[str],
    seed: int,
    record: Callable[[str, TokenUsage], None] | None = None,
) -> CoverPrompt:
    """Ask the light model for a scene until one passes ``refusal``.

    ``used`` is the feed's stored prompts; ``record`` is told what each call spent.

    Raises:
        ImageError: no usable scene after ``MAX_RETRIES`` retries.
    """
    scenes = [m["scene"] for m in map(_STORED.match, used) if m]
    refused: list[str] = []
    problem = ""
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            logger.info("cover scene for %r: retry %d (%s)", product, attempt, problem)
        try:
            result = await model.structured(
                call="cover scene",
                system=SCENE_SYSTEM_PROMPT,
                user=_user_prompt(product, topic, used, refused),
                output_format=CoverScene,
                max_tokens=SCENE_MAX_TOKENS,
            )
        except LLMError as exc:
            if record is not None and exc.usage != TokenUsage():
                record(exc.model, exc.usage)
            problem = str(exc)
            if attempt < MAX_RETRIES:
                await asyncio.sleep(retry_delay(attempt))
            continue
        if record is not None:
            record(result.model, result.usage)
        answer: CoverScene = result.output
        reason = refusal(answer.scene, scenes)
        if reason is None:
            return compose(answer, used, seed)
        problem = reason
        # Sent back: the local model answers an unchanged prompt with the same scene.
        refused.append(f'- "{answer.scene}": {reason}')
    raise ImageError(f"no usable scene after {MAX_RETRIES + 1} attempts: {problem}")
