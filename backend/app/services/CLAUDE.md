# Services: accounts, feed, card, media

Accounts, feed ordering, subjects, card derivation, and the media store.

Loaded when you work under this directory; the root [CLAUDE.md](../../../CLAUDE.md) (commands, invariants, map) still applies. The reasoning behind the design is in [docs/design/03a-frontend-auth-pipeline.md](../../../docs/design/03a-frontend-auth-pipeline.md) §3.2 and [03b-article-body-and-media.md](../../../docs/design/03b-article-body-and-media.md).

## Accounts

**Two accounts, two tables, two tokens.** `users` is the reviewer roster and
`articles.reviewed_by` is a foreign key into it, so a row there is a claim about who is
answerable for a published article. `readers` are self-service. One table with a role column
would put a correctly-set enum between a public signup and the review queue; two tables make
that unrepresentable. The tokens carry a `typ` claim (`reviewer` / `reader`) checked in
`security/auth.py::_decode` (behind `decode_reviewer_token` and `decode_reader_token`) **before** the account lookup, so a reader token presented to the
console is rejected as malformed rather than merely failing to resolve — the separation
survives a future change to either query. `lib/api/client.ts` picks which token to send from
the path, never from the caller.

**Sign in with Google (2026-12-07)** is `POST /api/readers/google` with Google's ID token,
checked in `security/google.py` (signature against Google's keys, `aud` = `GOOGLE_CLIENT_ID`,
issuer, expiry, `sub`, `email_verified`). `ReaderService.from_google` matches
`readers.google_sub` (Google's permanent account id) first, then the email, else creates
the reader. A Google-created reader gets a random password nobody knows, so the session's `pwd`
fingerprint and every password rule work unchanged, and "Forgot your password?" can still give
them one. An **existing** account found by email is linked only when Google is the authority for
the address (Gmail, or a Workspace `hd` claim) and it has no other `google_sub`; any other
address on a Google account was verified once and may since belong to someone else, so it gets
a 409 "sign in with your password". Matching on `sub` first is what lets such a reader, created
by Google, sign in a second time: keyed on email alone, that rule refused them. That is no wider than the password reset, which already hands an account to
whoever reads its inbox. A Google outage (keys unreachable) is a logged 503, never a 401.
Unset `GOOGLE_CLIENT_ID` switches the whole thing off.

## Feed and subjects

**A reader account orders the feed; it never narrows it.** `FeedService.page` gains a leading
sort tier — how well an article fits what the reader picked — and the rest of the
feed follows below. Filtering instead would let an account quietly shrink the world, and it
would make every *unclassified* article (`subject IS NULL`) invisible to anyone who
picked something. The cost is that the tiered sort cannot use `articles_feed_idx`; the tier is
therefore skipped entirely for a reader who picked nothing, which is every anonymous request.
Free-text search is `GET /feed?q=`, server-side over every published article's approved text
(`0001_initial.sql`, DESIGN.md §3.1): full text first, a trigram typo fallback only when that finds
nothing, labelled `match: "similar"`. The tsvector is built by the SQL function
`article_search_document`, called by `approve()` and by the migration's backfill — never in
Python, so the two cannot index differently. `_TYPO_TITLE` in `services/feed.py` must match
`articles_title_trgm_idx`'s expression exactly or the index goes unused.

**`subject` is reviewer-set and stays optional.** It is the product's one chromatic axis and
it cannot be derived: `product` is free text, and guessing would put a confident colour on an
unchecked classification. `PATCH /console/articles/{id}/subject` is deliberately separate from
the content autosave and legal *after* publication, because it drives a colour and a browse
listing rather than a word the reader was shown. An unclassified article renders in ink and
sits under "Everything" — the design's resting state, not a broken cell — so it must never
block publishing.

**Subjects are editorial categories, not kinds of object** (2026-10-01): Fitness,
Nutrition, Supplements, Sleep and recovery, Lifestyle, Preventive health, General health,
Wellness, Other. `other` is a reviewer's answer ("none of these fit") and is not `NULL`
(unclassified). They are the drawer's filter, words the quiz's areas can match on, and the tile hue, so a
new category is an enum value in `domain/enums.py`, a migration swapping the Postgres type,
and a hue in both themes of `youth.css` plus `tailwind.config.ts` and `subject.ts`. They no
longer choose the generated picture's props: `imagery/prompt.py` keeps its own `Motif`, and
`_SUBJECT_MOTIFS` maps only Supplements and Nutrition onto it.

## Onboarding taxonomy

**The Personal Configuration quiz is rows in `taxonomy_items`** (`0003_onboarding.sql`,
2026-12-25): topics, subtopics, goals and trends, each with a label, order, on/off switch and an
optional picture; the questions and limits are `STEPS` in `services/onboarding.py`. Steps 1-3 depend on each other (`parent_id`, then `goal_taxonomy_map`: a link
to a topic offers the goal, a link to a subtopic moves it up); trends are the same list for
everyone. Switch an item off, never delete it. The seed never overwrites an edited row.
`metadata.match` is the words the feed compares an article's title, product, ingredients, claims
and summary with. Measured on the 38 dev articles (2 published, the rest drafts): all but the tooth-decay one matched a sensible topic, but the words were written with
those titles in view and skincare had no article to test. Oxidative stress is excluded from Stress.
**Postgres compares stems**: a bare "aging" matched "adults aged 50", "cycling" matched "menstrual
cycle". Use a phrase for such words (`test_match_words_survive_stemming`).
**An option's picture is in the media store**, so `scripts.prune_media` counts
`taxonomy_items.image` as a reference; without that it deleted them after its grace period.


**What a reader picked orders the feed** (`feed.py::_preference_score`, 2026-12-25), replacing
`readers.interests`: 0003 copied those into selections, no code reads or writes the column, and the
next migration after the merge should drop it (kept for now so older checkouts still run; the data
export no longer includes it). Score = best topic or subtopic match (1.0 / 2.0) + best trend match (1.5, fading to
half over 30 days from the pick and staying there, since the reader still sees it ticked), times 1.25 when the claims fit a picked goal. Best, not sum, so related
picks do not add up; a goal alone never matches. Weights are settings (`FEED_*`), multiplied by the
row's own `weight`. Four things to keep:
- **It never reads `verdict` or `evidence_grade`** (`test_feed_preferences.py` checks the SQL),
  and nothing in `evidence/` or `pipeline/` reads preferences.
- Scores are whole numbers and the cursor carries the moment page one was scored at; with
  fading trends, scoring each page at its own time would move cards between pages.
- The score is worked out in a subquery with `OFFSET 0`, so the cursor's filter reuses it: page two
  took 66 ms against page one's 37 at 3,000 articles, 38 now (plain feed: 1 ms).
- Saving again must not touch an unchanged row: `updated_at` is where a trend fades from.
- `onboarding_version` is "asked" (finished or skipped), `onboarding_completed_at` is "finished".
  Raising `ONBOARDING_VERSION` asks every reader again. `implicit_behavior` is written by nothing
  (the privacy page says we do not guess interests) and nothing handles it: code that starts
  writing it must teach `submit` and `selections` not to treat a guess as an answer.
- **`selections` must return only what `submit` accepts**, or a reader cannot save an untouched
  form: a goal left without its area is dropped.
- **Saving replaces every stored answer, switched-off options included** (2026-12-25). They used to
  survive, so "Clear my answers" kept hidden ones, and they ordered the feed again once switched on.
  The cost: an edit made while an option is off forgets that pick; no edit, and it returns.

Option pictures: `python -m scripts.import_option_images <folder>`, files named `<type>-<slug>`,
stored as 800x600 WebP.

## Card picture and the generated cover

**The feed tile's picture is derived, like its headline and excerpt.** `derive_card()` takes
the first `image` node from the approved body into `articles.card_image` at publish time, so a
tile cannot show a picture the article does not contain. `youtube` nodes are excluded on
purpose: a video thumbnail lives on a third-party host, and deriving one would put a YouTube
request on every feed render — the same tracking the article page's click-to-load facade
exists to avoid. `NULL` is the normal case and the feed draws a typographic tile.

**The one picture not literally in the body is the generated cover, and a pairing rule is what
keeps the rule above true.** `ILLUSTRATE` draws two frames from one prompt with one seed — a
landscape `lead`, written into `original_content` as an ordinary image node, and a portrait
`cover` for the feed tile, which lives only in `articles.generated_imagery` (the tile shapes in
`tileRatio()` are all 1:1 or taller, so `object-cover` on a landscape lead throws its sides
away). `derive_card` reaches for the cover **only while `lead.src` is still the document's first
image**. Replace that picture, delete it, or put another above it and the pairing breaks and the
card falls back to ordinary derivation. It fails toward "no cover", never "wrong cover".

Be precise about what the pairing buys, because two stronger claims are **false**. The frames
are *not* one photograph at two aspect ratios: measured 2026-08-24, the same prompt and seed at
two sizes give visibly different compositions, and the provider `auto` resolves to (`nscale`)
ignores the seed entirely, so even two identical requests differ. And they are no longer even
guaranteed to come from one *generation* — `POST /console/articles/{id}/illustration` takes a
`frames` list, so a reviewer can redraw either alone. What the rule still guarantees is the part
worth having: the tile's picture was drawn for this article under the same locked claim-free
prompt builder, and is discarded the moment the article stops carrying its partner. Neither
frame asserts anything, so neither can assert what the other does not — which is exactly why
redrawing one and not the other is safe. If they ever need to be provably the same photograph,
set `IMAGE_COVER_MODE=crop` — **the default since 2026-09-30**. It renders the landscape
lead once and centre-crops the 3:4 cover out of it (`imagery/encode.py::crop_to_ratio`). That
is one billed render instead of two, and in that mode everything above about differing
compositions stops being true. A Regenerate press in crop mode always redraws both frames and
counts as one render against `REGENERATE_BUDGET`. That predicate is also where the cover gets
its `MEDIA_SRC_RE` check: it is not in the document, so
`assert_media_is_ours` — which walks the document — never sees it.

**Because either frame can be redrawn alone, provenance lives on the frame, not the pair.**
`GeneratedImage` carries its own `prompt`, `negative_prompt`, `model` and `seed`; `Illustration`
is just `lead` + `cover`. They were shared fields while drawing either meant drawing both, and
after a one-frame redraw a shared prompt would be a true record of one picture and a false one
of the other — which is worse than no record, because it still answers when asked. Rows written
before the move keep their top-level fields; `Illustration`'s `model_validator` pushes them down
onto both frames on read, so nothing is lost and nothing has to be migrated. A frame's own value
always wins. Two consequences worth knowing: `IllustrateStage` reads `illustration.lead.prompt`
for its metrics (identical to the cover's on that path, one call and one seed), and the console's
spend budget counts **renders, not presses** — `REGENERATE_BUDGET` is 24 per ten minutes, the
same ceiling as the 12 two-render presses it replaced. A one-frame redraw on an article with no
imagery at all is a **409**, not a quiet upgrade to both: there is no other frame to keep, and
billing two renders to someone who asked for one is the mistake the budget exists to prevent.

## Media store

- **Image bytes live in Postgres, in `media_objects` — there is no `MEDIA_ROOT`.** They were
  on local disk until that turned out to be the one piece of published state a database backup
  did not cover: images generated by a host-venv run were served as 404s the moment the stack
  moved into containers, because the compose volume was its own storage and had never seen
  `backend/var/media`. Every path in `articles.generated_imagery` pointed at a file the API
  could not reach. One store, one backup, one restore. That directory and the one-time
  `import_media` script that emptied it are both gone — nothing reads or writes local disk.
  - **The URL did not change.** `/api/media/<2 hex>/<62 hex>.<ext>` is still what a document
    holds and what `MEDIA_SRC_RE` matches, so no stored JSON was rewritten. The two-character
    shard is now decorative — there is no directory — and stays because rewriting stored
    documents to drop a slash would be a migration with nothing to gain.
  - **A column on `articles` cannot work**, and the `media_objects` section of
    `migrations/0001_initial.sql` records why: ILLUSTRATE stores pictures at stage 5 and the article row is not created until
    PERSIST at stage 7, uploads are deliberately not article-scoped, and content addressing
    dedups across articles. Keyed by digest, related to nothing.
  - `store_image` is now `async` and takes a **session, not a path**, and **does not commit** —
    so ILLUSTRATE's pictures land with the orchestrator's stage commit and roll back with a
    failed stage, instead of surviving on disk as orphans. `prepare_image` is the pure half
    (sniff, digest, path) and is what `test_media.py` exercises without a database; the INSERT
    is covered in `test_db_invariants.py`.
  - `services/media.py` still decides what a file is from its first bytes (never the filename
    or Content-Type) and **SVG is still refused** — it is a script host, and this is served
    from the app's own origin. A document may only reference media the store wrote; checked on
    autosave *and* again in `ReviewService.approve()`. Do not relax either check to make a
    paste work. `media.py::image_node` builds the node the pipeline writes and
    `tests/unit/test_media.py` pins that `assert_media_is_ours` accepts it, because a writer and a
    checker that disagree produce an article whose *first* autosave is refused.
  - `store_image` still has **no size gate**: the upload route enforces `MEDIA_MAX_BYTES`, and
    a generated image never passes through it, so `services/illustration.py` is the only
    ceiling on that path.
  - Serving is `api/public/media.py`, not `StaticFiles`. It answers **404 for every miss** —
    malformed path, unknown digest, wrong extension — because a 422 on one and a 404 on
    another tells a prober which half was wrong. It also fixed a live bug in passing: on a
    stock Python install `.webp` is absent from the `mimetypes` table, so every generated
    illustration was served as `application/octet-stream`, and only browser sniffing in
    `<img>` kept it rendering.
