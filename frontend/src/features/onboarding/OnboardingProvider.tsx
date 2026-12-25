/**
 * When the onboarding quiz opens, and what happens to the answers.
 *
 * It opens by itself for any signed-in reader the server says has not been asked
 * (`onboardingRequired`), so it follows a sign-up, a first Google sign-in and a
 * refresh halfway through without any of them knowing about it. The profile opens
 * the same window to change the answers later.
 *
 * It appears only once the questions have loaded. If they cannot be, the site
 * carries on and the next visit tries again: the quiz is never a gate.
 *
 * Skipping and closing differ. A skip is an answer, remembered on the account.
 * Closing (the button, or Escape) means "later": the draft stays, and the quiz
 * returns on the next page load.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useLocation } from "react-router-dom";

import { clearDraft } from "@/features/onboarding/draft";
import { Quiz } from "@/features/onboarding/Quiz";
import { QUIZ_DIALOG } from "@/features/onboarding/styles";
import { useReader } from "@/features/reader/auth";
import { useToast } from "@/features/shell/toast";
import { ApiError } from "@/lib/api/client";
import { fetchMyAnswers, fetchQuiz, type QuizSubmission } from "@/lib/api/onboarding";
import type { QuizAnswers, QuizConfig } from "@/types/api";

/** Pages someone opens to read or finish something else. The quiz waits. */
const NOT_OVER = new Set(["/verify", "/forgot-password", "/privacy", "/terms", "/accessibility"]);

interface Loaded {
  readerId: string;
  config: QuizConfig;
  saved: QuizAnswers;
  editing: boolean;
}

async function load(readerId: string, editing: boolean): Promise<Loaded> {
  const [config, saved] = await Promise.all([fetchQuiz(), fetchMyAnswers()]);
  return { readerId, config, saved, editing };
}

const OnboardingContext = createContext<(() => void) | null>(null);

export function OnboardingProvider({ children }: { children: ReactNode }) {
  const { reader, saveQuiz } = useReader();
  const { pathname } = useLocation();
  const flash = useToast();
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);

  const [quiz, setQuiz] = useState<Loaded | null>(null);
  const [closedBy, setClosedBy] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const readerId = reader?.id ?? null;
  const required = reader?.onboardingRequired ?? false;
  const due = required && closedBy !== readerId && !NOT_OVER.has(pathname);
  const isOpen = quiz !== null && quiz.readerId === readerId && (quiz.editing || due);

  useEffect(() => {
    if (!due || !readerId) return;
    let current = true;
    load(readerId, false).then(
      (loaded) => current && setQuiz(loaded),
      () => undefined, // Not worth a message: nobody asked for the quiz.
    );
    return () => {
      current = false;
    };
  }, [due, readerId]);

  // Finished or skipped, here or on another device: the draft has no use left.
  useEffect(() => {
    if (readerId && !required) clearDraft();
  }, [readerId, required]);

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (isOpen && !node.open) {
      node.showModal();
      // showModal() focuses the first button; start at the question instead.
      node.querySelector("h2")?.focus();
    }
    if (!isOpen && node.open) node.close();
  }, [isOpen]);

  // Chrome lets a second Escape through a cancelled `cancel` event, so the key is
  // stopped as well. On the window: the button that saves is disabled while it
  // does, which drops the focus out of the dialog.
  useEffect(() => {
    if (!busy) return;
    const stop = (event: KeyboardEvent) => event.key === "Escape" && event.preventDefault();
    window.addEventListener("keydown", stop);
    return () => window.removeEventListener("keydown", stop);
  }, [busy]);

  const open = useCallback(() => {
    if (!readerId) return;
    setClosedBy(null);
    // Loaded here even when the effect above would: if its load failed, nothing it
    // watches has changed and it would not try again.
    load(readerId, !required).then(setQuiz, () => flash("Could not load the questions. Try again."));
  }, [readerId, required, flash]);

  function close() {
    setQuiz(null);
    setError(null);
    if (required) setClosedBy(readerId);
  }

  async function save(submission: QuizSubmission, done: string) {
    setBusy(true);
    setError(null);
    try {
      await saveQuiz(submission);
      setQuiz(null);
      flash(done);
    } catch (caught) {
      // An option was switched off, or the quiz changed version, since it loaded.
      const stale = caught instanceof ApiError && [409, 422].includes(caught.status);
      const config = stale ? await fetchQuiz(true).catch(() => null) : null;
      if (config) {
        setQuiz((now) => now && { ...now, config });
        setError("The questions changed while you were answering. Check your picks, then save again.");
      } else {
        setError("Your answers were not saved. Check your connection and try again.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <OnboardingContext.Provider value={open}>
      {children}
      <dialog
        ref={dialog}
        aria-labelledby={titleId}
        className={QUIZ_DIALOG}
        // Escape ends here too. A click outside does nothing: too easy to lose the quiz to.
        onClose={() => isOpen && close()}
        // Not while saving.
        onCancel={(event) => busy && event.preventDefault()}
      >
        {isOpen ? (
          <Quiz
            titleId={titleId}
            readerId={quiz.readerId}
            config={quiz.config}
            saved={quiz.saved}
            editing={quiz.editing}
            busy={busy}
            error={error}
            onSave={(answers) =>
              void save(
                { onboardingVersion: quiz.config.version, ...answers },
                "Your picks now lead your feed",
              )
            }
            onSkip={() =>
              void save(
                { onboardingVersion: quiz.config.version, skipped: true },
                "Skipped. You can answer any time on your profile",
              )
            }
            onClose={close}
          />
        ) : null}
      </dialog>
    </OnboardingContext.Provider>
  );
}

/** Opens the quiz, prefilled, for the signed-in reader. */
export function useOnboarding(): () => void {
  const open = useContext(OnboardingContext);
  if (!open) throw new Error("useOnboarding must be used inside OnboardingProvider");
  return open;
}
