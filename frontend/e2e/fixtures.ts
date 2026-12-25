/**
 * Shared fixtures for the browser tests.
 *
 * Every test fails on an uncaught exception or a console error, not only on the
 * assertion it makes: a page can render the element under test while a crashed
 * component elsewhere leaves it unusable. "Failed to load resource" is allowed,
 * the browser logs one for every deliberate 4xx (a missing article, a wrong
 * password), and the tests assert those responses directly.
 */
import { expect, test as base, type Locator, type Page } from "@playwright/test";

// Mirrors backend/tests/e2e/browser_seed.py.
export const REVIEWER = { email: "reviewer@e2e.test", password: "Reviewer-password-1" };
export const PUBLISHED = {
  creatine: "Creatine reliably adds strength",
  foam: "Foam rolling before exercise",
  cold: "Cold showers and immunity",
};
export const DRAFTS = {
  magnesium: "Does Magnesium glycinate help you sleep?",
  ashwagandha: "Does Ashwagandha root extract help you sleep?",
  rhodiola: "Does Rhodiola rosea help you sleep?",
};
export const READER_PASSWORD = "Reader-password-1";

const FAKE_GOOGLE = `
  let options;
  window.google = { accounts: { id: {
    initialize(given) { options = given; },
    renderButton(parent) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Continue with Google";
      button.style.minHeight = "44px";
      button.onclick = () => options.callback({ credential: window.googleEmail });
      parent.append(button);
    },
  } } };`;

export const test = base.extend<{ page: Page }>({
  page: async ({ page }, use) => {
    // Each test is another visitor: sign-ups are limited to ten per address in
    // five minutes, and the suite creates more accounts than that.
    const byte = () => Math.floor(Math.random() * 256);
    await page.setExtraHTTPHeaders({ "X-Forwarded-For": `10.${byte()}.${byte()}.${byte()}` });
    // Google's button, without Google: it signs in as whoever `googleEmail` names.
    await page.route("https://accounts.google.com/**", (route) =>
      route.fulfill({ contentType: "text/javascript", body: FAKE_GOOGLE }),
    );
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(`uncaught: ${error.message}`));
    page.on("console", (message) => {
      if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
        problems.push(`console: ${message.text()}`);
      }
    });
    await use(page);
    expect(problems, "the page logged errors").toEqual([]);
  },
});

export { expect };

/** A unique address per test, so reruns and retries never collide. */
export function freshEmail(label: string): string {
  return `${label}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@e2e.test`;
}

/** Fill and send the sign-up form in the open popup. */
export async function fillSignUp(page: Page, email: string, name = "Ada"): Promise<void> {
  await page.locator('input[name="displayName"]').fill(name);
  await page.locator('input[name="email"]').fill(email);
  await page.locator('input[name="password"]').fill(READER_PASSWORD);
  await page.locator('input[name="confirmPassword"]').fill(READER_PASSWORD);
  await page.getByRole("button", { name: "Create account →" }).click();
}

/** Leaves the onboarding quiz open over the feed. */
export async function signUpToQuiz(page: Page, email: string, name = "Ada"): Promise<Locator> {
  await page.goto("/join");
  await fillSignUp(page, email, name);
  const quiz = page.getByRole("dialog");
  await expect(quiz.getByRole("heading", { name: "Which areas interest you most?" })).toBeVisible();
  return quiz;
}

export async function skipQuiz(page: Page): Promise<void> {
  // Waited for: a page.goto straight after would abort the request.
  const saved = page.waitForResponse((r) => r.url().endsWith("/me/onboarding") && r.ok());
  await page.getByRole("button", { name: "Skip all questions" }).click();
  await saved;
  await expect(page.getByRole("dialog")).toBeHidden();
}

export async function signUp(page: Page, email: string, name = "Ada"): Promise<void> {
  await signUpToQuiz(page, email, name);
  await skipQuiz(page);
}
