/**
 * The account popup, the only way to sign in or sign up: neither has a page. With
 * your password, or with Google (`GoogleButton`) once GOOGLE_CLIENT_ID is set.
 *
 * One instance for the whole site, held by `LoginPopupProvider`; anything that
 * offers "Sign in" or "Create an account" calls `useLoginPopup()`. Four views:
 * sign in, create an account (`SignupForm`), ask for a reset link, and
 * "we sent you a link". Choosing the new password stays a page
 * (`/forgot-password?token=`), because the email links there.
 *
 * The reset request says the same thing whether or not an account exists: the
 * server answers the same way on purpose, so this cannot become a way to test
 * which addresses are registered.
 *
 * A native <dialog> opened with showModal(): the browser moves focus inside,
 * keeps Tab there, makes the page behind inert, closes on Escape and hands focus
 * back to the opener, which is what CategoryDrawer does by hand.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { Navigate } from "react-router-dom";

import { useReader } from "@/features/reader/auth";
import { RevealToggle } from "@/features/reader/PasswordParts";
import { SignupForm } from "@/features/reader/SignupForm";
import { GoogleButton, GoogleNotice } from "@/features/shell/GoogleButton";
import { useToast } from "@/features/shell/toast";
import {
  FIELD,
  FIELD_LABEL,
  FORM_ERROR,
  FORM_GRID,
  FORM_NOTE,
  PAGE_KICKER,
  PAGE_STANDFIRST,
  PAGE_TITLE,
  SUBMIT_BUTTON,
} from "@/features/shell/pageStyles";
import { ApiError } from "@/lib/api/client";
import { forgotPassword } from "@/lib/api/reader";
import { EMAIL_HINT, isEmail } from "@/lib/email";

const INPUT_LABEL = `${FIELD_LABEL} pl-2`;
const TEXT_BUTTON = "underline";

type StartView = "signin" | "signup" | "forgot";
type View = StartView | "sent";

const LoginPopupContext = createContext<((view?: StartView) => void) | null>(null);

export function LoginPopupProvider({ children }: { children: ReactNode }) {
  const { login, loginWithGoogle, signedIn } = useReader();
  const flash = useToast();
  const dialog = useRef<HTMLDialogElement>(null);
  // Where the pointer went down: a drag from a field out past the edge also
  // ends as a click on the dialog itself, and must not close it.
  const pressedBackdrop = useRef(false);

  const [open, setOpen] = useState(false);
  const [view, setView] = useState<View>("signin");
  const [sentTo, setSentTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  const show = useCallback((start: StartView = "signin") => {
    setView(start);
    setError(null);
    setShowPassword(false);
    setOpen(true);
  }, []);
  const close = useCallback(() => setOpen(false), []);
  const isOpen = open && !signedIn;

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (isOpen && !node.open) {
      node.showModal();
      // The browser picks the close button, and a space typed there closes the popup.
      node.querySelector("input")?.focus();
    }
    if (!isOpen && node.open) node.close();
  }, [isOpen]);

  function go(next: View) {
    setError(null);
    setView(next);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    if (!isEmail(email)) return setError(EMAIL_HINT);

    setBusy(true);
    try {
      if (view === "forgot") {
        await forgotPassword(email);
        setSentTo(email);
        setView("sent");
      } else {
        await login(email, String(form.get("password") ?? ""));
        flash("Signed in");
        close();
      }
    } catch (caught) {
      setError(readable(caught));
    } finally {
      setBusy(false);
    }
  }

  async function withGoogle(credential: string) {
    setError(null);
    setBusy(true);
    try {
      await loginWithGoogle(credential);
      flash("Signed in");
      close();
    } catch (caught) {
      setError(readable(caught));
    } finally {
      setBusy(false);
    }
  }

  const emailField = (
    <label>
      <span className={INPUT_LABEL}>Email</span>
      <input
        name="email"
        type="email"
        required
        // Only matters when switching views: the control that had focus is gone.
        // On first open the effect above focuses the first field.
        autoFocus
        autoComplete="email"
        placeholder="your@email.com"
        className={FIELD}
      />
    </label>
  );

  return (
    <LoginPopupContext.Provider value={show}>
      {children}
      <dialog
        ref={dialog}
        aria-labelledby="login-popup-title"
        // Escape and the close button both end here; keep the state in step.
        onClose={close}
        // A click on the dialog element itself is a click on the backdrop.
        onPointerDown={(event) => (pressedBackdrop.current = event.target === dialog.current)}
        onClick={(event) => event.target === dialog.current && pressedBackdrop.current && close()}
        className="w-full max-w-[min(480px,calc(100%-2rem))] max-h-[90vh] overflow-y-auto rounded-panel bg-ground p-0 text-ink shadow-panel backdrop:bg-[rgb(20_18_17/0.42)]"
      >
        {/* Mounted only while open, so a closed popup holds no typed password. */}
        {isOpen ? (
          <>
            <button
              type="button"
              onClick={close}
              className="absolute right-3 top-3 flex h-11 w-11 items-center justify-center rounded-full bg-surface text-ink transition-colors hover:bg-surface-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent-ink"
              aria-label="Close"
            >
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden>
                <path
                  d="M5 5l10 10M15 5l-10 10"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              </svg>
            </button>

            {view === "signup" ? (
              <div className="space-y-4 px-6 pb-6 pt-5">
                <div className={PAGE_KICKER}>New here?</div>
                <h2 id="login-popup-title" className={PAGE_TITLE}>
                  Create your account.
                </h2>
                <p className={PAGE_STANDFIRST}>
                  Your account keeps your folders and saved articles on every device. Next
                  come four short questions about what interests you, to order your feed.
                </p>
                <SignupForm onDone={close} onSignIn={() => go("signin")} onLeave={close} />
              </div>
            ) : view === "sent" ? (
              <div className="space-y-4 px-6 pb-6 pt-5">
                <div className={PAGE_KICKER}>Check your email</div>
                <h2 id="login-popup-title" className={PAGE_TITLE}>
                  We sent you a link.
                </h2>
                <p className={PAGE_STANDFIRST}>
                  If {sentTo} has an account, an email with a link to choose a new password is
                  on its way. The link works for 30 minutes. Nothing there? Check your spam
                  folder, or try again.
                </p>
                <p className={FORM_NOTE}>
                  <button type="button" onClick={() => go("signin")} className={TEXT_BUTTON}>
                    ← Back to sign in
                  </button>
                </p>
              </div>
            ) : (
              // Keyed so the two views never share a field's typed value.
              <form
                key={view}
                onSubmit={submit}
                className="space-y-4 px-6 pb-6 pt-5"
              >
                <div className={PAGE_KICKER}>
                  {view === "forgot" ? "Forgot your password?" : "Welcome back"}
                </div>
                <h2 id="login-popup-title" className={PAGE_TITLE}>
                  {view === "forgot" ? "We will email you a link." : "Sign in to your feed."}
                </h2>
                <p className={PAGE_STANDFIRST}>
                  {view === "forgot"
                    ? "Enter the address you signed up with, and we will send a link to choose a new password."
                    : "Your feed, folders and saved articles are waiting where you left them."}
                </p>

                {view === "signin" ? (
                  <GoogleButton onCredential={withGoogle} onError={setError} />
                ) : null}

                {view === "forgot" ? (
                  <div className="mb-4">{emailField}</div>
                ) : (
                  <div className={`${FORM_GRID} mb-4`}>
                    {emailField}
                    <label>
                      <span className={INPUT_LABEL}>Password</span>
                      <div className="relative">
                        <input
                          name="password"
                          type={showPassword ? "text" : "password"}
                          required
                          autoComplete="current-password"
                          className={`${FIELD} pr-12`}
                        />
                        <RevealToggle
                          shown={showPassword}
                          onToggle={() => setShowPassword((on) => !on)}
                        />
                      </div>
                    </label>
                  </div>
                )}

                <button type="submit" disabled={busy} className={SUBMIT_BUTTON}>
                  {busy ? "One moment…" : view === "forgot" ? "Send me a link →" : "Sign in →"}
                </button>

                {error && (
                  <p role="alert" className={FORM_ERROR}>
                    {error}
                  </p>
                )}

                <p className={FORM_NOTE}>
                  {view === "forgot" ? (
                    <button type="button" onClick={() => go("signin")} className={TEXT_BUTTON}>
                      ← Back to sign in
                    </button>
                  ) : (
                    <>
                      <button type="button" onClick={() => go("forgot")} className={TEXT_BUTTON}>
                        Forgot your password?
                      </button>
                      <span aria-hidden> · </span>
                      <button type="button" onClick={() => go("signup")} className={TEXT_BUTTON}>
                        Still don&apos;t have a user? Create one
                      </button>
                    </>
                  )}
                </p>

                {view === "signin" ? <GoogleNotice onLeave={close} /> : null}
              </form>
            )}
          </>
        ) : null}
      </dialog>
    </LoginPopupContext.Provider>
  );
}

/** Open the popup, on sign in unless told otherwise. No-op outside the provider. */
export function useLoginPopup(): (view?: StartView) => void {
  return useContext(LoginPopupContext) ?? noop;
}

function noop(): void {}

/**
 * The old /signin and /join addresses, for bookmarks and saved logins: the feed
 * with the popup open. Waits for the session check, so a signed-in reader gets no popup.
 */
export function PopupRedirect({ view }: { view: StartView }) {
  const { status } = useReader();
  const open = useLoginPopup();
  useEffect(() => {
    if (status === "anonymous") open(view);
  }, [status, open, view]);
  return status === "loading" ? null : <Navigate to="/" replace />;
}

function readable(caught: unknown): string {
  if (caught instanceof ApiError) {
    if (caught.status === 401) return "That email and password do not match.";
    // Google sign-in only: a password account Google cannot vouch for.
    if (caught.status === 409) {
      return "An account with this email already exists. Sign in with your password.";
    }
    if (caught.status === 503) {
      return "Google sign-in is unavailable right now. Try again, or use your password.";
    }
    if (caught.status === 429) return "Too many attempts from here. Try again in a few minutes.";
    if (caught.status === 422) return "Check the email address.";
  }
  return "Something went wrong. Try again.";
}
