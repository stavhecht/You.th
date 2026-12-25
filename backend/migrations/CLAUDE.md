# Migrations

Schema history and the squash rule. Loaded when you work under this directory; the root
[CLAUDE.md](../../CLAUDE.md) (commands, invariants, map) still applies.

Files: `0001_initial.sql`, `0003_onboarding.sql` (the Personal Configuration taxonomy, its
seed, readers' selections, and the old `readers.interests` copied into them; that column is
unused and the next migration should drop it). **0002 is `0002_throttle_state.sql` on the serverless branch; next is
0004.** The runner tracks files by name, so either merge order works. (2026-11-12: a two-step sign-in column was
added and withdrawn before the branch was ever pushed; both files were deleted and the next
renumbered, with `schema_migrations` in the dev and test databases edited to match. Do that
only before a migration has left your machine; after, write a new migration.)
**A new enum value needs a file of its own with no `BEGIN`**: Postgres refuses to use a value
in the transaction that added it, so anything that names the value (a CHECK, a default) goes
in the next file. Folded into a `CREATE TYPE` by a squash, the restriction no longer applies. Apply with
`python -m scripts.migrate` (asyncpg, no psql needed); `--status` shows what is applied. After a
new migration, also apply it to `youth_test` (see [backend/tests/CLAUDE.md](../tests/CLAUDE.md)).

## Squash history

0001 was squashed a seventh time on 2026-12-07, folding in 0002-0011: social listening,
product discovery and the `collection_runs` queue (with 0003-0006's added and dropped columns
and 0009's two new kinds), article withdrawal and corrections (`withdrawn`, 0007-0008), and
the reader's `email_verified_at` and `google_sub` (0010-0011). Verified by an exact
`pg_dump --schema-only` diff, columns, constraint names and enum order included, between a
database built from 0001-0011 and one built from the new file; the dev and test databases
already matched the old chain exactly. Their `schema_migrations` were collapsed to the one
row with the new checksum (`migrate --status`: 0 pending, 1 applied); a backup was taken
first. Nothing is deployed. **Any other checkout or database that applied 0002-0011** (other
branches, the `~/Downloads/you.th` copy) now fails `migrate` with "ALREADY APPLIED, but the
file has changed": rebuild that database, or collapse its `schema_migrations` the same way
after the same diff.

0001 was squashed a sixth time on 2026-11-03, folding in 0002-0008: editorial subject
categories, research categories, `article_sources.stance`, the trend search's tables, public
search (tsvector + pg_trgm), and 7 more write-only columns dropped. The dev and test databases
kept their data: `schema_migrations` was collapsed to the new checksum after a schema-only diff
against a database built from the file showed no change. (The fifth squash, 2026-09-30, COPIED
the data into a fresh database; its backup, `evidwell_backup_20260930`, was dropped on
2026-10-14.)

**Squashing is only free while every database holding the schema can be rebuilt or have its
history rewritten**; the file's header states that condition.
