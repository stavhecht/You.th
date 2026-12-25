import { describe, expect, it } from "vitest";

import type { QuizConfig } from "@/types/api";

import { NO_ANSWERS, groupsFor, problem, prune, stepFrom } from "./rules";

const option = (slug: string) => ({ slug, label: slug, image: null });
const step = { question: "", hint: "", min: 0, max: null, maxPerTopic: null, skippable: false };
const config: QuizConfig = {
  version: 1,
  steps: [
    { ...step, type: "topic", min: 1, max: 5 },
    { ...step, type: "subtopic", maxPerTopic: 3 },
    { ...step, type: "goal", max: 2 },
    { ...step, type: "trend" },
  ],
  topics: ["sleep", "fitness", "stress", "a", "b", "c"].map(option),
  subtopics: [
    ...["deep", "wind_down", "jet_lag", "noise"].map((s) => ({ ...option(s), topic: "sleep" })),
    { ...option("strength"), topic: "fitness" },
  ],
  goals: [
    { ...option("perform"), topics: ["fitness"], subtopics: ["strength"] },
    { ...option("long_term"), topics: ["sleep", "fitness"], subtopics: [] },
    { ...option("rest"), topics: ["sleep"], subtopics: ["deep"] },
  ],
  trends: ["creatine"].map(option),
};
const [topics, subtopics, goals, trends] = config.steps as [
  QuizConfig["steps"][0],
  QuizConfig["steps"][0],
  QuizConfig["steps"][0],
  QuizConfig["steps"][0],
];
const slugs = (groups: ReturnType<typeof groupsFor>) =>
  groups.map((group) => group.options.map((each) => each.slug));

describe("what a step offers", () => {
  it("groups subtopics under the chosen areas, in the server's order", () => {
    const answers = { ...NO_ANSWERS, topics: ["fitness", "sleep", "stress"] };
    const groups = groupsFor(subtopics, config, answers);
    expect(groups.map((group) => group.heading)).toEqual(["sleep", "fitness"]); // stress has none
    expect(groups[0]!.max).toBe(3);
  });

  it("offers goals that fit an area, those of a chosen subtopic first", () => {
    const sleep = { ...NO_ANSWERS, topics: ["sleep"] };
    expect(slugs(groupsFor(goals, config, sleep))).toEqual([["long_term", "rest"]]);
    const deep = { ...sleep, subtopics: ["deep"] };
    expect(slugs(groupsFor(goals, config, deep))).toEqual([["rest", "long_term"]]);
  });

  it("offers every trend whatever was picked", () => {
    expect(slugs(groupsFor(trends, config, NO_ANSWERS))).toEqual([["creatine"]]);
  });
});

describe("prune", () => {
  it("drops what hung on an area taken back, and options switched off", () => {
    expect(
      prune(config, {
        topics: ["fitness", "gone"],
        subtopics: ["deep", "strength"],
        goals: ["rest", "perform"],
        trends: ["creatine", "gone"],
      }),
    ).toEqual({
      topics: ["fitness"],
      subtopics: ["strength"],
      goals: ["perform"],
      trends: ["creatine"],
    });
  });

  it("never trims to a limit: which one goes is the reader's choice", () => {
    const six = ["sleep", "fitness", "stress", "a", "b", "c"];
    expect(prune(config, { ...NO_ANSWERS, topics: six }).topics).toEqual(six);
  });
});

describe("problem", () => {
  it("asks for the minimum and names what is over", () => {
    const areas = groupsFor(topics, config, NO_ANSWERS);
    expect(problem(topics, areas, [])).toBe("Choose at least 1 to continue.");
    expect(problem(topics, areas, ["sleep"])).toBeNull();
    const six = ["sleep", "fitness", "stress", "a", "b", "c"];
    expect(problem(topics, areas, six)).toBe("Remove 1 to continue.");

    const four = ["deep", "wind_down", "jet_lag", "noise"];
    const groups = groupsFor(subtopics, config, { ...NO_ANSWERS, topics: ["sleep"] });
    expect(problem(subtopics, groups, four)).toBe("Remove 1 from sleep to continue.");
    expect(problem(subtopics, groups, [])).toBeNull();
  });
});

describe("stepFrom", () => {
  it("passes over a step with nothing to show", () => {
    const answers = { ...NO_ANSWERS, topics: ["stress"] }; // no subtopics, no goals
    expect(stepFrom(0, 1, config, answers)).toBe(3);
    expect(stepFrom(3, -1, config, answers)).toBe(0);
    expect(stepFrom(3, 1, config, answers)).toBeNull();
  });
});
