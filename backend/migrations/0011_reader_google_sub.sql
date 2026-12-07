-- 0011: the Google account a reader signs in with, if any.
--
-- Google's `sub` claim: its permanent, never-reused id for the account. Matched
-- first on every Google sign-in. Without it the only key was the email, and a
-- reader Google created from an address Google does not own (not Gmail, not
-- Workspace) was refused the second time, because such an address may not be
-- linked to an existing account. NULL: never signed in with Google.

BEGIN;

ALTER TABLE readers ADD COLUMN google_sub TEXT UNIQUE;

COMMIT;
