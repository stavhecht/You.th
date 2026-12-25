# 3. Decisions made, with reasoning — §3.4, §3.4b, §3.4c


## 3.4 Article body as TipTap JSON, not markdown

`original_content` and `edited_content` are `JSONB` holding a TipTap document. Citations are a
first-class inline node (`{type: "citation", attrs: {sourceIds: ["S1","S3"]}}`), not a `[S1]`
string in prose. Three payoffs: the editor can render a citation as a clickable chip that
opens the sources panel; validation walks a typed tree instead of regexing prose; and
`original` vs `edited` diffs structurally.

The model still *emits* `[S1]` markers in a plain-text body — asking it for TipTap JSON would
burn tokens and invite malformed output. `services/tiptap.py::body_text_to_doc()` parses the
marker syntax into the document tree at the assembly step. Parsing failure is a validation
failure.

**Multi-source citations are accepted in both spellings — `[S1][S5]` and `[S1, S5]` — and the
marker pattern is defined once, in `domain/contracts.py`.** The comma form was originally
rejected, and the cost of that was a whole draft: the prompt's only example was a single handle,
so llama3.1:8b wrote `[S1, S5, S8]`, the body failed to render, and the article was written
`validation_failed`. That status never enters the review queue, so the run *looked* like nothing
had happened. Strictness at the parser is not free when the thing being parsed is generated:
rejecting a spelling nobody documented discards work rather than catching an error.

The single definition matters more than the widening. `body_text_to_doc()` and
`extract_handles()` both read markers, and they feed different things — the document tree and
`all_cited_handles()` respectively. If the extractor cannot read a form the parser renders,
`was_cited` is false for a source the article visibly cites and `check_beats_are_cited` reports
an uncited beat that is cited on the page. Validation would be measuring a document nobody is
looking at.

Malformedness is checked by *elimination*: strip every well-formed marker, and any bracket still
standing is a parse failure. The earlier "not a valid marker" pattern had to enumerate the ways
a marker can be wrong, and missed unterminated runs like `[S1, S5` — which matched nothing and
fell through as literal text, printing a broken marker into the finished article.

**Every nullable JSONB column uses `NullableJSONB`, not bare `JSONB`.** SQLAlchemy's JSON types
default to `none_as_null=False`, which persists a Python `None` as the JSON literal `null`
rather than as SQL `NULL`. That breaks the `COALESCE` above — a never-edited article renders as
JSON `null` instead of falling through to the draft — and it breaks `WHERE error IS NULL` for
every stage the orchestrator records as succeeded. Both were live: the first article written
after the schema reset had `jsonb_typeof(edited_content) = 'null'` and all six of its stage rows
had the same in `error`.

It stayed invisible because `json.loads('null')` is `None`, so every Python reader
(`display_content`, `ReviewService.approve`) took the correct branch through `or`. The defect
only appears in the SQL this document and `services/card.py` both name as the mechanism, which
is the worst place for it to first surface — enforcement that is documented but not actually in
force reads exactly like enforcement that works.

## 3.4b Article media: uploaded or generated, never linked

A picture reaches a draft two ways: a reviewer adds one from their own machine, or the
pipeline's `illustrate` stage draws one (§3.4c). A reviewer can also embed a YouTube video.
All are block-level TipTap nodes beside the beat paragraphs, so none disturbs the beats — those
are addressed by `attrs.beat`, and a picture above beat 1 does not change which paragraph the
feed card is derived from. The same holds for the section headings and paragraphs the pipeline
writes between beats 2 and 3 (§6): they carry no `beat` attribute, so however many of them
there are, `beat_text` still finds the three.

The two sources of a picture are not two code paths. A generated image goes through the same
`store_image`, produces the same content-addressed `src`, is built into a node by
`media.py::image_node`, and is re-checked by the same `assert_media_is_ours` on every autosave
and again at approve. Once it is in the document it is an ordinary picture: the reviewer can
resize it, re-wrap it, replace it or delete it with the controls that already exist.

Two rules, enforced in `services/media.py` and re-checked at approve:

**Images are uploaded, never linked.** `POST /api/console/media` stores the bytes and returns
the only `src` shape the server will accept back. A linked image breaks when the other site
reorganises and tracks the reader until it does, so the image node's `parseHTML` declines any
other `src` — a picture copied out of a web page is dropped, while the same picture *dropped
as a file* is uploaded and kept. What a file is is decided by its first bytes; the upload's
filename and `Content-Type` are read and discarded. **SVG is not on the allowlist**: it is a
script-bearing document, and one served from our own origin inside a published article is
stored XSS against every reader of it. PNG, JPEG, GIF and WebP cannot carry script.

**A video is an id, not a URL.** The document stores the eleven-character YouTube id and the
renderer builds the embed src from it, so no string anyone typed reaches an iframe intact. The
public page renders a still until it is pressed — an embedded player is about a megabyte of
Google's JavaScript executed on every reader of every article that has one, and mounting the
iframe on the click makes being tracked by YouTube something the reader chose.

Storage is content-addressed local disk — filename is the SHA-256 of the bytes, so uploads
dedupe, cannot collide, and nothing client-supplied reaches the filesystem. Served at
`/api/media/…` rather than a prefix of its own because the dev proxy and any deployment
already route `/api`. The S3 swap is that one module; orphan collection (an image dropped from
a draft leaves its file) is deferred with the rest of §11.

**Layout is two attributes, never CSS.** A reviewer can resize a picture or a video and wrap
prose around it — Word's "Square" — and the whole model is `width` (20–100, a percentage) and
`align` (`none` / `left` / `right`). Both are validated server-side beside the `src` check, on
autosave and again at approve.

The three things that follow from storing data rather than a stylesheet:

- **The same classes render both sides.** `mediaWrapClass()` in `lib/media.ts` produces the
  `.ew-media` classes that `styles/youth.css` defines, and the console editor and the
  published article both use them. That identity is the only way "the reviewer approves what
  publishes" is true of layout and not just of words.
- **It collapses on a phone.** The float and the width live inside one `@media (min-width:
  640px)` block, so under that every picture is a full-width block — a 40% float in a 320px
  column leaves about fifteen characters a line. An inline `style` could not express this,
  which is the concrete reason the document does not store one.
- **Nothing reviewer-authored reaches a reader as style.** The renderer turns one of three
  words into a class it already ships. There is no string a reviewer can supply that becomes
  CSS on a published page.

A percentage rather than pixels because the editor's column (~850px) and the article's measure
(76ch) differ, and a percentage is the only unit that means the same in both. No x/y
coordinates: media stay siblings of the beat paragraphs and are placed by being dragged
between them, which is what keeps `attrs.beat` — and therefore the derived card — meaningful.

In the editor the two nodes are React node views (`console/editor/MediaNodeView.tsx`). Worth knowing
before editing it: TipTap's React renderer wraps a node view in an element of *its own*, and
that element is the one in the editor's flow, so it is the one that has to float — hence the
`attrs` option on `addNodeView()` rather than styling the component's own root. Dragging the
corner writes the width straight to that element's custom property and commits a single
attribute on release, so one gesture costs one undo step and one autosave rather than sixty.

## 3.4c Generated illustration: two frames, a proposed scene

Every draft gets two pictures, drawn in stage 5 by `pipeline/steps/illustrate.py` and stored
through the ordinary media store. A landscape **lead** goes into `original_content` as a normal
image node; a portrait **cover** lives only in `articles.generated_imagery` and is what the feed
tile shows. Two frames rather than one because every shape `tileRatio()` produces is 1:1 or
taller, so `object-cover` fits a landscape picture to a tile by discarding its sides. §1's fifth
rule survives through the pairing predicate described there.

**The two frames are not the same photograph.** A seed initialises latent noise shaped like the
frame, so one prompt at two sizes is two compositions. From 2026-09-30 to 2026-12-25
the tile was instead cropped out of the lead, which costs one render instead of two and keeps
the middle half of a picture composed for another shape. At $0.003 a render the second picture
is worth it, and the crop mode was removed. A local FLUX provider (mflux,
4-bit) was measured on the target 16 GB M2 Pro and not built: 198 s and 18.4 GB of peak GPU
memory for one 1216×832 image.

**Either frame can be redrawn on its own**, and the same argument is what licenses it. A
reviewer can like the picture in the prose and not the one on the tile; the two are seen in
different places and judged separately, so `POST /console/articles/{id}/illustration` takes a
`frames` list and draws only what was asked for, keeping the rest from the article's current
record. Nothing is written back until every requested frame has been drawn and stored — a cover
saved beside a lead that then failed is the one state `derive_card` cannot reason about.

The cost of that freedom is that provenance had to move off the pair and onto the frames.
`GeneratedImage` carries its own `prompt`, `negative_prompt`, `model` and `seed`; `Illustration`
is now just `lead` + `cover`. After a one-frame redraw the two genuinely come from two prompts,
and a single shared field would be a true record of one picture and a false record of the other
— which is worse than none, because it still answers when asked. Rows written before the split
keep their top-level fields and a `model_validator` pushes them down onto both frames on read,
so no migration is needed and no history is discarded; a frame's own value always wins.

**A generated picture can read as a claim, and the reviewer is who stops it.** An
illustration of someone visibly healthier beside a supplement asserts efficacy no citation backs; a clinic or a lab bench borrows
authority the article has not earned; a before-and-after pair states a result outright. None
needs a caption to be read as an argument, and an image is the register readers scrutinise least.

**Until 2026-12-25 code prevented it, by keeping every model away from the prompt.** It was
assembled from fixed vocabularies, with a seed choosing among 5,184 combinations. No two prompts
matched and the feed still read as one picture: 7 of the 10 pictures were pills, powder or a
jar, because a product type had four scenes, each run chose blind to the rest of the feed, and
keyword routing got the subject wrong (a published sleep article shows a man on a yoga mat;
"matcha" matched `mat` and drew a device). More vocabulary would have been more of the same.

**So a light model now proposes the scene, and code decides whether it may be drawn.** The
argument against a second model call was ungrounded generation, one layer down and unvalidated.
Checked, it is a different trade: the model never sees the headline or the verdict, every scene
passes `imagery/prompt.py::refusal` before anything is billed, and a reviewer approves the
result. `refusal` bans text (but for a package's label, which is optional and
names the type of product), brands and jewellery, and nothing else, by the owner's decision (2026-12-25):
clinics, results, charts, screens, pills and people were on its first list and were taken off.
So a scene that implies a result, or shows the wrong thing, is the reviewer's to catch.

The palette is no longer locked either. It made the feed one publication, and at tile size it
made it one photograph; a background colour chosen to differ from its neighbours is most of what
makes a grid of tiles look varied.

**Failure is never fatal.** A picture is decorative and an article without one is publishable:
the feed draws a typographic tile. Each call is retried three times, and then the desk asks the
reviewer for a picture of their own, which the server crops to both shapes. `IllustrateStage`
catches everything and records a `cause` in `pipeline_stage_runs.metrics`. This is the deliberate inverse of §4's throttle rule, and the
difference is visibility: recall lost to a 429 produces a more cautious verdict that reads as a
correct answer, whereas a missing picture is on the reviewer's next screen. Fail on the
degradations nobody can see.

**The renders' cost is out of the ledger**, with embeddings and for a stronger reason: an image
is billed per render and `pipeline_stage_runs` prices four token columns. The scene call is
ordinary tokens and is recorded.

A reviewer who dislikes a picture can edit or delete it in the editor like any other image,
replace it with their own (**Upload picture**), describe the one they want (**Describe
picture**, which sends their words as `prompt`), or redraw it from a new scene through
`POST /console/articles/{id}/illustration`. Four controls sit on that one route, each placed
where its effect is visible. **Regenerate picture** and **…and the tile** are in the editor
toolbar, beside Image, because that is where the article's own picture is. **Redraw tile** is in
the *Show draft* overlay, because the tile is only visible there — a button that spends money
and changes nothing on screen is a button reviewers press twice. The overlay offers it only when
the tile is actually showing a generated cover; with the pairing broken by a reviewer's own
picture, a redraw would succeed, bill a render and change nothing.

That route is the only console action that bills an external provider per press, so it sits
behind `security/spend_throttle.py` — a per-reviewer budget that rejects with `Retry-After`
rather than sleeping, checked before the render for the same reason the login throttle is
checked before the Argon2 hash. **It counts renders, not presses** (24 per ten minutes), so a
one-frame redraw costs half a two-frame one; charging the cheaper action at the expensive
action's rate is the wrong incentive on the one control that exists to stop needless spending.
**Upload picture** is the free one: `POST /console/articles/{id}/illustration/upload`.
