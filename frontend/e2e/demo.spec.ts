import fs from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

// Captures frames of the core flow for docs/screenshots/demo.gif (assembled by scripts/make_demo_gif.py).
// Run with the screenshots project: `make screenshots`.
const FRAMES = path.resolve(process.cwd(), "test-results/demo-frames");

test.use({ viewport: { width: 1280, height: 800 }, colorScheme: "dark" });

test("demo frames", async ({ page }) => {
  test.setTimeout(120_000);
  fs.rmSync(FRAMES, { recursive: true, force: true });
  fs.mkdirSync(FRAMES, { recursive: true });
  let n = 0;
  const snap = async (holdFrames = 1) => {
    const file = path.join(FRAMES, `${String(n).padStart(4, "0")}-${holdFrames}.png`);
    await page.screenshot({ path: file });
    n += 1;
  };
  const record = async (page: Page, ms: number, every = 120) => {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      await snap();
      await page.waitForTimeout(every);
    }
  };

  await page.goto("/research");
  await expect(page.getByRole("heading", { name: "What do you want to know?" })).toBeVisible();
  await snap(8);

  const box = page.getByLabel("Your question");
  await box.click();
  const question = "Compare Infosys and Maruti Suzuki net profit margin for FY25";
  for (let i = 0; i < question.length; i += 3) {
    await box.fill(question.slice(0, i + 3));
    await snap();
  }
  await snap(6);
  await page.getByRole("button", { name: "Ask" }).click();
  await record(page, 1500);

  const answer = page.getByRole("article", { name: "Answer" });
  await expect(answer).toBeVisible();
  await page.waitForTimeout(500);
  await snap(18);

  await answer
    .getByRole("button", { name: /^Source 1:/ })
    .first()
    .click();
  await expect(page.getByRole("dialog").locator("mark").first()).toBeVisible();
  await page.waitForTimeout(700);
  await snap(24);
});
