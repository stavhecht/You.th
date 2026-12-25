/**
 * The questions, one step at a time. Knows nothing about when it opens or how it
 * is saved: `OnboardingProvider` owns both.
 *
 * Every question, option, limit and picture comes from the server's config. An
 * option without a picture is still an option, and a group with none at all drops
 * the picture space, so the quiz looks finished before any picture is uploaded.
 */

import { useEffect, useId, useRef, useState } from "react";

import { readDraft, writeDraft } from "@/features/onboarding/draft";
import {
  answerKey,
  countIn,
  groupsFor,
  problem,
  prune,
  stepFrom,
  type OptionGroup,
} from "@/features/onboarding/rules";
import {
  OPTION_IMAGE,
  OPTION_LABEL,
  OPTION_PICTURE,
  QUIZ_ACTIONS,
  QUIZ_BARS,
  QUIZ_BODY,
  QUIZ_CLOSE,
  QUIZ_COUNT,
  QUIZ_FOOT,
  QUIZ_FRAME,
  QUIZ_GROUP,
  QUIZ_GROUP_HEAD,
  QUIZ_GROUP_TITLE,
  QUIZ_HEAD,
  QUIZ_HINT,
  QUIZ_PRIMARY,
  QUIZ_PROBLEM,
  QUIZ_PROGRESS,
  QUIZ_QUESTION,
  QUIZ_QUIET,
  QUIZ_SECONDARY,
  option,
  optionGrid,
  optionMark,
  quizBar,
} from "@/features/onboarding/styles";
import { COLLECTION_NOTICE, FORM_ERROR } from "@/features/shell/pageStyles";
import type { QuizAnswers, QuizConfig } from "@/types/api";

interface QuizProps {
  /** Ties the question to the dialog it names. */
  titleId: string;
  readerId: string;
  config: QuizConfig;
  saved: QuizAnswers;
  /** Changing earlier answers: no draft is kept and nothing is there to skip. */
  editing: boolean;
  busy: boolean;
  error: string | null;
  onSave: (answers: QuizAnswers) => void;
  onSkip: () => void;
  onClose: () => void;
}

export function Quiz({
  titleId,
  readerId,
  config,
  saved,
  editing,
  busy,
  error,
  onSave,
  onSkip,
  onClose,
}: QuizProps) {
  const [draft] = useState(() => (editing ? null : readDraft(readerId, config.version)));
  const [picked, setPicked] = useState<QuizAnswers>(draft?.answers ?? saved);
  const [index, setIndex] = useState(() =>
    config.steps[draft?.step ?? 0] ? (draft?.step ?? 0) : 0,
  );
  const question = useRef<HTMLHeadingElement>(null);
  const body = useRef<HTMLDivElement>(null);

  // Pruned on the way out rather than on each press, so taking an area back and
  // choosing it again returns its subtopics too.
  const answers = prune(config, picked);
  const step = config.steps[index]!;
  const key = answerKey(step);
  const groups = groupsFor(step, config, answers);
  const blocked = problem(step, groups, answers[key]);
  const back = stepFrom(index, -1, config, answers);
  const next = stepFrom(index, 1, config, answers);

  useEffect(() => {
    if (!editing) writeDraft({ readerId, version: config.version, step: index, answers });
  });

  // A new question is a new page to a screen reader and to the scroll position.
  useEffect(() => {
    question.current?.focus();
    body.current?.scrollTo(0, 0);
  }, [index]);

  function toggle(slug: string) {
    const current = answers[key];
    setPicked({
      ...picked,
      [key]: current.includes(slug)
        ? current.filter((value) => value !== slug)
        : [...current, slug],
    });
  }

  function forward() {
    if (next !== null) return setIndex(next);
    // An option switched off since can leave an earlier step short; go back to it
    // rather than send answers the server will refuse.
    const short = config.steps.findIndex(
      (each) => problem(each, groupsFor(each, config, answers), answers[answerKey(each)]) !== null,
    );
    if (short === -1) onSave(answers);
    else setIndex(short);
  }

  const last = next === null;
  return (
    <div className={QUIZ_FRAME} aria-busy={busy}>
      <div className={QUIZ_HEAD}>
        <div className={QUIZ_PROGRESS}>
          Step {index + 1} of {config.steps.length}
          <div className={QUIZ_BARS} aria-hidden>
            {config.steps.map((each, position) => (
              <span key={each.type} className={quizBar(position <= index)} />
            ))}
          </div>
        </div>
        {editing ? null : (
          <button type="button" onClick={onSkip} disabled={busy} className={QUIZ_QUIET}>
            Skip all questions
          </button>
        )}
        <button
          type="button"
          onClick={onClose}
          disabled={busy}
          className={QUIZ_CLOSE}
          aria-label={editing ? "Close without saving" : "Close and finish later"}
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
      </div>

      <div ref={body} className={QUIZ_BODY}>
        <h2 id={titleId} ref={question} tabIndex={-1} className={QUIZ_QUESTION}>
          {step.question}
        </h2>
        <p className={QUIZ_HINT}>
          {step.hint}
          {groups.length === 1 && groups[0]!.heading === null ? (
            <Count group={groups[0]!} picked={answers[key]} />
          ) : null}
        </p>

        {groups.map((group) => (
          <Group
            key={group.heading ?? step.type}
            group={group}
            labelledBy={titleId}
            picked={answers[key]}
            onToggle={toggle}
          />
        ))}

        {/* Said where the answers are given, before any is sent (Israeli PPL s.11,
            GDPR Art 13). A new tab, so reading it does not lose the place. */}
        {index === 0 ? (
          <p className={COLLECTION_NOTICE}>
            Your answers order your feed and are used for nothing else. Some can say
            something about your health, so pick only what you are happy to share. You can
            change or clear them on your profile. See the{" "}
            <a href="/privacy" target="_blank" rel="noopener" className="underline">
              privacy policy
            </a>
            .
          </p>
        ) : null}
      </div>

      <div className={QUIZ_FOOT}>
        {error ? (
          <p role="alert" className={`${FORM_ERROR} mb-3 mt-0`}>
            {error}
          </p>
        ) : null}
        <p role="status" className={blocked ? QUIZ_PROBLEM : "sr-only"}>
          {blocked}
        </p>
        <div className={QUIZ_ACTIONS}>
          {back === null ? null : (
            <button
              type="button"
              onClick={() => setIndex(back)}
              disabled={busy}
              className={QUIZ_SECONDARY}
            >
              Back
            </button>
          )}
          <span className="flex-1" />
          {step.skippable && !editing && answers[key].length === 0 ? (
            <button type="button" onClick={forward} disabled={busy} className={QUIZ_QUIET}>
              Skip this step
            </button>
          ) : null}
          <button
            type="button"
            onClick={forward}
            disabled={busy || blocked !== null}
            className={QUIZ_PRIMARY}
          >
            {busy ? "Saving…" : !last ? "Continue" : editing ? "Save preferences" : "Build my feed"}
          </button>
        </div>
      </div>
    </div>
  );
}

function Count({ group, picked }: { group: OptionGroup; picked: string[] }) {
  const count = countIn(group, picked);
  return (
    <span role="status" className={QUIZ_COUNT}>
      {group.max === null ? `${count} picked` : `${count} of ${group.max} picked`}
    </span>
  );
}

function Group({
  group,
  labelledBy,
  picked,
  onToggle,
}: {
  group: OptionGroup;
  labelledBy: string;
  picked: string[];
  onToggle: (slug: string) => void;
}) {
  const headingId = useId();
  const pictures = group.options.some((each) => each.image);
  const full = group.max !== null && countIn(group, picked) >= group.max;

  return (
    <div
      role="group"
      aria-labelledby={group.heading ? headingId : labelledBy}
      className={QUIZ_GROUP}
    >
      {group.heading ? (
        <div className={QUIZ_GROUP_HEAD}>
          <h3 id={headingId} className={QUIZ_GROUP_TITLE}>
            {group.heading}
          </h3>
          <Count group={group} picked={picked} />
        </div>
      ) : null}
      <div className={optionGrid(pictures)}>
        {group.options.map(({ slug, label, image }) => {
          const on = picked.includes(slug);
          const blocked = full && !on;
          return (
            <button
              key={slug}
              type="button"
              aria-pressed={on}
              aria-disabled={blocked}
              onClick={() => !blocked && onToggle(slug)}
              className={option(on, blocked)}
            >
              {pictures ? (
                <span className={OPTION_PICTURE}>
                  {/* Decoration: the label under it is the option's name. */}
                  {image ? <img src={image} alt="" className={OPTION_IMAGE} /> : null}
                </span>
              ) : null}
              <span className={OPTION_LABEL}>
                {label}
                <span aria-hidden className={optionMark(on)}>
                  <svg width="12" height="12" viewBox="0 0 12 12" fill="none">
                    <path
                      d="M2.5 6.5l2.5 2.5 4.5-6"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
