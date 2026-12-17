import path from "node:path";

import { expect, test } from "@playwright/test";

// `make screenshots` → docs/screenshots/*.png (used in the README). Uses the example questions of the real
// corpus; run it against the production site (E2E_BASE_URL=https://…), whose example answers are cached.
const OUT = path.resolve(process.cwd(), "../docs/screenshots");

const viewports = {
  desktop: { width: 1440, height: 900 },
  mobile: { width: 390, height: 844 },
} as const;

for (const [device, viewport] of Object.entries(viewports)) {
  test.describe(device, () => {
    test.use({ viewport, colorScheme: "dark" });

    test(`home ${device}`, async ({ page }) => {
      await page.goto("/");
      await page.waitForLoadState("networkidle");
      await expect(page.getByText("Infosys").first()).toBeVisible({ timeout: 90_000 });
      await page.screenshot({ path: `${OUT}/home-${device}.png` });
    });

    test(`research ${device}`, async ({ page }) => {
      await page.goto(
        "/research?q=" + encodeURIComponent("Compare Infosys and Maruti Suzuki net profit margin for FY25"),
      );
      await expect(page.getByRole("article", { name: "Answer" })).toBeVisible();
      await page.waitForTimeout(600);
      await page.screenshot({ path: `${OUT}/research-${device}.png`, fullPage: device === "desktop" });
    });

    test(`citation ${device}`, async ({ page }) => {
      await page.goto("/research?q=" + encodeURIComponent("What was Infosys's revenue in FY25?"));
      const answer = page.getByRole("article", { name: "Answer" });
      await expect(answer).toBeVisible();
      await answer
        .getByRole("button", { name: /^Source 1:/ })
        .first()
        .click();
      await expect(page.getByRole("dialog").locator("mark").first()).toBeVisible();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${OUT}/citation-${device}.png` });
    });

    test(`evals ${device}`, async ({ page }) => {
      await page.goto("/evals");
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(800);
      await page.screenshot({ path: `${OUT}/evals-${device}.png`, fullPage: device === "desktop" });
    });
  });
}
