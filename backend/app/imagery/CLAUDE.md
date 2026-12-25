# Imagery: the article's pictures

How a picture is chosen and drawn, what may never be in it, and what happens when that fails.

Loaded when you work under this directory; the root [CLAUDE.md](../../../CLAUDE.md) (commands, invariants, map) still applies. The reasoning behind the design is in [docs/design/03b-article-body-and-media.md](../../../docs/design/03b-article-body-and-media.md) §3.4c.

## Rules

**A model proposes the scene; code decides whether it may be drawn** (2026-12-25, reversing
"the prompt is never written by a model"). The old fixed vocabularies made
the feed one photograph: 7 of the 10 pictures they drew were pills, powder or a jar, because a
product type had four scenes and nothing knew what other articles used. Now
`prompt.py::write_cover_prompt` asks the light model (`factory.py::build_scene_model`, the one
triage uses) for a scene and a background colour. The rules on it:

- **The headline and the verdict never reach the model.** It sees the product, the topic and
  the scenes already in the feed. Do not add the claims: a picture must not argue a conclusion,
  and this one is drawn before a human has approved it.
- **Text, brands and jewellery are the only banned content** (`_BANNED`; the owner's decision,
  2026-12-25). **A ring or bracelet is refused unless the words before it say it is something
  else** (`_NOT_JEWELLERY`: a gadget, gym equipment, food, a plain material), since FLUX draws an
  unnamed one as a wedding ring. `_plain` makes every smart ring plastic, and matte black unless a colour was named
  (silver becomes light grey: "silver plastic" was a wedding ring in 3 of 3): a bare
  "smart ring" came out as jewellery in 2 of 3 renders, that in 0 of 3, and wooden gymnastic
  rings were right in 3 of 3. This replaced a list of places that hid the ring altogether.
  Running shoes are fine (the owner), though FLUX may draw stripes like a real maker's on them.
  Medical settings, results, charts, screens, pills and people were refused before it, to keep a
  picture from reading as a health claim. Do not add them back without asking. The word list
  cannot know brand names ("a Garmin watch" passes), so the writer is told to show a plain
  unbranded one; the reviewer catches the rest.
- **The reviewer approves both pictures** with the article (the tile's is shown beside Publish,
  since the article does not contain it), and is now the only check on a scene
  that suggests a result, as well as on a wrong object.

**Never name something in the image prompt to keep it out.** FLUX drew rings on two of three
hands and a bracelet by a bed when the prompt ended "No ... jewellery", and one ring without it.
Keep it out of the scene instead.

**A package may be blank; if it has a label, that says the type of product and nothing else**
(the owner, 2026-12-25). The writer fills `CoverScene.label` ("sunscreen") or leaves it empty,
and `compose` asks for only that text, or for `BLANK_PACKAGING` when it is empty or unusable.
Both must be said: with only "No text, labels or logos" FLUX wrote on 6 of 6 packages, with
`BLANK_PACKAGING` on 2 of 6. At most 14 letters: "HYALURONIC ACID SERUM" came out as
"SERUD". Of three wordings on six renders each, this one spelled every
word right; small print still turns up sometimes, which is the reviewer's to catch.

**Unique means three things here.** The writer is shown up to 30 covers
(`services/illustration.py::feed_prompts`: pending and published, this product's first), a
scene sharing `MAX_SHARED_WORDS` of its own words with one of them is refused (its own, so a
reviewer's one-word scene does not block every later one), and code gives each
picture the angle and light the feed uses least. The scenes are read back out of the stored
prompts (`_STORED`), so **changing the shape of `compose()`'s text makes every earlier cover
invisible to the check**; there is a test on that shape through the round trip. Prompts from
before 2026-12-25 do not match, by design.

**Covers are counted by the product's words and, for a nutrient, its foods'** (`_user_prompt`).
A nutrient's scene never names it, so counted by name alone the view never moved on: two of five
vitamin D covers were egg yolks beside sardines.

**Keep the model's part small.** Asked for the whole prompt, Bonsai wrote ninety words in 65 s
with the same soft light every time; asked for a bare subject it answered "iron", which an image
model draws as metal. One length-bounded phrase takes ~20-30 s. Objects in the examples get
copied: "folded linen" in one example put a linen napkin in five of eight scenes.
`_FOOD_SOURCES` exists because unprompted it drew vitamin D as almonds and oranges.

**Once a subject has a cover, code says which kind of view comes next** (`_VIEWS`: its place,
where it comes from, in use, laid out in a pattern), moving on one for each cover it has and each
refusal. "Choose something different" was not enough: with two ashwagandha covers in the feed,
Bonsai answered every request with the same dried root in a bowl, and 3 of 4 further topics
were refused four times and ended with no picture (measured 2026-12-25; with the views, 7 of 7
topics pass, in 17-97 s and up to three refusals). Word a view so it does
not end up in the scene: "one piece, very close, nothing else" made a ring match a root. To re-check after a
prompt change, write several scenes for *one* product, adding each to `used`; six different
products all pass first time and show nothing.

**A failed call is retried `MAX_RETRIES` (3) times, each on its own**: the scene, the article's
picture, the tile's. **An all-black render is a failed call** (`encode.py::is_black`): in the
20-article trial 2 of 40 came back black and were accepted as good, and the same prompts and seeds
drew fine on a second try (10 of 10, 2026-12-25). A refused scene goes back with the reason, which is what makes the retry
worth anything on a local model at temperature 0. After that there is no picture and no
fallback prompt: the desk says so and the reviewer presses Upload picture.

**A reviewer can write the scene** (Describe picture in the editor; `prompt` on the regenerate
route). `own_prompt` draws it as written, adding only the exclusions: no colour, angle or light,
and no similarity check, since they can see the picture. The banned content is refused there too
(422). The light model is not called, so it works while that model is down. Later scenes are
compared against it like any other.

**Image generation never fails a run, the deliberate opposite of the throttle rule.**
`IllustrateStage` catches every failure and records a `cause` (`not_configured` / `disabled` /
`provider_error` / `unexpected`) in `metrics.illustrate`. A missing picture is visible on the
reviewer's next screen; recall lost to a 429 is not (`retrieval/throttle.py`).

**A reviewer's upload becomes an ordinary pair.** `encode.py::fit_upload` turns it upright,
drops its metadata (GPS included), puts a see-through background on white and centre-crops it to both shapes
(refusing one it would have to enlarge more than twice, `MAX_UPSCALE`), so `derive_card` treats it
like a drawn one. `model` is `"upload"`, with no prompt.

## Models and providers

Measured 2026-12-25, the same eight prompts on five models through `fal-ai`:

| Model | Price | Result |
|---|---|---|
| FLUX.1-schnell (**the default, the owner's choice**) | $0.003 | cheapest; often ignores the background colour |
| Z-Image-Turbo | $0.005 | follows the colour, 7-10 s; the one to switch to (`IMAGE_STEPS=8`) |
| Krea 2 Turbo | $0.008 | as good; commercial terms of its community licence not confirmed |
| Qwen-Image-2512 | $0.02 | good, no clear gain |
| ERNIE-Image-Turbo | $0.01 | 3 of 8 timed out |

- **`IMAGE_GUIDANCE_SCALE` stays unset.** The old `0.0` is a 422 from fal-ai ("greater than or
  equal to 1"), and `nscale`, which accepted it, no longer serves the model: with the old
  settings every render failed.
- **Check a model's task before switching**: Hugging Face maps FLUX.2 klein, FLUX.2 dev and
  FLUX 3 klein as image-to-image, and `text_to_image` refuses them. Gemini (Nano Banana) is not
  on Hugging Face at all and needs its own client.
- There is no negative prompt: the distilled checkpoints ignore one, so the exclusions ride in
  the positive prompt.
- `python -m evaluation.image_check` draws a report's articles with the production parts.
