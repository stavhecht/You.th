/**
 * The sign-up form, shown by the popup (`LoginPopup`). It asks for the account
 * only: what the reader wants to see is asked right after, by the onboarding quiz,
 * which opens itself for any new account (`features/onboarding`), Google's included.
 */

import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { useReader } from "@/features/reader/auth";
import { PasswordChecklist, RevealToggle } from "@/features/reader/PasswordParts";
import {
  CHECKBOX,
  CHECKBOX_LABEL,
  CHECKBOX_ROW,
  COLLECTION_NOTICE,
  FIELD,
  FIELD_LABEL,
  FORM_ERROR,
  FORM_GRID,
  FORM_NOTE,
  SUBMIT_BUTTON,
} from "@/features/shell/pageStyles";
import { ApiError } from "@/lib/api/client";
import { EMAIL_HINT, isEmail } from "@/lib/email";
import { passwordProblem } from "@/lib/password";

// A small indent, so each title sits slightly inside the field's left edge.
const INPUT_LABEL = `${FIELD_LABEL} pl-2`;

export function SignupForm({
  onDone,
  onSignIn,
  onLeave,
}: {
  /** The account exists and the reader is signed in. */
  onDone: () => void;
  onSignIn: () => void;
  /** A link out of the form was followed; the popup has to close behind it. */
  onLeave: () => void;
}) {
  const { signup } = useReader();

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
      await signup({ email, password, displayName, newsletter });
      onDone();
    } catch (caught) {
      setError(readable(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit}>
      <div className={`${FORM_GRID} mb-4`}>
        <label>
          <span className={INPUT_LABEL}>Full name</span>
          <input
            name="displayName"
            required
            // The button that switched the view here is gone; see `emailField` in LoginPopup.
            autoFocus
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
        {busy ? "One moment…" : "Create account →"}
      </button>

      {error ? (
        <p role="alert" className={FORM_ERROR}>
          {error}
        </p>
      ) : null}

      {/* The notice at the point of collection (Israeli PPL s.11, GDPR
          Art 13): what is collected, what for, and where the rest is. It covers the
          onboarding quiz too, which shows no notice of its own; so does GoogleNotice. */}
      <p className={COLLECTION_NOTICE}>
        We use your email, name and password to run your account, your saves to keep
        your shelf, and your quiz answers to order your feed, nothing else, and we never
        sell them. The quiz is optional, and some answers can hint at your health. You can
        download or delete it all from your profile.
        By creating an account you agree to the{" "}
        <Link to="/terms" onClick={onLeave} className="underline">
          terms
        </Link>
        ; see the{" "}
        <Link to="/privacy" onClick={onLeave} className="underline">
          privacy policy
        </Link>{" "}
        for the details.
      </p>

      <p className={FORM_NOTE}>
        Free account.{" "}
        <button type="button" onClick={onSignIn} className="underline">
          Already have an account? Sign in
        </button>
      </p>
    </form>
  );
}

/**
 * Turn a failed request into something a person can act on.
 *
 * The 409 says the address is taken, unlike sign-in's deliberately vague 401:
 * signup cannot hide it, because saying so is the endpoint's whole job.
 */
function readable(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 409) {
      return "There is already an account with that email. Sign in instead.";
    }
    if (caught.status === 429) {
      return "Too many attempts from here. Try again in a few minutes.";
    }
    if (caught.status === 422) {
      return "Check the email address, and that the password meets every requirement.";
    }
  }
  return "Something went wrong. Try again.";
}
