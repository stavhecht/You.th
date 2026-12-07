/**
 * "Choose your feed" - sign up. Signing in is the popup (`LoginPopup`), not a
 * page. The interests are picked *before* the account exists and posted with it, so the
 * first feed a new reader sees is already ordered around what they asked for,
 * which is the only thing that makes picking them feel like it did anything.
 *
 * The panel on the right says what an account does, in three claims that are
 * all literally true of the implementation: interests reorder the feed
 * (`FeedService.page`), folders persist server-side (`reader_folders`), and the
 * newsletter is a stored opt-in. Nothing here promises a notification, because
 * nothing sends one.
 */

import { usePageMeta } from "@/lib/usePageMeta";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { SUBJECTS, SUBJECT_LABELS } from "@/features/evidence/subject";
import { useReader } from "@/features/reader/auth";
import { PasswordChecklist, RevealToggle } from "@/features/reader/PasswordParts";
import { useLoginPopup } from "@/features/shell/LoginPopup";
import { useToast } from "@/features/shell/toast";
import {
  CHECKBOX,
  CHECKBOX_LABEL,
  CHECKBOX_ROW,
  CHIP_ROW,
  COLLECTION_NOTICE,
  FIELD,
  FIELD_LABEL,
  FORM_ERROR,
  FORM_GRID,
  FORM_NOTE,
  PAGE_BACK_LINK,
  PAGE_KICKER,
  PAGE_STANDFIRST,
  PAGE_TITLE,
  PANEL,
  PANEL_DIVIDER,
  PANEL_ITEM_BODY,
  PANEL_ITEM_TITLE,
  PANEL_LABEL,
  PANEL_LIST,
  SPLIT,
  SUBMIT_BUTTON,
  WIDE_PAGE,
  chip,
} from "@/features/shell/pageStyles";
import { ApiError } from "@/lib/api/client";
import { EMAIL_HINT, isEmail } from "@/lib/email";
import { passwordProblem } from "@/lib/password";
import type { Subject } from "@/types/api";

// A small indent, so each title sits slightly inside the field's left edge.
const INPUT_LABEL = `${FIELD_LABEL} pl-2`;

const WHAT_IT_DOES = [
  {
    title: "Orders your feed",
    body: "Your subjects move to the top. Nothing is hidden. The rest is still one scroll away.",
  },
  {
    title: "Keeps your folders",
    body: "Save an article into a folder and it is still there on your next device.",
  },
  {
    title: "Records the newsletter",
    body: "One opt-in, stored against your account. We are not sending it yet.",
  },
];


export function JoinRoute() {
  usePageMeta("Create an account");
  const { signup, signedIn } = useReader();
  const openLogin = useLoginPopup();
  const navigate = useNavigate();
  const flash = useToast();

  const [interests, setInterests] = useState<Subject[]>([]);
  // Unticked until the reader ticks it. A pre-ticked box is not consent,
  // not under Israel's anti-spam law (s.30A requires explicit consent) and not
  // under the GDPR (CJEU, Planet49) - so a newsletter sent on it would be sent
  // to people who never asked. COMPLIANCE_AUDIT.md F5.
  const [newsletter, setNewsletter] = useState(false);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);

  const mismatch = confirm !== "" && confirm !== password;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const displayName = String(form.get("displayName") ?? "").trim();

    if (!isEmail(email)) {
      setError(EMAIL_HINT);
      return;
    }
    const problem = passwordProblem(password);
    if (problem) {
      setError(problem);
      return;
    }
    if (password !== confirm) {
      setError("The two passwords do not match.");
      return;
    }

    setBusy(true);
    try {
      await signup({ email, password, displayName, interests, newsletter });
      flash(
        interests.length
          ? `Your feed is ordered around ${interests.length} ${
              interests.length === 1 ? "subject" : "subjects"
            }`
          : "Welcome, your feed is everything, newest first",
      );
      navigate("/");
    } catch (caught) {
      setError(readable(caught));
    } finally {
      setBusy(false);
    }
  }

  if (signedIn) {
    return (
      <main className={WIDE_PAGE}>
        <Link to="/" className={PAGE_BACK_LINK}>
          ← Feed
        </Link>
        <h1 className={PAGE_TITLE}>You are signed in.</h1>
        <p className={PAGE_STANDFIRST}>
          Your interests and folders live on{" "}
          <Link to="/you" className="underline">
            your profile
          </Link>
          .
        </p>
      </main>
    );
  }

  return (
    <main className={WIDE_PAGE}>
      <div className={SPLIT}>
        <div>
          <Link to="/" className={PAGE_BACK_LINK}>
            ← Feed
          </Link>

          <div className={PAGE_KICKER}>Choose your feed</div>
          <h1 className={PAGE_TITLE}>Tell us what you want to be exposed to.</h1>
          <p className={PAGE_STANDFIRST}>
            Pick the subjects you actually care about. Your answers order your feed, and your
            account keeps what you save.
          </p>

          <form onSubmit={onSubmit} className="mt-7">
            <div className={FIELD_LABEL}>Interests</div>
            <div className={`${CHIP_ROW} mb-7`}>
              {SUBJECTS.map((subject) => {
                const on = interests.includes(subject);
                return (
                  <button
                    key={subject}
                    type="button"
                    onClick={() =>
                      setInterests((current) =>
                        on
                          ? current.filter((value) => value !== subject)
                          : [...current, subject],
                      )
                    }
                    aria-pressed={on}
                    className={chip(on)}
                  >
                    {SUBJECT_LABELS[subject]}
                  </button>
                );
              })}
            </div>

            <div className={`${FORM_GRID} mb-4`}>
              <label>
                <span className={INPUT_LABEL}>Full name</span>
                <input
                  name="displayName"
                  required
                  autoComplete="given-name"
                  placeholder="Your name"
                  className={FIELD}
                />
              </label>

              <label>
                <span className={INPUT_LABEL}>Email</span>
                <input
                  name="email"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="your@email.com"
                  className={FIELD}
                />
              </label>

              <label>
                <span className={INPUT_LABEL}>Password</span>
                <div className="relative">
                  <input
                    name="password"
                    type={showPassword ? "text" : "password"}
                    required
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    autoComplete="new-password"
                    aria-describedby="password-rules"
                    className={`${FIELD} pr-12`}
                  />
                  <RevealToggle
                    shown={showPassword}
                    onToggle={() => setShowPassword((on) => !on)}
                  />
                </div>
              </label>

              <label>
                <span className={INPUT_LABEL}>Confirm password</span>
                <div className="relative">
                  <input
                    name="confirmPassword"
                    type={showConfirm ? "text" : "password"}
                    required
                    value={confirm}
                    onChange={(event) => setConfirm(event.target.value)}
                    autoComplete="new-password"
                    aria-invalid={mismatch}
                    aria-describedby="password-match"
                    className={`${FIELD} pr-12`}
                  />
                  <RevealToggle
                    shown={showConfirm}
                    onToggle={() => setShowConfirm((on) => !on)}
                  />
                </div>
              </label>
            </div>

            <PasswordChecklist password={password} confirm={confirm} />

            <label className={`${CHECKBOX_ROW} mb-6`}>
              <input
                type="checkbox"
                checked={newsletter}
                onChange={(event) => setNewsletter(event.target.checked)}
                className={CHECKBOX}
              />
              <span className={CHECKBOX_LABEL}>
                Put me on the weekly newsletter: one email, the studies that
                landed that week.
              </span>
            </label>

            <button type="submit" disabled={busy} className={SUBMIT_BUTTON}>
              {busy ? "One moment…" : "Build my feed →"}
            </button>

            {error ? (
              <p role="alert" className={FORM_ERROR}>
                {error}
              </p>
            ) : null}

            {/* The notice at the point of collection (Israeli PPL s.11, GDPR
                Art 13): what is collected, what for, and where the rest is. */}
            <p className={COLLECTION_NOTICE}>
              We use your email, name and password to run your account, and your
              subjects and saves to order your feed, nothing else, and we never
              sell them. You can download or delete it all from your profile.
              By creating an account you agree to the{" "}
              <Link to="/terms" className="underline">
                terms
              </Link>
              ; see the{" "}
              <Link to="/privacy" className="underline">
                privacy policy
              </Link>{" "}
              for the details.
            </p>

            <p className={FORM_NOTE}>
              Free account.{" "}
              <button type="button" onClick={() => openLogin()} className="underline">
                Already have an account? Sign in
              </button>
            </p>
          </form>
        </div>

        <aside className={PANEL}>
          <div className={PANEL_LABEL}>What the account does</div>
          <div className={PANEL_LIST}>
            {WHAT_IT_DOES.map((item, index) => (
              <div key={item.title}>
                {index > 0 ? <div className={`${PANEL_DIVIDER} mb-5`} /> : null}
                <div className={PANEL_ITEM_TITLE}>{item.title}</div>
                <div className={PANEL_ITEM_BODY}>{item.body}</div>
              </div>
            ))}
          </div>
        </aside>
      </div>
    </main>
  );
}

/**
 * Turn a failed request into something a person can act on.
 *
 * The 401 stays vague on purpose - the server refuses to say whether the email
 * or the password was wrong, and repeating that distinction here would give
 * back the account enumeration the equal-timing login exists to prevent. The
 * 409 is the opposite: signup cannot hide that an address is taken, because
 * saying so is the endpoint's whole job.
 */
function readable(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 409) {
      return "There is already an account with that email. Sign in instead.";
    }
    if (caught.status === 401) return "That email and password do not match.";
    if (caught.status === 429) {
      return "Too many attempts from here. Try again in a few minutes.";
    }
    if (caught.status === 422) {
      return "Check the email address, and that the password meets every requirement.";
    }
  }
  return "Something went wrong. Try again.";
}
