/**
 * An unfinished first run, kept in this browser so a refresh does not lose it.
 *
 * The answers can say something about a person's health, so the draft goes as
 * soon as it has no use: once the account has finished or skipped, on any device
 * (`OnboardingProvider`), and with the session (`forgetToken` in
 * `reader/auth.tsx`). The privacy page names this key.
 */

import type { QuizAnswers } from "@/types/api";

const KEY = "youth.onboarding.draft";

export interface Draft {
  readerId: string;
  version: number;
  step: number;
  answers: QuizAnswers;
}

/** Null for another reader, another version of the quiz, or anything unreadable. */
export function readDraft(readerId: string, version: number): Draft | null {
  try {
    const draft = JSON.parse(localStorage.getItem(KEY) ?? "null") as Draft | null;
    if (draft?.readerId !== readerId || draft.version !== version) return null;
    const { topics, subtopics, goals, trends } = draft.answers;
    return [topics, subtopics, goals, trends].every(Array.isArray) ? draft : null;
  } catch {
    return null;
  }
}

export function writeDraft(draft: Draft): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(draft));
  } catch {
    // Storage off or full: the quiz still works, a refresh starts it over.
  }
}

export function clearDraft(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Nothing was stored, so nothing to remove.
  }
}
