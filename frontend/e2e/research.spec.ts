import { expect, test } from "@playwright/test";

// Runs against the API with LLM_PROVIDER=fake and the fixture corpus (ACME, Globex).

test("landing page links into research", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByText("Research tool, not investment advice").first()).toBeVisible();
});

test("ask → streamed answer with verified number and an openable citation", async ({ page }) => {
  await page.goto("/research");
  await page.getByLabel("Your question").fill("What was ACME's revenue in FY25?");
  await page.getByRole("button", { name: "Ask" }).click();

  const answer = page.getByRole("article", { name: "Answer" });
  await expect(answer).toBeVisible();
  await expect(answer).toContainText("12,450");
  await expect(answer.getByText(/number.* verified/i)).toBeVisible();

  const chip = answer.getByRole("button", { name: /^Source 1:/ }).first();
  await chip.click();
  const viewer = page.getByRole("dialog");
  await expect(viewer).toBeVisible();
  await expect(viewer).toContainText(/page \d+ of \d+/);
  await expect(viewer.locator("mark").first()).toContainText("12,450");
});

test("investment advice is refused", async ({ page }) => {
  await page.goto("/research?q=" + encodeURIComponent("Should I buy ACME shares?"));
  await expect(page.getByRole("status").filter({ hasText: /investment advice|buy or sell/i })).toBeVisible();
  await expect(page.getByRole("article", { name: "Answer" })).toHaveCount(0);
});

test("unanswerable question says so instead of guessing", async ({ page }) => {
  await page.goto("/research?q=" + encodeURIComponent("How many employees did Globex have in FY25?"));
  await expect(
    page.getByRole("status").filter({ hasText: "I don't have that in my documents" }),
  ).toBeVisible();
  await expect(page.getByRole("article", { name: "Answer" })).toHaveCount(0);
});

test("evals and about pages render", async ({ page }) => {
  await page.goto("/evals");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.goto("/about");
  await expect(page.getByRole("heading", { name: "Architecture" })).toBeVisible();
});
