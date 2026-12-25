# Frontend

Vite SPA: public site and review desk.

Loaded when you work under this directory; the root [CLAUDE.md](../CLAUDE.md) (commands, invariants, map) still applies. The reasoning behind the design is in [docs/design/03a-frontend-auth-pipeline.md](../docs/design/03a-frontend-auth-pipeline.md) §3.1 and [03c-models-cost-visual.md](../docs/design/03c-models-cost-visual.md) §3.8.

## Theme

**The theme is `styles/youth.css`; `styles/design-system.css` is vendored and read-only.**
The second is Modernist, copied from the Claude Design project — retune it *there* and re-copy,
because hand-edits are lost on the next sync and that project is what the readme and the
component pages render from. `youth.css` declares the `--ew-*` tokens components speak and
re-points Modernist's `--color-*` roles at them, so the focus ring and `::selection` follow the
active theme. Every Tailwind value resolves to a custom property: a hex in a component is a bug,
because it cannot follow the theme and is invisible to anyone retuning the system. Two
deliberate exceptions, both because the surface underneath is a photograph nobody controls —
feed-tile text and `.ew-tile-scrim` are fixed white on fixed dark, and the verdict *mark* is
dropped on an image tile because ink is invisible on a scrim and a white version would be a
second mark meaning the same thing. `features/console/controls.ts` carries the same pill-and-
rounded-field shapes as the public side, on purpose: a reviewer crossing between the two
surfaces should not have to relearn what a button looks like, and that file's own rule is that
those three controls staying consistent is a safety property.

## Structure and route groups

**Frontend is a Vite SPA shaped for a cheap Next.js port.** Keep all data access in
`src/lib/api/*` framework-agnostic (plain fetch + typed contracts), keep `src/routes/`
mirroring a Next `app/` tree one-for-one, and keep `window` out of render paths above the
route level.

**`VITE_API_BASE`** (build time, 2026-12-20) points `lib/api/client.ts` at another origin's
`/api`: the serverless deployment's API Gateway, called directly so the rate limits see each
visitor's address (see [infra/terraform/README.md](../infra/terraform/README.md)). Unset, it is
the site's own `/api`, as everywhere else. Image and share URLs stay site-relative.

**Two route groups that share only `App.tsx`.** The public site (`/`, `/a/:slug`, `/about`,
`/forgot-password`, `/you`, `/contact`, `/privacy`, `/terms`, `/accessibility`) renders under `PublicLayout` — site bar, category drawer, mobile
tab bar. There is no sign-in page (2026-12-07) and no sign-up page (2026-12-25): signing in, creating
an account (`features/reader/SignupForm.tsx`) and asking for a reset link are
the one `LoginPopup`, opened with `useLoginPopup()`. Sign-up asks for no interests:
the onboarding quiz opens right after it, on whatever page the reader was on. `/forgot-password` is only where the
reset email's `?token=` link lands; the backend builds that URL, so the path must stay.
`/signin` and `/join` survive only as `PopupRedirect` (old bookmarks, saved logins): the feed with the
popup open. The popup is a native `<dialog>`; a backdrop click closes it only when the pointer
also went *down* on the backdrop, because a drag out of a field lands on the dialog too and
lost the typed password. Google's button needs `accounts.google.com/gsi/` in the production
CSP (`ops/Caddyfile`, script/style/connect/frame); without it the button fails only in
production, and the browser tests replace that script (`e2e/fixtures.ts`), so they never load it. The review desk is at **`/review`**, is lazy-loaded, and renders `ReviewHeader`
instead. Nothing public links to it. That is chrome and discoverability, *not* access control:
a URL is not a secret, and what actually keeps readers out is `RequireAuth` plus the
router-level bearer check on every `/api/console/*` route. Public routes must never import
from `features/console`, and the desk must never render public chrome.

**The desk's "Show draft" preview imports the other way, on purpose.** `FeedPreview.tsx`
renders the *real* `features/feed/ArticleCard` among real published tiles at the feed's own
200px measure (`MasonryFeed`'s `columnWidth`), fed by `GET /console/articles/{id}/card` — which
runs the *same* `derive_card()` `approve()` runs. Both halves are deliberate: a console-local
tile clone, or a TypeScript port of `derive_card`, would be a second definition free to drift,
and a preview that drifts from what publishes is worse than none because it is reassuring
rather than useful. Console → feed is the permitted direction; the reverse is what the boundary
forbids. Every tile in the overlay is `inert` — `ArticleCard` renders a live Save button and
links to `/a/:slug`, which 404s until publication. The button flushes autosave before opening,
for the same reason Approve does.

**The review desk's "Need to be checked" tab is derived in the browser** (`features/console/
checks.ts`, rendered by `WhyItFailed.tsx`): the evaluation's per-case failure list, rebuilt from
what a live draft carries — validation report, source stances, and each cited sentence beside
its sources' abstracts (`ReviewSourceOut.abstract`, the only API addition). Retrieval precision
and the judge's hallucination call stay eval-only: they need a gold list and a model call per
sentence. Four things to keep: `article_sources` is one row per paper **per claim**, so checks
count *handles*, not rows; the "Not in the cited source" hint is a word match (numbers as whole
tokens, topic words by 5-letter stem, a stoplist for "found"/"after") — a pointer for the
eye, never a verdict; the "fixed" ticks are session-only reviewer bookkeeping keyed by sentence
text, so both tabs stay mounted (`hidden`) to keep them; and a new Tailwind colour token needs
`docker compose restart web`, because Vite does not reload `tailwind.config.ts`.
Failed-check text is `text-danger-ink` (`--ew-danger-ink`), the one red in the theme.

**The review screen has three shapes, by status** (2026-11-11). *Pending*: `MetaEditor`
makes the headline, summary and verdict editable (each saves on blur through `PATCH /meta`;
verdict chips above the evidence ceiling are disabled), with the usual Publish/Reject block.
*Published*: the editor autosaves to the article's **correction draft** (`saveCorrection`,
passed to `useAutosave` as its save target), and `PublishedDecision` replaces the decision
block with Publish correction (note required, shown to readers) and Withdraw (reason
required). *Withdrawn*: read the reason at the top. Retractions show in three places: a flag on
the queue row, a banner on the draft, and a mark on the source row; Publish asks first when a
cited source is retracted. `errors.ts::describeError` is the one place a server `detail` is
turned into words.

**Page titles, 404 and the error boundary** (2026-11-11). `lib/usePageMeta.ts` sets the tab
title and description per route (every page used to share one). `routes/not-found.tsx` is the
`*` route inside `PublicLayout`, and `shell/ErrorBoundary.tsx` wraps the routes. The theme
script is `public/theme.js`, not inline, so the production CSP can refuse inline scripts. The
desk also has `/review/account` (change a known password), `/review/reset` ("Forgot your
password?" on the sign-in page: email a link, then choose a new one), a worker status line and a
reader-messages panel (`DeskStatus.tsx`).

**The home hero** (2026-11-12). `public/media/hero-poster.jpg` is the video's exact first
frame, shown until the video plays; **regenerate it whenever `hero.mp4` changes**, or the page
opens on a picture from a different video: `swift ops/first_frame.swift
frontend/public/media/hero.mp4 frontend/public/media/hero-poster.jpg 0.72` (macOS's own
AVFoundation; no ffmpeg needed). The headline sits on `.ew-hero-scrim`, a soft dark pool behind
the text only, at 90% opacity: 3.8:1 over the brightest frame, where it was 2.6:1.

**The byline is the approving reviewer's name** ("Checked and approved by …",
`ArticleOut.reviewer_name` from `users.display_name`), never an email; `scripts.seed_admin`
refuses a blank name or one containing `@`. It replaced "Written by You.th Medical Team", which
claimed medical authorship nobody had.

**Quality gates** (2026-12-06, `e2e/quality.spec.ts`, runs with `npm run test:e2e`). Three
measured promises about the public pages. *Tap targets*: every control is at least 24×24 px
on the phone project (WCAG 2.2 AA 2.5.8; links in running text exempt); the report lists
what is under 44 px as an annotation, not a failure — the pills are 36–40 px by design. The
tap area counts an absolutely placed `::after` (how the header's menu, avatar and theme
icons, the hero's pause button and the password eye reach ~44 px without looking bigger)
and a checkbox is measured by its `<label>`. The footer links were 18 px tall; they are 44 px
rows now. *axe*: no WCAG AA violation on eight public pages, the open sign-in popup and the onboarding quiz in **both themes** — the
`/accessibility` statement promises AA contrast in light and dark, and axe found the dark
`--ew-ink-3` at 4.44:1 on a feed tile (now `#9c958e`, 4.7:1). Retuning `youth.css` is what
this catches. *Script weight*: `/` loads under 650 KB of JavaScript (measured 436,563 bytes;
about 1.5×), so a public import that drags in the editor fails here. Tried and dropped the
same day: a `manualChunks` split of TipTap/ProseMirror — Rollup moved React into that chunk
(`@tiptap/react` imports it) and the public `index.html` began modulepreloading the editor.

## Navigation

**The browse drawer offers subject only.** It listed the four verdicts for a while and they
were removed deliberately: a standing menu of Supported / Mixed / Weak / No evidence is a
scoreboard, and offering it as a primary way into the feed invites browsing by score rather
than by subject — the framing the content rules exist to avoid. `?verdict=` is still a real
narrowing and still works from a shared link; the navigation just does not propose it.

**The tab bar is icons only** (2026-12-10): home, categories, saved and profile, drawn in
`features/shell/TabIcons.tsx` from the owner's comps, stroked in `currentColor` so they follow the
theme; each tab's name is its `aria-label`. The tile's Save button uses the same `SavedIcon`
(it was lucide's heart).

**Phones get no header nav** (below `sm`): About and Sign in are hidden there, so the tab
bar's last tab is **Sign in** for a guest (You when signed in), and search is a 36px button
that opens across the bar on focus (`SEARCH_FORM`). **The contact page is the general form
only; "Suggest a topic" lives on `/you`**, for signed-in readers (the API refuses it signed
out). The review desk's bar keeps the mark centred below `sm`, with a smaller mark and the tag
wrapped to two lines, and drops the reviewer's name and the public-feed link (`WIDE_ONLY`).

## Onboarding quiz

**`features/onboarding/`** (2026-12-25): four steps in a dialog, all content from
`GET /api/onboarding/config`; never write an option, limit or question into the frontend.
`OnboardingProvider` (inside `PublicLayout`) decides when, `Quiz.tsx` draws, `rules.ts` holds the
rules without React. The profile's "Edit preferences" opens the same window.
- **It opens from `reader.onboardingRequired`, not from the sign-up form**, so a Google sign-up, a
  refresh and another device all get it. Not over the pages in `NOT_OVER`, and only once the
  questions have loaded: a failed load shows nothing and blocks nothing.
- **Skip is an answer, close is "later".** Skip is saved on the account; close (or Escape) keeps the
  draft and the quiz returns on the next page load. A click outside does nothing.
- **The draft (`youth.onboarding.draft`) can reveal health interests**: first run only, tied to the
  reader's id, removed when a loaded account no longer needs the quiz (so finishing on a phone
  clears the laptop) and in `forgetToken()`. The privacy page names the key.
- Steps 1-3 depend on each other, so answers are pruned on the way out (`prune`), never trimmed to
  a limit. "Clear my answers" is its own button because the quiz asks for at least one area,
  and it does not depend on `personalised`: a switched-off pick orders nothing but is still stored.
- **What the answers are for is said at sign-up, not in the quiz** (`SignupForm`, `GoogleNotice`):
  the notice at collection (Israeli PPL s.11, GDPR Art 13). Neither may lose that line.
- A group with no pictures at all drops the picture space; one missing picture leaves a plain tile.
- Never put `flex` or `grid` on a `<dialog>`: it shows the closed one.
- **`/quiz-preview` runs the quiz without an account and saves nothing** (`routes/quiz-preview.tsx`,
  `npm run dev` only: `App.tsx` drops it from the build). It draws `Quiz`, not `OnboardingProvider`,
  so it does not show when the quiz opens or what the answers do to the feed.
- `features/onboarding/quiz.ts` cannot exist beside `Quiz.tsx`: macOS ignores the case.

**Browser tests: `signUp()` skips the quiz, `signUpToQuiz()` leaves it open.** Each test sends its own
`X-Forwarded-For`, because sign-ups are limited to ten per address in five minutes.

## Editor block types

The TipTap editor and its custom nodes live in `features/console/editor/` (split out of
`console/` 2026-11-10); the review panels stay in `console/`.

**TipTap 3** (3.33.0 via Dependabot #16, pinned exactly; 3.x since 2026-11-12; 2.x carried a prototype-pollution
advisory in `mergeAttributes`, fixed from 3.30.4). Three v3 changes the type checker does not
see, each handled in `ArticleEditor.tsx` and each pinned by a browser test in
`e2e/review.spec.ts`: StarterKit 3 adds **Link, Underline and TrailingNode**, all switched off
(a link mark would store a pasted URL that neither the media check nor the renderer reads, and
the trailing node appended a paragraph on load that autosave wrote back as an edit);
`shouldRerenderOnTransaction` is **set to true**, because v3 stopped re-rendering per keystroke
and the toolbar reads `editor.isActive()` during render; and `setContent` takes
`{ emitUpdate: false }`, not `false`. History is now `undoRedo`. `@tiptap/pm` is a direct
dependency because `MediaNodes.ts` imports from it.

**A new block type has to be declared in the console editor's `StarterKit`, or it is silently
destroyed.** TipTap drops nodes its schema does not know: with `heading: false` the editor
parsed a sectioned draft, discarded every heading, and the first autosave wrote an
`edited_content` with the article flattened — nothing about the saved document otherwise wrong.
This is the same failure `BeatAttribute.ts` exists to prevent for `attrs.beat`. The public
renderer needs a case for it too (`ArticleContent.tsx`), or it falls through and renders as a
paragraph.

## Installable app (PWA)

**`vite-plugin-pwa` in `vite.config.ts`** (2026-12-10). `npm run build` writes
`manifest.webmanifest`, `sw.js` and `registerSW.js`; `npm run dev` (:5173, what `docker compose up`
runs) also serves the manifest and a dev worker (`devOptions`, written to the git-ignored `dev-dist/`),
so install is tried on :5173 with no separate preview. Three rules:
`injectRegister: "script"` keeps registration in a file, because the production CSP refuses inline
scripts; the worker precaches only the built js/css/html and **never caches `/api`**
(`navigateFallbackDenylist`), so the feed, sign-in and the desk are always live; icons are
`public/icons/` (2026-12-10: the wordmark's **"y"**, cut from `docs/brand/You.th logo.jpeg` (moved out of `public/` 2026-12-16, so it is no longer shipped) by
flood-filling the glyph; the tab favicon is transparent: `favicon.svg` embeds a dark-ink and a light-ink y and switches on `prefers-color-scheme` (the browser's theme, not the site toggle), with `favicon-48.png` for Safari, and the app icons sit on the light `--ew-bg`, #fffefa, since iOS paints a transparent icon black;
`maskable-512.png` has the y inside Android's safe zone). Chrome registers the worker;
the desktop app's built-in browser pane does not, so check it in real Chrome.
