/**
 * Names for the onboarding window. Larger than the sign-in popup, and the whole
 * screen on a phone, because it is something to do rather than something to dismiss.
 */

/** No display utility here: `flex` on a <dialog> would show it while it is closed. */
export const QUIZ_DIALOG =
  "m-0 h-[100dvh] max-h-none w-full max-w-none overflow-hidden bg-ground p-0 text-ink backdrop:bg-[rgb(20_18_17/0.42)] sm:m-auto sm:h-[min(760px,92dvh)] sm:max-w-[min(920px,calc(100%-2rem))] sm:rounded-panel sm:shadow-panel";
export const QUIZ_FRAME = "flex h-full flex-col";

export const QUIZ_HEAD = "flex items-center gap-4 px-5 pb-3 pt-4 sm:px-8 sm:pt-6";
export const QUIZ_PROGRESS = "min-w-0 flex-1 font-body text-[12.5px] text-ink-3";
export const QUIZ_BARS = "mt-2 flex max-w-[240px] gap-1.5";
export function quizBar(reached: boolean): string {
  return `h-1 flex-1 rounded-full transition-colors ${reached ? "bg-accent" : "bg-rule-soft"}`;
}
export const QUIZ_CLOSE =
  "flex h-11 w-11 flex-none items-center justify-center rounded-full bg-surface text-ink transition-colors hover:bg-surface-2";

export const QUIZ_BODY = "min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 pb-8 pt-4 sm:px-8";
export const QUIZ_QUESTION =
  "max-w-[34ch] text-pretty font-heading text-[clamp(25px,3vw,34px)] font-bold leading-[1.1] tracking-[-0.02em] text-ink outline-none";
export const QUIZ_HINT =
  "mb-6 mt-2.5 flex flex-wrap items-baseline justify-between gap-x-4 font-body text-[14.5px] leading-[1.6] text-ink-2";
export const QUIZ_COUNT = "font-body text-[13px] font-semibold tabular-nums text-ink-2";
export const QUIZ_GROUP = "mb-8 last:mb-0";
export const QUIZ_GROUP_HEAD = "mb-3 flex items-baseline justify-between gap-4";
export const QUIZ_GROUP_TITLE = "font-heading text-[18px] font-bold text-ink";

/** Pictures sit two to a row on a phone; words alone need the width sooner. */
export function optionGrid(pictures: boolean): string {
  return pictures
    ? "grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4"
    : "grid grid-cols-1 gap-2.5 min-[420px]:grid-cols-2 lg:grid-cols-3";
}

/** `blocked`: the limit is reached. Still focusable, so the reason can be found. */
export function option(on: boolean, blocked: boolean): string {
  return `flex w-full flex-col overflow-hidden rounded-field border text-left font-body text-[14px] font-semibold leading-snug transition-colors ${
    on
      ? "border-accent-ink bg-accent-wash text-ink shadow-[0_0_0_1px_var(--ew-accent-ink)]"
      : blocked
        ? "cursor-not-allowed border-rule-soft bg-surface text-ink-4"
        : "border-rule bg-surface text-ink hover:border-ink"
  }`;
}
export const OPTION_PICTURE = "block aspect-[4/3] w-full bg-tile";
export const OPTION_IMAGE = "h-full w-full object-cover";
export const OPTION_LABEL = "flex min-h-[52px] flex-1 items-center justify-between gap-3 px-3.5 py-2.5";
export function optionMark(on: boolean): string {
  return `flex h-5 w-5 flex-none items-center justify-center rounded-full border ${
    on ? "border-accent-ink bg-accent-ink text-ground" : "border-rule text-transparent"
  }`;
}

export const QUIZ_FOOT = "border-t border-rule-soft px-5 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3.5 sm:px-8 sm:pb-5";
export const QUIZ_PROBLEM = "mb-3 font-body text-[13px] text-ink-2";
export const QUIZ_ACTIONS = "flex items-center gap-2";
const ACTION =
  "inline-flex min-h-11 items-center justify-center rounded-full px-5 font-body text-[13px] font-bold leading-none transition-colors disabled:cursor-not-allowed disabled:opacity-50";
export const QUIZ_SECONDARY = `${ACTION} border border-rule bg-transparent text-ink hover:border-ink`;
export const QUIZ_QUIET = `${ACTION} flex-none px-2 text-ink-2 underline underline-offset-4 hover:text-ink`;
export const QUIZ_PRIMARY = `${ACTION} bg-accent px-7 text-accent-on hover:bg-accent-hover`;
