/**
 * Quality gates: promises about the public pages that are measured, not eyeballed.
 *
 * - Every control a reader can tap is at least 24×24 CSS px on a phone
 *   (WCAG 2.2 AA, 2.5.8). Links inside running text are exempt, as the
 *   criterion allows. Controls under 44 px (the platform guideline for a
 *   finger) are listed as an annotation in the report, not failed: the pills
 *   are 36-40 px by design.
 * - No WCAG 2.2 AA violation axe can detect, contrast included, on the public
 *   pages in both themes. The accessibility statement (/accessibility) says
 *   text meets AA contrast in light and dark; this is what keeps that true when
 *   someone retunes `styles/youth.css` (axe found the dark theme's ink-3 at
 *   4.44:1 on a feed tile, 2026-12-06).
 * - The feed's JavaScript stays under a weight budget, so a change that pulls
 *   the editor (or any other large dependency) into the public bundle fails
 *   here instead of on a reader's phone.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page, Response } from "@playwright/test";

import { PUBLISHED, expect, freshEmail, signUpToQuiz, test } from "./fixtures";

// /join is the feed with the sign-up popup open.
const PAGES = ["/", "/about", "/join", "/contact"];

/**
 * Visible controls whose tap area is under `min` CSS px on either side.
 * The tap area is the element's box, widened by an absolutely placed `::after`
 * (how the header's icons get a finger-sized area without looking bigger), and
 * a control inside a `<label>` is measured by the label, which taps it too.
 */
function smallTargets(page: Page, min: number): Promise<string[]> {
  return page.evaluate((min) => {
    const px = (v: string) => (v.endsWith("px") ? Math.min(0, parseFloat(v)) : 0);
    return [...document.querySelectorAll("button, a[href], [role='button'], input, select, textarea")]
      // WCAG 2.5.8's inline exception: a target in a sentence is sized by the text.
      // Buttons too, but only in a <p>: "Sign in" in a sentence opens the popup.
      .filter((el) => !(el.tagName === "A" && el.closest("p, li")))
      .filter((el) => !(el.tagName === "BUTTON" && el.closest("p")))
      .filter((el) => !el.closest("[inert], [aria-hidden='true']"))
      .filter((el) => !el.classList.contains("sr-only")) // the skip link: it appears full size on focus
      .map((el) => {
        const target = el.tagName === "INPUT" ? (el.closest("label") ?? el) : el;
        const r = target.getBoundingClientRect();
        const after = getComputedStyle(target, "::after");
        const wide = after.position === "absolute" && after.content !== "none";
        return {
          el,
          style: getComputedStyle(el),
          w: r.width - (wide ? px(after.left) + px(after.right) : 0),
          h: r.height - (wide ? px(after.top) + px(after.bottom) : 0),
        };
      })
      .filter(({ el, style }) => el.getBoundingClientRect().width > 0 && style.visibility !== "hidden" && style.opacity !== "0")
      .filter(({ w, h }) => Math.min(w, h) < min)
      .map(({ el, w, h }) => {
        const name = el.getAttribute("aria-label") || (el as HTMLElement).innerText || el.tagName;
        return `${name.trim().slice(0, 30)} ${Math.round(w)}×${Math.round(h)}`;
      });
  }, min);
}

async function expectTappable(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
  test.info().annotations.push({ type: "under 44px", description: (await smallTargets(page, 44)).join(", ") || "none" });
  expect(await smallTargets(page, 24), "controls under 24 px").toEqual([]);
}

for (const path of PAGES) {
  test(`${path}: every control is big enough to tap @phone`, async ({ page }) => {
    await page.goto(path);
    if (path === "/join") await expect(page.getByRole("dialog")).toBeVisible();
    await expectTappable(page);
  });
}

test("an article: every control is big enough to tap @phone", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: new RegExp(PUBLISHED.creatine) }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectTappable(page);
});

test("the onboarding quiz: every control is big enough to tap @phone", async ({ page }) => {
  const quiz = await signUpToQuiz(page, freshEmail("tap"));
  await expectTappable(page);
  await quiz.getByRole("button", { name: "Sleep" }).click();
  await quiz.getByRole("button", { name: "Continue" }).click();
  await expectTappable(page);
});

for (const theme of ["light", "dark"] as const) {
  for (const path of [...PAGES, "/privacy", "/accessibility", "article", "sign-in popup", "onboarding quiz"]) {
    test(`${path} in the ${theme} theme has no WCAG AA violations`, async ({ page }) => {
      // The key public/theme.js reads before first paint.
      await page.addInitScript((t) => localStorage.setItem("youth.theme", t), theme);
      // Reduced motion keeps the hero still, so the scan sees a settled page.
      await page.emulateMedia({ reducedMotion: "reduce" });
      if (path === "article") {
        await page.goto("/");
        await page.getByRole("link", { name: new RegExp(PUBLISHED.creatine) }).first().click();
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      } else if (path === "sign-in popup") {
        await page.goto("/");
        await page.getByRole("banner").getByRole("button", { name: "Sign in" }).click();
        await expect(page.getByRole("dialog")).toBeVisible();
      } else if (path === "onboarding quiz") {
        // At the limit, so picked, free and blocked options are all on screen.
        const quiz = await signUpToQuiz(page, freshEmail("axe"));
        for (const area of ["Sleep", "Stress", "Recovery", "Skincare", "Hormones"]) {
          await quiz.getByRole("button", { name: area }).click();
        }
      } else {
        await page.goto(path);
        if (path === "/join") await expect(page.getByRole("dialog")).toBeVisible();
      }
      await page.waitForLoadState("networkidle");
      const { violations } = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    });
  }
}

// Measured 2026-12-06: 436,563 bytes of script on / (uncompressed; the review
// desk and its editor are a separate lazy chunk). The limit is about 1.5× that.
const SCRIPT_BUDGET = 650_000;

test("the feed's JavaScript stays under its weight budget", async ({ page }) => {
  let script = 0;
  const seen = new Set<string>();
  const onResponse = async (r: Response) => {
    if (r.request().resourceType() !== "script" || seen.has(r.url())) return;
    seen.add(r.url());
    script += (await r.body().catch(() => Buffer.alloc(0))).length;
  };
  page.on("response", onResponse);
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  page.off("response", onResponse);
  test.info().annotations.push({ type: "script bytes", description: String(script) });
  expect(script, "script bytes on /").toBeLessThan(SCRIPT_BUDGET);
});
