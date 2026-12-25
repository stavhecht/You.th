/**
 * The quiz's rules, free of React: what each step offers, and which answers stand.
 *
 * Steps 1-3 hang together. The chosen areas decide which subtopics and goals are
 * offered, and the chosen subtopics decide which goals come first. Step 4 is the
 * same list for everyone. The server checks every rule again.
 */

import type { QuizAnswers, QuizConfig, QuizOption, QuizStep } from "@/types/api";

export const NO_ANSWERS: QuizAnswers = { topics: [], subtopics: [], goals: [], trends: [] };

/** Options picked together under one limit. Only subtopics come in several. */
export interface OptionGroup {
  /** The area's name; null when the step is a single group. */
  heading: string | null;
  options: QuizOption[];
  max: number | null;
}

export function answerKey(step: QuizStep): keyof QuizAnswers {
  return `${step.type}s`;
}

export function groupsFor(step: QuizStep, config: QuizConfig, answers: QuizAnswers): OptionGroup[] {
  const single = (options: QuizOption[]) =>
    options.length ? [{ heading: null, options, max: step.max }] : [];
  switch (step.type) {
    case "topic":
      return single(config.topics);
    case "trend":
      return single(config.trends);
    case "subtopic":
      return config.topics
        .filter((topic) => answers.topics.includes(topic.slug))
        .map((topic) => ({
          heading: topic.label,
          options: config.subtopics.filter((option) => option.topic === topic.slug),
          max: step.maxPerTopic,
        }))
        .filter((group) => group.options.length > 0);
    case "goal": {
      const offered = config.goals.filter((goal) => overlap(goal.topics, answers.topics));
      const first = offered.filter((goal) => overlap(goal.subtopics, answers.subtopics));
      return single([...first, ...offered.filter((goal) => !first.includes(goal))]);
    }
  }
}

/**
 * Drop what is no longer offered: a subtopic or goal of an area the reader took
 * back, or an option switched off since. Never trims to a limit; which one goes
 * is the reader's choice.
 */
export function prune(config: QuizConfig, answers: QuizAnswers): QuizAnswers {
  // In step order, because each step's options depend on the answers before it.
  return config.steps.reduce((kept, step) => {
    const key = answerKey(step);
    const offered = groupsFor(step, config, kept).flatMap((group) => group.options);
    return { ...kept, [key]: kept[key].filter((slug) => offered.some((o) => o.slug === slug)) };
  }, answers);
}

export function countIn(group: OptionGroup, picked: string[]): number {
  return group.options.filter((option) => picked.includes(option.slug)).length;
}

/** What stops Continue, in the reader's words, or null. */
export function problem(step: QuizStep, groups: OptionGroup[], picked: string[]): string | null {
  for (const group of groups) {
    const over = group.max === null ? 0 : countIn(group, picked) - group.max;
    if (over > 0) {
      return `Remove ${over}${group.heading ? ` from ${group.heading}` : ""} to continue.`;
    }
  }
  return picked.length < step.min ? `Choose at least ${step.min} to continue.` : null;
}

/** The nearest step in a direction that has anything to show, or null. */
export function stepFrom(
  index: number,
  direction: 1 | -1,
  config: QuizConfig,
  answers: QuizAnswers,
): number | null {
  for (let next = index + direction; config.steps[next]; next += direction) {
    if (groupsFor(config.steps[next]!, config, answers).length > 0) return next;
  }
  return null;
}

function overlap(left: string[], right: string[]): boolean {
  return left.some((slug) => right.includes(slug));
}
