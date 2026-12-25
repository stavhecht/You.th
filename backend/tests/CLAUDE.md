# Backend tests

What a green `pytest` does and does not prove.

Loaded when you work under this directory; the root [CLAUDE.md](../../CLAUDE.md) (commands, invariants, map) still applies.

## Layout

By what a test needs to run, not by app area (file prefixes already say the area):
`unit/` needs nothing, `db/` needs Postgres and skips without it, `e2e/` needs `youth_test`.
A new suite that opens a real connection goes in `db/` and gets a row in the table below.
(Split 2026-11-10 from a single `unitTest/` that held both, which is how two DB suites
went missing from this table.)

## Testing gotchas

**The twenty suites in `db/` skip silently when no database is reachable**, and they are the ones covering
guarantees a fake session cannot express — SQL semantics, transaction boundaries, and the
query planner. A green `pytest` with the DB down is a much weaker signal than it looks:

| Suite | What goes unverified when skipped |
|---|---|
| `test_db_invariants.py` | the CHECK constraint and the immutability trigger — invariants #1 and #4 — and SQL `NULL`, not JSON `null`, in the nullable JSON columns |
| `test_source_cache.py` | resolve-then-update, the `SAVEPOINT` retry, split-row reporting, re-embedding replacing stale chunks, a new chunk size counting as stale |
| `test_orchestrator_transactions.py` | per-stage commit, and persist+completion being atomic |
| `test_worker_claim.py` | the claim `UPDATE`, and `attempts` counted at claim time |
| `test_stale_recovery.py` | heartbeat sweep, requeue-vs-fail on a spent budget |
| `test_rerank_plan.py` | the `EXPLAIN` assertion that no approximate scan is chosen, and a paper scoring as its best chunk |
| `test_taxonomy.py` | the onboarding seed can run twice without reverting an edit, its parent and goal links, and that `prune_media` keeps option pictures |
| `test_reader_accounts.py` | the composite FK on `reader_saves`, the save-is-a-move primary key, and folder-name uniqueness |
| `test_discovery_db.py` | the one-live-proposal-per-substance index, the observation ledger's idempotence, the three decision CHECKs, the descriptor FK that forces the scan's write order, and `pipeline_runs.origin` defaulting |
| `test_shared_throttle.py` | the serverless deployment's Postgres throttles shared across instances, scope separation, idle-row pruning, and the worker's advisory lock (needs a database migrated through 0002) |
| `test_reader_privacy.py` | account export and erasure reaching exactly the caller's rows (the folder/save cascade), the password re-check and its throttle on `DELETE /readers/me`, and `privacy_request` erasing by address |
| `test_feed_search.py` | `approve()` indexing the *edited* body through `article_search_document`, drafts never answering a search, citation markers and `topic` staying out of the index, and the typo fallback answering only when full text found nothing and the query used no `-word` |
| `test_research_db.py` | the research candidates' three decision CHECKs, single-flight (the check *and* the `research_runs_one_active` index), the worker's claim, checkpoint upserts by primary key, topic resolution and observation upserts being idempotent, history pruning keeping referenced topics, YouTube items stripped from runs over 28 days old, and feed state storing SQL `NULL` (it deletes the rows it commits) |
| `test_review_locking.py` | `approve`, `save_edits` and `reject` locking the article row, so an autosave racing Approve cannot write unapproved text onto a published article |
| `test_social_db.py` | social listening and product discovery (see below) |
| `test_article_lifecycle.py` | withdrawal leaving every public surface, the withdrawn-needs-a-reason CHECK, a correction draft never reaching readers until published, `set_meta` keeping the model's values and refusing a verdict above the ceiling |
| `test_promote_locking.py` | two presses of Generate draft queueing one run, on the MeSH and research desks (its rows are committed) |
| `test_reviewer_account.py` | a password change signing out the old session, the wrong-current-password refusal, a forgotten password reset from the emailed link (captured, never sent; single use; signs out old sessions), the same answer for an unknown address, a reader's reset link refused, and a token with no `typ` refused |
| `test_email_verification.py` | signup mailing a link (captured, never sent), the link confirming only the address it names, and topic suggestions refused until then |
| `test_seo.py` | the sitemap and share page showing published articles only, HTML escaping on the share page, and the one-minute cache headers on anonymous reads |
| `test_retraction_sweep.py` | the weekly sweep marking the source and flagging the citing article, and a dry run writing nothing (with a fake bibliographic source) |

**pytest runs on its own database, `youth_pytest`, never the dev one** (2026-12-25).
`tests/conftest.py` points `DATABASE_URL` at it, so both the suites and any app a test builds
use it, and creates and migrates it at the start of each run; there is no setup step. Export
`TEST_DATABASE_URL` to use another, which two runs at the same time need, or they deadlock on
each other's TRUNCATEs; its name must contain `test`, or pytest refuses to start. Before this, 16 suites ran on the dev database: they
stripped real old research runs, could claim a real queued run, and their deliberate
constraint failures were nearly all of the 537 errors in the dev Postgres log. If you edit a
migration it has already applied, the run stops and says so: drop `youth_pytest`.
`test_discovery_db.py` still uses synthetic descriptor UIs (`D9999xx`), so it also passes on a
populated database. `test_worker_claim.py` and `test_stale_recovery.py` skip when the queue is
non-empty, which now takes a row left behind by an interrupted run.

**Stop llama-server before the browser tests** (`llama-server/manage.sh stop`). With its ~8 GB
wired and swap full, `npm run test:e2e` took 31-38 minutes with 2-3 random timeouts; stopped, all
23 passed in 21 s (2026-11-05). A timeout there is memory until proven otherwise.

**A browser test that changes data waits for the response, not for a button state**
(2026-11-12). The publish test waited for "Publishing…" to vanish, which passed before it ever
appeared, and its `page.goto` then aborted the `approve` request: 4 CI failures on PRs that
could not have caused them. It now awaits `page.waitForResponse`. Same day: a locator that
can match a transient second element (the guest page's "Create an account" during the
redirect after deleting an account) fails at once on strict mode, so scope it (`getByRole("banner")`).

**`tests/e2e/` runs the whole product against its own database, `youth_test`**, never
the dev one: a topic queued over HTTP, generated by the real worker and orchestrator (only
the models, paper search and embedder are faked, in `tests/e2e/support.py`), reviewed and
approved over HTTP, then read, searched and saved by a reader. Separate for two reasons:
each test starts from truncated tables, and a run queued in the dev database would be
claimed by the docker worker within five seconds and generated with the real model. The
fixture refuses to truncate any database whose name does not end in `_test`. Create it
once: `CREATE DATABASE youth_test`, then `DATABASE_URL=…/youth_test python -m
scripts.migrate` (and again after every new migration). Skipped when absent; point
elsewhere with `E2E_DATABASE_URL`. The browser tests run `tests/e2e/browser_app.py`, the real app
with Google's token check replaced; `frontend/e2e/fixtures.ts` replaces Google's script. The e2e engine uses `NullPool` because `TestClient`
runs the app on its own event loop. Its fake abstracts must stay over RANK's
`MIN_ABSTRACT_CHARS` (200), or every paper is filtered and the run silently becomes a
`no_evidence` draft. `test_onboarding_api.py` covers the onboarding quiz and the feed order it
gives; it switches seeded options off and must switch them back on, since the truncate skips
the taxonomy.

**`tests/conftest.py` sets `DISCOVERY_SCAN_ENABLED=false`**: every `TestClient(create_app())`
runs the lifespan, whose scheduler ticks at once, so with the ledger's last scan over a
day old each API test started a real PubMed scan against the dev database.
It sets **`COLLECTION_SCHEDULE_ENABLED=false`** for the same reason: the collection scheduler
would queue social and product runs in the dev database.

**`test_social_db.py` truncates the social/product tables around each test**, because the
daily and weekly runs read *whole* tables. A test that inserts a
reviewer must remove `social_candidates` first: deleting a user SET-NULLs `decided_by`, which
the decided-has-reviewer CHECK refuses.

**The end-to-end truncate skips `taxonomy_items` and `goal_taxonomy_map`**: the migration seeds
them, so emptying them would leave every later test without a quiz. A checkout from before this
rule still empties them, and `migrate` will not seed twice: run the seed half of
`0003_onboarding.sql` again, or give each branch its own `*_test` database.

The remaining suites use `FakeSession` from `tests/conftest.py` and need no database.
`asyncio_mode = "auto"`, so async tests need no decorator.
