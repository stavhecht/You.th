/**
 * `/quiz-preview`: the onboarding quiz without an account, for trying the
 * questions, pictures and wording. Development only (`App.tsx`); it is not in the
 * production build.
 *
 * The real quiz with the server's real questions, but nothing is saved: the page
 * shows what would have been sent. When the quiz opens for a real reader, and what
 * the answers do to the feed, are `OnboardingProvider` and `services/feed.py`.
 */

import { useEffect, useId, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { clearDraft } from "@/features/onboarding/draft";
import { Quiz } from "@/features/onboarding/Quiz";
import { NO_ANSWERS } from "@/features/onboarding/rules";
import { QUIZ_DIALOG } from "@/features/onboarding/styles";
import { PAGE_STANDFIRST, PAGE_TITLE, WIDE_PAGE } from "@/features/shell/pageStyles";
import { PILL_BUTTON } from "@/features/feed/styles";
import { fetchQuiz } from "@/lib/api/onboarding";
import { usePageMeta } from "@/lib/usePageMeta";
import type { QuizAnswers } from "@/types/api";

export default function QuizPreviewRoute() {
  usePageMeta("Quiz preview");
  const quiz = useQuery({ queryKey: ["quiz-preview"], queryFn: () => fetchQuiz(true) });
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [run, setRun] = useState({ number: 1, open: true, editing: false });
  const [answers, setAnswers] = useState<QuizAnswers | null>(null);
  const [outcome, setOutcome] = useState("");
  const isOpen = run.open && quiz.data !== undefined;

  useEffect(() => {
    const node = dialog.current;
    if (!node) return;
    if (isOpen && !node.open) {
      node.showModal();
      node.querySelector("h2")?.focus();
    }
    if (!isOpen && node.open) node.close();
  }, [isOpen]);

  function start(editing: boolean) {
    clearDraft();
    if (!editing) setAnswers(null);
    void quiz.refetch(); // a picture or label changed since shows up
    setRun({ number: run.number + 1, open: true, editing });
  }

  function end(what: string) {
    setOutcome(what);
    setRun({ ...run, open: false });
  }

  return (
    <main className={WIDE_PAGE}>
      <h1 className={PAGE_TITLE}>Quiz preview</h1>
      <p className={PAGE_STANDFIRST}>
        The quiz a new reader sees, with the real questions. Nothing here is saved.
      </p>
      <div className="my-6 flex flex-wrap gap-3">
        <button type="button" onClick={() => start(false)} className={PILL_BUTTON}>
          Start as a new reader
        </button>
        {answers ? (
          <button type="button" onClick={() => start(true)} className={PILL_BUTTON}>
            Edit these answers
          </button>
        ) : null}
      </div>
      <p role="status" className={PAGE_STANDFIRST}>
        {quiz.isError ? "Could not load the questions. Is the API running?" : outcome}
      </p>
      {answers ? (
        <pre className="mt-4 overflow-x-auto rounded-field bg-surface p-4 text-[13px] text-ink">
          {JSON.stringify(answers, null, 2)}
        </pre>
      ) : null}

      <dialog
        ref={dialog}
        aria-labelledby={titleId}
        className={QUIZ_DIALOG}
        onClose={() =>
          isOpen &&
          end(
            run.editing
              ? "Closed without saving. The answers stay as they were:"
              : "Closed. For a reader the quiz returns on their next visit: refresh to see it.",
          )
        }
      >
        {isOpen ? (
          <Quiz
            key={run.number}
            titleId={titleId}
            readerId="preview"
            config={quiz.data}
            saved={answers ?? NO_ANSWERS}
            editing={run.editing}
            busy={false}
            error={null}
            onSave={(picked) => {
              clearDraft();
              setAnswers(picked);
              end("Finished. This is what would have been saved:");
            }}
            onSkip={() => {
              clearDraft();
              end("Skipped. A reader would not be asked again.");
            }}
            onClose={() => dialog.current?.close()}
          />
        ) : null}
      </dialog>
    </main>
  );
}
