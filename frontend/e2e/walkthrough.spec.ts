import { expect, test, type Page } from "@playwright/test";

// Records the README video walkthrough (`make walkthrough`). Run it against the production site, whose example
// answers are cached: E2E_BASE_URL=https://… npx playwright test --project=screenshots walkthrough
test.use({
  viewport: { width: 1280, height: 800 },
  colorScheme: "dark",
  video: { mode: "on", size: { width: 1280, height: 800 } },
});

const pause = (page: Page, ms: number) => page.waitForTimeout(ms);

async function ask(page: Page, question: string) {
  await page.getByRole("button", { name: "New research" }).click();
  const box = page.getByLabel("Your question");
  await box.click();
  await box.pressSequentially(question, { delay: 35 });
  await pause(page, 500);
  await page.getByRole("button", { name: "Ask" }).click();
}

test("walkthrough", async ({ page }) => {
  test.setTimeout(240_000);

  // 1. Landing page: what it is, the example questions, a verified example answer.
  await page.goto("/");
  await expect(page.getByText("Infosys").first()).toBeVisible({ timeout: 90_000 });
  await pause(page, 3500);

  // 2. An example question: a comparison, with the margins computed by the calculator tool.
  await page
    .getByRole("button", { name: "Compare Infosys and Maruti Suzuki net profit margin for FY25" })
    .click();
  const answer = page.getByRole("article", { name: "Answer" }).last();
  await expect(answer).toBeVisible({ timeout: 120_000 });
  await pause(page, 4500);

  // 3. A citation opens the annual-report page with the figures used highlighted.
  await answer
    .getByRole("button", { name: /^Source 1:/ })
    .first()
    .click();
  await expect(page.getByRole("dialog").locator("mark").first()).toBeVisible({ timeout: 30_000 });
  await pause(page, 5000);
  await page.keyboard.press("Escape");
  await pause(page, 800);

  // 4. A bank: net interest income is derived from two statement lines, and both are checked.
  await ask(page, "What was HDFC Bank's net interest income in FY25?");
  await expect(page.getByRole("article", { name: "Answer" }).last()).toBeVisible({ timeout: 120_000 });
  await pause(page, 4500);

  // 5. Investment advice is refused.
  await ask(page, "Should I buy Infosys shares?");
  await expect(page.getByRole("status").filter({ hasText: /investment advice|buy or sell/i })).toBeVisible({
    timeout: 60_000,
  });
  await pause(page, 3500);

  // 6. The evals page: what each component of the pipeline adds.
  await page.getByRole("link", { name: "Evals" }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await pause(page, 2500);
  for (let i = 0; i < 6; i++) {
    await page.mouse.wheel(0, 350);
    await pause(page, 700);
  }
  await pause(page, 2000);
});
