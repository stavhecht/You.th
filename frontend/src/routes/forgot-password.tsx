/**
 * Choose a new password: where the reset email's `?token=` link lands. The
 * backend builds that link (`api/public/readers.py`), so this path must stay.
 *
 * Asking for the link is the sign-in popup's "Forgot your password?" view, not
 * this page. Without a token there is nothing to do here but offer that.
 *
 * The link lasts 30 minutes and stops working once used, because it is tied to
 * the password it replaces. On success the reader signs in with the new
 * password, in the popup.
 */

import { usePageMeta } from "@/lib/usePageMeta";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { PasswordChecklist, RevealToggle } from "@/features/reader/PasswordParts";
import { useLoginPopup } from "@/features/shell/LoginPopup";
import { useToast } from "@/features/shell/toast";
import {
  FIELD,
  FIELD_LABEL,
  FORM_ERROR,
  PAGE_BACK_LINK,
  PAGE_KICKER,
  PAGE_STANDFIRST,
  PAGE_TITLE,
  SUBMIT_BUTTON,
  WIDE_PAGE,
} from "@/features/shell/pageStyles";
import { ApiError } from "@/lib/api/client";
import { resetPassword } from "@/lib/api/reader";
import { passwordProblem } from "@/lib/password";

const LABEL = `${FIELD_LABEL} pl-2`;

export function ForgotPasswordRoute() {
  usePageMeta("Reset your password");
  const [params] = useSearchParams();
  const token = params.get("token");

  return (
    <main className={WIDE_PAGE}>
      <Link to="/" className={PAGE_BACK_LINK}>
        ← Feed
      </Link>
      <div className="max-w-[440px]">{token ? <NewPassword token={token} /> : <LinkProblem />}</div>
    </main>
  );
}

/** An expired link, or this page opened without one: send a new link from the popup. */
function LinkProblem({ expired = false }: { expired?: boolean }) {
  const openLogin = useLoginPopup();
  return (
    <>
      <h1 className={PAGE_TITLE}>
        {expired ? "This link has expired." : "This page needs the link from your email."}
      </h1>
      <p className={PAGE_STANDFIRST}>
        Reset links work for 30 minutes and only once.{" "}
        <button type="button" onClick={() => openLogin("forgot")} className="underline">
          Send a new one
        </button>
        .
      </p>
    </>
  );
}

function NewPassword({ token }: { token: string }) {
  const navigate = useNavigate();
  const flash = useToast();
  const openLogin = useLoginPopup();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const problem = passwordProblem(password);
    if (problem) return setError(problem);
    if (password !== confirm) return setError("The two passwords do not match.");

    setBusy(true);
    try {
      await resetPassword(token, password);
      flash("Password changed. Sign in with the new one");
      navigate("/");
      openLogin();
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 400) setExpired(true);
      else
        setError(
          caught instanceof ApiError && caught.status === 429
            ? "Too many attempts from here. Try again in a few minutes."
            : "Something went wrong. Try again.",
        );
    } finally {
      setBusy(false);
    }
  }

  if (expired) return <LinkProblem expired />;

  return (
    <>
      <div className={PAGE_KICKER}>Reset your password</div>
      <h1 className={PAGE_TITLE}>Choose a new password.</h1>
      <form onSubmit={onSubmit} className="mt-7">
        <label className="mb-4 block">
          <span className={LABEL}>New password</span>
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
            <RevealToggle shown={showPassword} onToggle={() => setShowPassword((on) => !on)} />
          </div>
        </label>
        <label className="mb-4 block">
          <span className={LABEL}>Confirm new password</span>
          <div className="relative">
            <input
              name="confirmPassword"
              type={showConfirm ? "text" : "password"}
              required
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              autoComplete="new-password"
              aria-invalid={confirm !== "" && confirm !== password}
              aria-describedby="password-match"
              className={`${FIELD} pr-12`}
            />
            <RevealToggle shown={showConfirm} onToggle={() => setShowConfirm((on) => !on)} />
          </div>
        </label>
        <PasswordChecklist password={password} confirm={confirm} />
        <button type="submit" disabled={busy} className={SUBMIT_BUTTON}>
          {busy ? "One moment…" : "Save new password →"}
        </button>
        {error ? (
          <p role="alert" className={FORM_ERROR}>
            {error}
          </p>
        ) : null}
      </form>
    </>
  );
}
