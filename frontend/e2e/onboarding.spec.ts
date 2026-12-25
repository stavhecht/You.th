/**
 * The onboarding quiz: right after sign-up, across a refresh, and from the
 * profile later.
 */
import type { Page } from "@playwright/test";

import { PUBLISHED, READER_PASSWORD, expect, fillSignUp, freshEmail, signUp, signUpToQuiz, test } from "./fixtures";

const quizOf = (page: Page) => page.getByRole("dialog");
const pick = (page: Page, name: string) => quizOf(page).getByRole("button", { name, exact: true });
const next = (page: Page) => pick(page, "Continue").click();
const question = (page: Page, text: string) => quizOf(page).getByRole("heading", { name: text });
const SAVE = "**/api/readers/me/onboarding";

const GOALS = "What result is most important for you to achieve right now?";
const TRENDS = "Which of these topics are you especially curious about right now?";

/** The articles in the next personalised feed, first to last. */
async function feedOrder(page: Page): Promise<string[]> {
  const { items } = await (
    await page.waitForResponse((r) => r.url().includes("personalise=true") && r.ok())
  ).json();
  return items.map((item: { headline: string }) => item.headline);
}

test("finishing the quiz orders the feed around the answers", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("quiz"));
  await expect(question(page, "Which areas interest you most?")).toBeFocused();
  await expect(pick(page, "Continue")).toBeDisabled();
  await pick(page, "Recovery").click();
  await expect(quizOf(page).getByText("1 of 5 picked")).toBeVisible();
  await next(page);

  await expect(quizOf(page).getByRole("heading", { level: 3 })).toHaveText(["Recovery"]);
  await pick(page, "Stretching & mobility").click();
  await next(page);

  await expect(question(page, GOALS)).toBeFocused();
  await expect(pick(page, "Improved skin and body appearance")).toHaveCount(0);
  await pick(page, "Reducing physical strain, tension, and pain").click();
  await next(page);

  await expect(question(page, TRENDS)).toBeVisible();
  await expect(quizOf(page).getByRole("group").getByRole("button")).toHaveCount(8);
  const order = feedOrder(page);
  await pick(page, "Build my feed").click();
  expect((await order)[0]).toBe(PUBLISHED.foam);
  expect(await order).toHaveLength(3);
  await expect(quizOf(page)).toBeHidden();
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
  await expect(quizOf(page)).toHaveCount(0);
  expect(await page.evaluate(() => localStorage.getItem("youth.onboarding.draft"))).toBeNull();
});

test("a sixth area cannot be picked until one is taken back", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("limit"));
  for (const area of ["Nutrition", "Sleep", "Stress", "Hormones", "Skincare"]) {
    await pick(page, area).click();
  }
  await pick(page, "Longevity").click({ force: true });
  await expect(pick(page, "Longevity")).toHaveAttribute("aria-pressed", "false");
  await pick(page, "Stress").click();
  await pick(page, "Longevity").click();
  await expect(pick(page, "Longevity")).toHaveAttribute("aria-pressed", "true");
});

test("taking an area back takes its goal with it, and the save still works", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("back"));
  await pick(page, "Sleep").click();
  await pick(page, "Fitness & workouts").click();
  await next(page);
  await pick(page, "Skip this step").click();
  await pick(page, "Deeper, more uninterrupted sleep").click();
  await pick(page, "Back").click();
  await pick(page, "Back").click();
  await pick(page, "Sleep").click();
  await next(page);
  await next(page);
  await expect(pick(page, "Deeper, more uninterrupted sleep")).toHaveCount(0);
  await expect(quizOf(page).getByText("0 of 2 picked")).toBeVisible();
  await next(page);
  await pick(page, "Skip this step").click();
  await expect(quizOf(page)).toBeHidden();
});

test("a refresh returns to the same step with the same picks", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("refresh"));
  await pick(page, "Sleep").click();
  await next(page);
  await pick(page, "Evening wind-down routines").click();
  await page.reload();
  await expect(pick(page, "Evening wind-down routines")).toHaveAttribute("aria-pressed", "true");
  await expect(quizOf(page).getByText("Step 2 of 4")).toBeVisible();
});

test("closing means later: gone for this visit, back on the next", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("later"));
  await pick(page, "Sleep").click();
  await page.keyboard.press("Escape");
  await expect(quizOf(page)).toBeHidden();
  await page.getByRole("link", { name: PUBLISHED.creatine, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: PUBLISHED.creatine })).toBeVisible();
  await expect(quizOf(page)).toBeHidden();

  // The profile reopens the same unfinished quiz, not an empty editor.
  await page.getByRole("link", { name: "Your profile" }).click();
  await page.getByRole("button", { name: "Choose preferences" }).click();
  await expect(pick(page, "Sleep")).toHaveAttribute("aria-pressed", "true");

  await page.goto("/privacy"); // never over the legal pages
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(quizOf(page)).toBeHidden();
  await page.goto("/");
  await expect(quizOf(page)).toBeVisible();
});

test("signing in with the quiz unanswered asks again, on any device", async ({ page }) => {
  const email = freshEmail("device");
  await signUpToQuiz(page, email);
  await page.evaluate(() => window.localStorage.clear());
  await page.goto("/");
  await page.getByRole("banner").getByRole("button", { name: "Sign in" }).click();
  const popup = page.getByRole("dialog", { name: "Sign in to your feed." });
  await popup.locator('input[name="email"]').fill(email);
  await popup.locator('input[name="password"]').fill(READER_PASSWORD);
  await popup.getByRole("button", { name: "Sign in →" }).click();
  await expect(question(page, "Which areas interest you most?")).toBeVisible();
  await expect(popup).toBeHidden();
});

test("skipping is remembered, and the profile can answer, edit and clear", async ({ page }) => {
  await signUp(page, freshEmail("edit"));
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Latest research" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(quizOf(page)).toBeHidden();

  await page.goto("/you");
  // Offered even when nothing orders the feed: a stored pick may be switched off.
  await expect(page.getByRole("button", { name: "Clear my answers" })).toBeVisible();
  await page.getByRole("button", { name: "Choose preferences" }).click();
  await pick(page, "Sleep").click();
  await next(page);
  await next(page);
  await next(page);
  await pick(page, "Creatine").click();
  await pick(page, "Save preferences").click();
  await expect(quizOf(page)).toBeHidden();

  await page.getByRole("button", { name: "Edit preferences" }).click();
  await expect(pick(page, "Sleep")).toHaveAttribute("aria-pressed", "true");
  await pick(page, "Close without saving").click();

  await page.getByRole("button", { name: "Clear my answers" }).click();
  await expect(page.getByText("Feed is newest first", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Choose preferences" }).click();
  await expect(pick(page, "Sleep")).toHaveAttribute("aria-pressed", "false");
});

test("a failed save keeps the answers, and nothing closes the quiz while saving", async ({
  page,
}) => {
  await signUpToQuiz(page, freshEmail("fail"));
  await pick(page, "Sleep").click();
  await next(page);
  await next(page);
  await next(page);

  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(SAVE, async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    await held;
    await route.fulfill({ status: 503, json: {} });
  });
  await pick(page, "Build my feed").click();
  await expect(pick(page, "Saving…")).toBeDisabled();
  // The disabled button drops the focus, so the keys reach the page, not the quiz.
  await expect(page.locator("body")).toBeFocused();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(quizOf(page)).toBeVisible();
  release();
  await expect(quizOf(page).getByRole("alert")).toContainText("not saved");

  await page.unroute(SAVE);
  await pick(page, "Build my feed").click();
  await expect(quizOf(page)).toBeHidden();
});

test("questions that cannot load never block the site", async ({ page }) => {
  await page.route("**/api/onboarding/config", (route) => route.fulfill({ status: 503, json: {} }));
  await page.goto("/join");
  await fillSignUp(page, freshEmail("down"));
  await expect(page.getByRole("link", { name: "Your profile" })).toBeVisible();
  await expect(page).toHaveURL("/");
  await page.waitForLoadState("networkidle");
  await expect(quizOf(page)).toBeHidden();
  await page.getByRole("link", { name: PUBLISHED.creatine, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: PUBLISHED.creatine })).toBeVisible();

  // Asked for by hand, a failure is said out loud, and the button works once it can.
  await page.getByRole("link", { name: "Your profile" }).click();
  await page.getByRole("button", { name: "Choose preferences" }).click();
  await expect(page.getByText("Could not load the questions. Try again.")).toBeVisible();
  await page.unroute("**/api/onboarding/config");
  await page.getByRole("button", { name: "Choose preferences" }).click();
  await expect(question(page, "Which areas interest you most?")).toBeVisible();
});

test("an option switched off mid-quiz is taken out and the reader can still finish", async ({
  page,
}) => {
  await signUpToQuiz(page, freshEmail("stale"));
  await pick(page, "Sleep").click();
  await next(page);
  await next(page);
  await next(page);

  await page.route("**/api/onboarding/config", async (route) => {
    const config = await (await route.fetch()).json();
    const kept = config.topics.filter((topic: { slug: string }) => topic.slug !== "sleep");
    await route.fulfill({ json: { ...config, topics: kept } });
  });
  await page.route(SAVE, (route) => route.fulfill({ status: 422, json: {} }), { times: 1 });
  await pick(page, "Build my feed").click();
  await expect(quizOf(page).getByRole("alert")).toContainText("questions changed");

  // Sleep was the only area, so the quiz goes back to the step that is now short.
  await pick(page, "Build my feed").click();
  await expect(question(page, "Which areas interest you most?")).toBeVisible();
  await expect(pick(page, "Sleep")).toHaveCount(0);
  await expect(pick(page, "Continue")).toBeDisabled();
  await pick(page, "Stress").click();
  await next(page);
  await next(page);
  await next(page);
  await pick(page, "Build my feed").click();
  await expect(quizOf(page)).toBeHidden();
});

test("finishing on another device removes the draft left in this browser", async ({ page }) => {
  await signUpToQuiz(page, freshEmail("elsewhere"));
  await pick(page, "Sleep").click();
  await pick(page, "Close and finish later").click();
  const draft = () => page.evaluate(() => localStorage.getItem("youth.onboarding.draft"));
  expect(await draft()).toContain("sleep");

  const token = await page.evaluate(() => localStorage.getItem("youth.reader.token"));
  const elsewhere = await page.request.post("/api/readers/me/onboarding", {
    headers: { Authorization: `Bearer ${token}` },
    data: { onboardingVersion: 1, topics: ["stress"] },
  });
  expect(elsewhere.ok()).toBe(true);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
  await expect.poll(draft).toBeNull();
});

test("a first Google sign-in gets the quiz, and the next one does not", async ({ page }) => {
  const email = freshEmail("google");
  await page.addInitScript((address) => Object.assign(window, { googleEmail: address }), email);
  const withGoogle = async () => {
    await page.getByRole("banner").getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText(/optional quiz follows; its answers only order your feed/)).toBeVisible();
    await page.getByRole("button", { name: "Continue with Google" }).click();
  };
  await page.goto("/");
  await withGoogle();
  await expect(question(page, "Which areas interest you most?")).toBeFocused();
  await expect(page.getByRole("dialog")).toHaveCount(1); // the sign-in popup has gone
  await pick(page, "Recovery").click();
  await next(page);
  await next(page);
  await next(page);
  const order = feedOrder(page);
  await pick(page, "Build my feed").click();
  expect((await order)[0]).toBe(PUBLISHED.foam);
  await expect(quizOf(page)).toBeHidden();

  await page.goto("/you");
  await expect(page.getByText("Personalised feed")).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/");
  await withGoogle();
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("dialog")).toBeHidden();
});
