/**
 * The onboarding quiz: its questions, and the signed-in reader's answers.
 *
 * The questions, options, limits and pictures all come from the server, so
 * changing one needs no frontend release.
 */

import { apiFetch } from "./client";
import type { QuizAnswers, QuizConfig, Reader } from "@/types/api";

export type QuizSubmission = { onboardingVersion: number } & (QuizAnswers | { skipped: true });

/** `fresh` goes past the browser's cache, which may hold a copy for a minute. */
export async function fetchQuiz(fresh = false): Promise<QuizConfig> {
  return apiFetch<QuizConfig>("/onboarding/config", fresh ? { cache: "reload" } : {});
}

export async function fetchMyAnswers(): Promise<QuizAnswers> {
  return apiFetch<QuizAnswers>("/readers/me/onboarding");
}

/** Replaces every earlier answer; a skip changes none. 409 or 422 when the quiz has changed. */
export async function submitQuiz(submission: QuizSubmission): Promise<Reader> {
  return apiFetch<Reader>("/readers/me/onboarding", {
    method: "POST",
    body: JSON.stringify(submission),
  });
}
